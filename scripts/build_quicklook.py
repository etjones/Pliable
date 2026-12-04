"""Quick Look for project files on macOS: two extensions inside Pliable.app, one for the preview (press Space in the
Finder) and one for the file's icon. Both read the model out of the project file and mesh it with the geometry kernel
the frozen core already carries, so the app grows by the extensions alone and a file is read by the kernel that wrote it.
Building them needs the kernel's headers, which the Python package does not ship: they are taken from the kernel's
source archive of the same version (downloaded once, checked against a pinned hash, kept in desktop/dist).
Sources are in desktop/quicklook; build_desktop.py calls add_quicklook while it assembles the bundle."""
import hashlib, plistlib, re, shutil, subprocess, sys, tarfile, urllib.request
from pathlib import Path

PROJECT_TYPE = "org.pliable.project"
KERNEL_SOURCES = {  # kernel version -> (source archive, its SHA-256 as downloaded 2026-12-04; the project publishes none)
    "8.0.1": ("https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V8_0_1.tar.gz",
              "0d6913eae4bcc09a3653ceced6dda1aec11c35a1513d4c06762c9b002092c68a"),
}
HEADER_FOLDERS = ("src/FoundationClasses/", "src/ModelingData/", "src/ModelingAlgorithms/TKMesh/", "src/ModelingAlgorithms/TKTopAlgo/")
HEADER_SUFFIXES = (".hxx", ".lxx", ".gxx", ".pxx", ".h")
KERNEL_LIBRARIES = ("TKernel", "TKMath", "TKBRep", "TKG3d", "TKTopAlgo", "TKMesh")
KERNEL_FROM_EXTENSION = "@loader_path/../../../../Resources/core/_internal"  # from X.appex/Contents/MacOS to the frozen core
MINIMUM_SYSTEM = "11.1"  # what the kernel libraries were built for
EXTENSIONS = (  # name, source file, extension point, principal class
    ("PliablePreview", "Preview.swift", "com.apple.quicklook.preview", "PreviewViewController"),
    ("PliableThumbnail", "Thumbnail.swift", "com.apple.quicklook.thumbnail", "ThumbnailProvider"),
)


def kernel_version(internal: Path) -> str:
    """The version of the kernel libraries in the frozen core's folder, read from a library's file name."""
    for library in sorted(internal.glob("libTKernel.*.dylib")):
        match = re.fullmatch(r"libTKernel\.(\d+\.\d+\.\d+)\.dylib", library.name)
        if match:
            return match.group(1)
    raise FileNotFoundError(f"no libTKernel.<version>.dylib in {internal}")


def project_type() -> dict:
    """The declaration that makes .plbl a file type of its own, which the extensions are registered for."""
    return {
        "UTTypeIdentifier": PROJECT_TYPE, "UTTypeDescription": "Pliable project", "UTTypeConformsTo": ["public.data"],
        "UTTypeIconFile": "icon.icns", "UTTypeTagSpecification": {"public.filename-extension": ["plbl"]},
    }


def project_document() -> dict:
    """The declaration that Pliable.app opens project files (a double-click, Open With)."""
    return {"CFBundleTypeName": "Pliable project", "CFBundleTypeRole": "Editor", "LSHandlerRank": "Owner",
            "LSItemContentTypes": [PROJECT_TYPE], "CFBundleTypeIconFile": "icon.icns"}


def extension_info(name: str, point: str, principal: str, identifier: str, version: str) -> dict:
    """The Info.plist of one Quick Look extension."""
    attributes: dict = {"QLSupportedContentTypes": [PROJECT_TYPE]}
    if point.endswith(".preview"):
        attributes.update({"QLSupportsSearchableItems": False, "QLIsDataBasedPreview": False})
    else:
        attributes["QLThumbnailMinimumDimension"] = 0
    return {
        "CFBundleName": name, "CFBundleDisplayName": name, "CFBundleExecutable": name,
        "CFBundleIdentifier": f"{identifier}.{name}", "CFBundlePackageType": "XPC!",
        "CFBundleShortVersionString": version, "CFBundleVersion": version,
        "CFBundleSupportedPlatforms": ["MacOSX"], "LSMinimumSystemVersion": MINIMUM_SYSTEM,
        "NSExtension": {"NSExtensionPointIdentifier": point, "NSExtensionPrincipalClass": f"{name}.{principal}",
                        "NSExtensionAttributes": attributes},
    }


