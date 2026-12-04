// A project file's model as triangles and edge lines, for the Quick Look extensions.
#include <stdint.h>

typedef struct {
  float* positions;     // 3 per vertex
  float* normals;       // 3 per vertex
  uint32_t* triangles;  // 3 vertex numbers per triangle
  float* lines;         // 3 per point, two points per edge segment
  uint32_t vertex_count, index_count, line_point_count;
  char error[128];
} PlblMesh;

#ifdef __cplusplus
extern "C" {
#endif
// Reads the project at `project_path` (the model is unpacked into `scratch_folder` and removed again). Returns 0 and
// fills `out`, or returns 1 with `out->error` saying why. Free a filled mesh with plbl_free.
int plbl_mesh(const char* project_path, const char* scratch_folder, PlblMesh* out);
void plbl_free(PlblMesh* mesh);
#ifdef __cplusplus
}
#endif
