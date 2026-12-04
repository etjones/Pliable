"""The macOS preview extensions: what the build declares, the header unpacking, and the mesher on a real project file."""

import importlib.util
import io
import platform
import subprocess
import tarfile
from pathlib import Path

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

from pliable import bodies, projectfile

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_quicklook.py"
spec = importlib.util.spec_from_file_location("pliable_build_quicklook", SCRIPT)
quicklook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quicklook)

SOURCES = ROOT / "desktop" / "quicklook"
INTERNAL = ROOT / "core" / "dist" / "pliable" / "_internal"
DRIVER = """
#include "plblmesh.h"
#include <stdio.h>
int main(int argc, char** argv) {
  PlblMesh mesh;
  if (plbl_mesh(argv[1], argv[2], &mesh)) { printf("error: %s\\n", mesh.error); return 1; }
  printf("%u %u %u\\n", mesh.vertex_count, mesh.index_count, mesh.line_point_count);
  plbl_free(&mesh);
  return 0;
}
"""


def test_kernel_version_comes_from_the_library_name(tmp_path: Path) -> None:
    (tmp_path / "libTKernel.dylib").touch()
    (tmp_path / "libTKernel.8.0.1.dylib").touch()
    assert quicklook.kernel_version(tmp_path) == "8.0.1"
    with pytest.raises(FileNotFoundError):
        quicklook.kernel_version(tmp_path / "missing")


def test_both_extensions_are_registered_for_the_project_type() -> None:
    declared = quicklook.project_type()
    assert declared["UTTypeTagSpecification"] == {"public.filename-extension": ["plbl"]}
    points = set()
    for name, _source, point, principal in quicklook.EXTENSIONS:
        info = quicklook.extension_info(name, point, principal, "org.example.app", "1.2.3")
        assert info["CFBundleIdentifier"] == f"org.example.app.{name}"  # an extension's id must start with the app's
        assert info["NSExtension"]["NSExtensionPrincipalClass"] == f"{name}.{principal}"
        assert info["NSExtension"]["NSExtensionAttributes"]["QLSupportedContentTypes"] == [declared["UTTypeIdentifier"]]
        assert (SOURCES / _source).is_file()
        points.add(point)
    assert points == {"com.apple.quicklook.preview", "com.apple.quicklook.thumbnail"}


def test_the_app_opens_the_project_type_it_declares() -> None:
    document = quicklook.project_document()
    assert document["LSItemContentTypes"] == [quicklook.project_type()["UTTypeIdentifier"]]
    assert (document["CFBundleTypeRole"], document["LSHandlerRank"]) == ("Editor", "Owner")


def test_headers_of_the_needed_toolkits_land_in_one_folder(tmp_path: Path) -> None:
    archive = tmp_path / "source.tar.gz"
    files = {
        "K-1/src/FoundationClasses/TKernel/Standard/Standard.hxx": b"a",
        "K-1/src/ModelingAlgorithms/TKMesh/BRepMesh/BRepMesh.lxx": b"b",
        "K-1/src/FoundationClasses/TKernel/Standard/Standard.cxx": b"not a header",
        "K-1/src/Visualization/TKV3d/AIS/AIS.hxx": b"not needed",
    }
    with tarfile.open(archive, "w:gz") as out:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            out.addfile(member, io.BytesIO(data))
    assert quicklook.flatten_headers(archive, tmp_path / "headers") == 2
    assert sorted(p.name for p in (tmp_path / "headers").iterdir()) == ["BRepMesh.lxx", "Standard.hxx"]


@pytest.fixture(scope="module")
def mesher(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The mesher as a small program, built the way the extensions are. Needs what a desktop build leaves behind."""
    if platform.system() != "Darwin" or not INTERNAL.is_dir():
        pytest.skip("needs macOS and a frozen core (core/dist)")
    kernel = quicklook.kernel_version(INTERNAL)
    headers = ROOT / "desktop" / "dist" / f"kernel-headers-{kernel}"
    if not headers.is_dir():
        pytest.skip("needs the kernel headers a desktop build downloads (desktop/dist)")
    work = tmp_path_factory.mktemp("mesher")
    built = quicklook.compile_mesher(SOURCES, headers, work, f"{platform.machine()}-apple-macos{quicklook.MINIMUM_SYSTEM}")
    (work / "driver.c").write_text(DRIVER)
    libraries = [str(INTERNAL / f"lib{name}.{kernel}.dylib") for name in quicklook.KERNEL_LIBRARIES]
    subprocess.run(["clang++", "-w", "-x", "c", str(work / "driver.c"), "-x", "none", str(built), *libraries, "-lz", "-I", str(SOURCES),
                    f"-Wl,-rpath,{INTERNAL}", "-o", str(work / "mesher")], check=True)
    return work / "mesher"


def test_mesher_draws_a_saved_project(mesher: Path, tmp_path: Path) -> None:
    shape = BRepPrimAPI_MakeBox(10, 20, 30).Shape()
    saved = tmp_path / "box.plbl"
    saved.write_bytes(projectfile.pack(projectfile.Project(shape, bodies.fresh(shape), "box")))
    out = subprocess.run([str(mesher), str(saved), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout
    vertices, indices, line_points = (int(n) for n in out.stdout.split())
    assert (vertices, indices, line_points) == (24, 36, 48)  # 6 faces: 4 corners, 2 triangles and 4 edges each
    assert sorted(p.name for p in tmp_path.iterdir()) == ["box.plbl"]  # the unpacked model is removed again


def test_mesher_refuses_a_file_that_is_not_a_project(mesher: Path, tmp_path: Path) -> None:
    other = tmp_path / "other.plbl"
    other.write_bytes(b"not a zip at all, but long enough to look for one in")
    out = subprocess.run([str(mesher), str(other), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 1
    assert out.stdout.strip() == "error: This is not a Pliable project file"