def flatten_headers(archive: Path, target: Path) -> int:
    """Every header of the needed toolkits, from the source archive into one folder (the kernel's headers include each
    other by bare file name). Returns how many were written."""
    target.mkdir(parents=True)
    count = 0
    with tarfile.open(archive) as source:
        for member in source:
            inside = member.name.partition("/")[2]  # without the archive's top folder
            if member.isfile() and inside.startswith(HEADER_FOLDERS) and inside.endswith(HEADER_SUFFIXES):
                (target / Path(inside).name).write_bytes(source.extractfile(member).read())
                count += 1
    return count


def kernel_headers(version: str, cache: Path) -> Path:
    """The folder of kernel headers for this version, downloaded and unpacked the first time."""
    if version not in KERNEL_SOURCES:
        sys.exit(f"The frozen core carries kernel {version}, and build_quicklook.py has no source archive pinned for it: add one to KERNEL_SOURCES")
    target = cache / f"kernel-headers-{version}"
    if target.is_dir():
        return target
    url, expected = KERNEL_SOURCES[version]
    archive = cache / f"kernel-source-{version}.tar.gz"
    urllib.request.urlretrieve(url, archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != expected:
        archive.unlink()
        sys.exit(f"The kernel source from {url} has SHA-256 {digest}, expected {expected}; not using it")
    unpacking = cache / f"kernel-headers-{version}.part"
    shutil.rmtree(unpacking, ignore_errors=True)
    flatten_headers(archive, unpacking)
    unpacking.rename(target)
    archive.unlink()
    return target


def compile_mesher(sources: Path, headers: Path, work: Path, target: str) -> Path:
    """The mesher's object file, shared by both extensions."""
    built = work / "plblmesh.o"
    subprocess.run(["clang++", "-std=c++17", "-O2", "-target", target, "-w", "-I", str(headers), "-c", str(sources / "plblmesh.cpp"), "-o", str(built)], check=True)
    return built


def build_extension(plugins: Path, sources: Path, mesher: Path, internal: Path, kernel: str, target: str, extension: tuple[str, str, str, str], info: dict) -> Path:
    """One signed .appex in the bundle's PlugIns folder."""
    name, source = extension[0], extension[1]
    contents = plugins / f"{name}.appex" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    libraries = [part for library in KERNEL_LIBRARIES for part in ("-Xlinker", str(internal / f"lib{library}.{kernel}.dylib"))]
    subprocess.run(["swiftc", "-swift-version", "5", "-O", "-target", target, "-module-name", name, "-application-extension",
                    "-import-objc-header", str(sources / "plblmesh.h"), str(sources / "Scene.swift"), str(sources / source), str(mesher),
                    *libraries, "-lz", "-lc++", "-Xlinker", "-e", "-Xlinker", "_NSExtensionMain",
                    "-Xlinker", "-rpath", "-Xlinker", KERNEL_FROM_EXTENSION, "-o", str(contents / "MacOS" / name)], check=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--sign", "-", "--entitlements", str(sources / "extension.entitlements"), str(contents.parent)], check=True)
    return contents.parent


def add_quicklook(contents: Path, sources: Path, cache: Path, identifier: str, version: str, machine: str) -> None:
    """Build both extensions into Pliable.app/Contents/PlugIns. The bundle is signed by the caller afterwards."""
    internal = contents / "Resources" / "core" / "_internal"
    kernel = kernel_version(internal)
    headers = kernel_headers(kernel, cache)
    target = f"{machine}-apple-macos{MINIMUM_SYSTEM}"
    work = cache / "quicklook-build"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    mesher = compile_mesher(sources, headers, work, target)
    for extension in EXTENSIONS:
        info = extension_info(extension[0], extension[2], extension[3], identifier, version)
        build_extension(contents / "PlugIns", sources, mesher, internal, kernel, target, extension, info)
    shutil.rmtree(work)
