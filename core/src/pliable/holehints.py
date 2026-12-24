"""Which face of a rebuilt hole or boss replaces which face of the old one, for the face history.

The hole edits fill the old hole and cut a new one (or cut a boss off and add a new one), so the kernel reports the old
faces as removed and the new ones as coming from the cutting solid. The user sees the same hole, changed: here each old
face is paired with the face of the new solid that plays the same part in the hole, and the pairs are recorded
(facehistory.record_replacement). A part the old hole did not have (the step a counterbore adds) stays a new face.
"""

from typing import TYPE_CHECKING

from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.gp import gp_Dir, gp_Pnt, gp_Vec

from .facehistory import record_made, record_replacement
from .holes import TOL, HoleInfo
from .subshapes import sub_shapes

if TYPE_CHECKING:
    from .shared.hole_groups import Hole


def _along(face: TopoDS_Shape, origin: gp_Pnt, direction: gp_Dir) -> float:
    """The middle of the face's extent along the axis, measured from `origin`."""
    axis = gp_Vec(direction)
    at = []
    for edge in sub_shapes(face, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge(edge))
        first, last = curve.FirstParameter(), curve.LastParameter()
        at += [gp_Vec(origin, curve.Value(t)).Dot(axis) for t in (first, (first + last) / 2, last)]
    return (min(at) + max(at)) / 2


def _part(face: TopoDS_Shape, origin: gp_Pnt, direction: gp_Dir, radius: float, middle: float, through: bool) -> tuple:
    """The part a face plays in a hole: its bore, or the kind of surface at the opening, the far end or the bottom."""
    surface = BRepAdaptor_Surface(TopoDS.Face(face))
    kind = surface.GetType()
    if kind == GeomAbs_Cylinder and abs(surface.Cylinder().Radius() - radius) < TOL:
        return ("bore",)
    if _along(face, origin, direction) < middle:
        return (kind, "opening")
    return (kind, "far end" if through else "bottom")


def _rebuilt_pairs(faces: list, info: HoleInfo, cutter: TopoDS_Shape, offset: gp_Vec | None, changes: dict) -> list[tuple[TopoDS_Shape, TopoDS_Shape]]:
    """The old hole's `faces`, each with the face of the `cutter` that makes it again with `changes`, moved by `offset`."""
    depth, through = changes.get("depth", info.depth), changes.get("through", info.through)
    origin = info.entry if offset is None else info.entry.Translated(offset)
    start = changes.get("start", 0.0)
    new: dict[tuple, list] = {}
    for face in sub_shapes(cutter, TopAbs_FACE):
        part = _part(face, origin, info.direction, changes.get("diameter", info.diameter) / 2, (start + depth) / 2, through)
        new.setdefault(part, []).append(face)
    pairs = []
    for face in faces:
        part = _part(face, info.entry, info.direction, info.diameter / 2, info.depth / 2, info.through)
        if start > 0 and part[-1] == "opening":
            continue  # the bore now starts under a skin of material: its new end is not the old step
        pairs += [(face, replacement) for replacement in new.get(part, [])]
    return pairs


def record_rebuilt_hole(faces: list, info: HoleInfo, cutter: TopoDS_Shape, offset: gp_Vec | None, changes: dict) -> None:
    """Report that the hole `cutter` makes replaces the old hole (`faces`)."""
    record_replacement(_rebuilt_pairs(faces, info, cutter, offset, changes))


def record_copied_hole(faces: list, info: HoleInfo, cutter: TopoDS_Shape, offset: gp_Vec, changes: dict) -> None:
    """Report that the hole `cutter` makes is a copy of the old hole (`faces`), which stays."""
    record_made(_rebuilt_pairs(faces, info, cutter, offset, changes))


def placed_pairs(hole: "Hole", solid: TopoDS_Shape, offset: gp_Vec | None) -> list[tuple[TopoDS_Shape, TopoDS_Shape]]:
    """The faces of an old round hole or boss (`hole.faces`: its wall, more than one face when split, and the flat faces
    that end it), each with the face of the cylinder `solid` that is cut or added in its place, moved by `offset`."""
    placed = hole.origin if offset is None else hole.origin.Translated(offset)
    new = [(_placed_part(face, placed, hole), face) for face in sub_shapes(solid, TopAbs_FACE)]
    old = [(_placed_part(face, hole.origin, hole), face) for face in hole.faces]
    return [(face, replacement) for part, face in old for other, replacement in new if part == other]


def _placed_part(face: TopoDS_Shape, origin: gp_Pnt, hole: "Hole") -> str:
    if BRepAdaptor_Surface(TopoDS.Face(face)).GetType() == GeomAbs_Cylinder:
        return "wall"
    return "start" if _along(face, origin, hole.direction) < hole.length / 2 else "end"
