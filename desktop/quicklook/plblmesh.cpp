// Reads model.brep out of a project file (a zip) and meshes it with the geometry kernel the app already ships.
// The kernel libraries carry their own C++ runtime, so nothing from the standard library crosses into them:
// the model goes through a file, not a stream.
#include "plblmesh.h"

#include <BRepBndLib.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <BRepTools.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <Bnd_Box.hxx>
#include <Poly_PolygonOnTriangulation.hxx>
#include <Poly_Triangulation.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unistd.h>
#include <vector>
#include <zlib.h>

namespace {

const char* MODEL_ENTRY = "model.brep";
const double RELATIVE_DEFLECTION = 0.001;  // of the model's diagonal
const double ANGULAR_DEFLECTION = 0.3;     // radians

uint32_t u32(const unsigned char* p) { return p[0] | p[1] << 8 | p[2] << 16 | static_cast<uint32_t>(p[3]) << 24; }
uint16_t u16(const unsigned char* p) { return static_cast<uint16_t>(p[0] | p[1] << 8); }

bool read_file(const char* path, std::vector<unsigned char>& out) {
  FILE* f = std::fopen(path, "rb");
  if (!f) return false;
  unsigned char block[65536];
  size_t n;
  while ((n = std::fread(block, 1, sizeof block, f)) > 0) out.insert(out.end(), block, block + n);
  std::fclose(f);
  return true;
}

bool inflate_entry(const unsigned char* data, uint32_t packed, uint32_t size, std::vector<unsigned char>& out) {
  out.resize(size);
  z_stream s{};
  s.next_in = const_cast<Bytef*>(data);
  s.avail_in = packed;
  s.next_out = out.data();
  s.avail_out = size;
  if (inflateInit2(&s, -15) != Z_OK) return false;
  int result = inflate(&s, Z_FINISH);
  inflateEnd(&s);
  return result == Z_STREAM_END;
}

// One entry of a zip archive held in memory (stored or deflated; no zip64, no encryption).
bool zip_entry(const std::vector<unsigned char>& zip, const std::string& name, std::vector<unsigned char>& out) {
  if (zip.size() < 22) return false;
  size_t end = zip.size() - 22;
  while (u32(&zip[end]) != 0x06054b50) {
    if (end == 0) return false;
    --end;
  }
  size_t count = u16(&zip[end + 10]), at = u32(&zip[end + 16]);
  for (size_t i = 0; i < count; ++i) {
    if (at + 46 > zip.size() || u32(&zip[at]) != 0x02014b50) return false;
    uint16_t method = u16(&zip[at + 10]), name_length = u16(&zip[at + 28]);
    uint32_t packed = u32(&zip[at + 20]), size = u32(&zip[at + 24]), local = u32(&zip[at + 42]);
    if (at + 46 + name_length > zip.size()) return false;
    if (std::string(reinterpret_cast<const char*>(&zip[at + 46]), name_length) == name) {
      if (static_cast<size_t>(local) + 30 > zip.size()) return false;
      size_t data = local + 30 + u16(&zip[local + 26]) + u16(&zip[local + 28]);
      if (data + packed > zip.size()) return false;
      if (method == 0) {
        out.assign(&zip[data], &zip[data] + packed);
        return true;
      }
      return method == 8 && inflate_entry(&zip[data], packed, size, out);
    }
    at += 46 + name_length + u16(&zip[at + 30]) + u16(&zip[at + 32]);
  }
  return false;
}

bool read_shape(const std::vector<unsigned char>& brep, const char* scratch_folder, TopoDS_Shape& shape) {
  std::string path = std::string(scratch_folder) + "/pliable-preview-XXXXXX";
  int handle = mkstemp(&path[0]);
  if (handle < 0) return false;
  bool written = write(handle, brep.data(), brep.size()) == static_cast<ssize_t>(brep.size());
  close(handle);
  BRep_Builder builder;
  bool read = written && BRepTools::Read(shape, path.c_str(), builder) && !shape.IsNull();
  unlink(path.c_str());
  return read;
}

struct Buffers {
  std::vector<float> positions, normals, lines;
  std::vector<uint32_t> triangles;
};

void push(std::vector<float>& to, const gp_XYZ& v) {
  to.push_back(static_cast<float>(v.X()));
  to.push_back(static_cast<float>(v.Y()));
  to.push_back(static_cast<float>(v.Z()));
}

// A face's triangles with one normal per node (the average of its triangles), and the face's edges as line segments.
void add_face(const TopoDS_Face& face, Buffers& to) {
  TopLoc_Location location;
  Handle(Poly_Triangulation) mesh = BRep_Tool::Triangulation(face, location);
  if (mesh.IsNull()) return;
  gp_Trsf placement = location.Transformation();
  int node_count = mesh->NbNodes();
  std::vector<gp_XYZ> points(node_count), sums(node_count, gp_XYZ(0, 0, 0));
  for (int i = 0; i < node_count; ++i) points[i] = mesh->Node(i + 1).Transformed(placement).XYZ();
  uint32_t base = static_cast<uint32_t>(to.positions.size() / 3);
  bool reversed = face.Orientation() == TopAbs_REVERSED;
  for (int i = 1; i <= mesh->NbTriangles(); ++i) {
    int a, b, c;
    mesh->Triangle(i).Get(a, b, c);
    if (reversed) std::swap(b, c);
    gp_XYZ normal = (points[b - 1] - points[a - 1]).Crossed(points[c - 1] - points[a - 1]);
    for (int node : {a, b, c}) {
      sums[node - 1] += normal;
      to.triangles.push_back(base + node - 1);
    }
  }
  for (int i = 0; i < node_count; ++i) {
    double length = sums[i].Modulus();
    push(to.positions, points[i]);
    push(to.normals, length > 0 ? sums[i] / length : gp_XYZ(0, 0, 1));
  }
  for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
    Handle(Poly_PolygonOnTriangulation) polygon = BRep_Tool::PolygonOnTriangulation(TopoDS::Edge(edges.Current()), mesh, location);
    if (polygon.IsNull()) continue;
    for (int i = 1; i < polygon->NbNodes(); ++i) {
      push(to.lines, points[polygon->Node(i) - 1]);
      push(to.lines, points[polygon->Node(i + 1) - 1]);
    }
  }
}

template <typename T> T* copied(const std::vector<T>& values) {
  T* out = static_cast<T*>(std::malloc(values.size() * sizeof(T) + 1));
  std::memcpy(out, values.data(), values.size() * sizeof(T));
  return out;
}

int fail(PlblMesh* out, const char* why) {
  std::snprintf(out->error, sizeof out->error, "%s", why);
  return 1;
}

}  // namespace

int plbl_mesh(const char* project_path, const char* scratch_folder, PlblMesh* out) {
  std::memset(out, 0, sizeof *out);
  std::vector<unsigned char> zip, brep;
  if (!read_file(project_path, zip)) return fail(out, "The file could not be read");
  if (!zip_entry(zip, MODEL_ENTRY, brep)) return fail(out, "This is not a Pliable project file");
  Buffers buffers;
  try {
    TopoDS_Shape shape;
    if (!read_shape(brep, scratch_folder, shape)) return fail(out, "The model inside the project file is damaged");
    Bnd_Box box;
    BRepBndLib::Add(shape, box);
    if (box.IsVoid()) return fail(out, "The project has no bodies");
    BRepMesh_IncrementalMesh mesher(shape, std::sqrt(box.SquareExtent()) * RELATIVE_DEFLECTION, false, ANGULAR_DEFLECTION, true);
    for (TopExp_Explorer faces(shape, TopAbs_FACE); faces.More(); faces.Next()) add_face(TopoDS::Face(faces.Current()), buffers);
  } catch (...) {
    return fail(out, "The model could not be drawn");
  }
  if (buffers.triangles.empty()) return fail(out, "The project has no bodies");
  out->vertex_count = static_cast<uint32_t>(buffers.positions.size() / 3);
  out->index_count = static_cast<uint32_t>(buffers.triangles.size());
  out->line_point_count = static_cast<uint32_t>(buffers.lines.size() / 3);
  out->positions = copied(buffers.positions);
  out->normals = copied(buffers.normals);
  out->triangles = copied(buffers.triangles);
  out->lines = copied(buffers.lines);
  return 0;
}

void plbl_free(PlblMesh* mesh) {
  std::free(mesh->positions);
  std::free(mesh->normals);
  std::free(mesh->triangles);
  std::free(mesh->lines);
  std::memset(mesh, 0, sizeof *mesh);
}
