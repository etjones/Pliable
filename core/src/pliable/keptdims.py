"""Kept dimensions: a distance between two flat faces that the model holds until it is changed on purpose.

A kept dimension is a plain dict stored with each document state, so it travels with undo and redo:

    {"id": 3, "value": 40.0, "anchor": [x, y, z], "ends": [{"origin": [x, y, z], "normal": [x, y, z]}, {...}]}

`anchor` is where the dimension is drawn from: an end of the edge it was kept on, or the middle of its first face.

Each end is the plane of a flat face with the face's outward normal, not a face id: ids change with every edit, a
plane does not change until that face itself is moved. After a tool has run, `enforce` finds every end again on the
result. A change that moves one end alone, or removes one, is refused; faces that move together (a stretch of both,
a whole-body move) keep the dimension, and its planes go with them. Nothing here drops a kept dimension.

The dicts are written to project and autosave files as they are (`from_json` checks them when a file is read).

Prototype limits: planes are matched across the whole model (not per body), and only tool runs are checked (deleting
a body is not).
"""

from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Pnt, gp_Trsf

from . import dimedit
from .ops import OperationError, OpResult, planar_normal
from .tools import Selection
from .topology import Topology

TOLERANCE = 1e-6

Vector = tuple[float, float, float]


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _scaled(v, k: float) -> Vector:
    return (v[0] * k, v[1] * k, v[2] * k)


def _added(a, b) -> list[float]:
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def _same_vector(a, b) -> bool:
    return all(abs(x - y) < TOLERANCE for x, y in zip(a, b))


def _vector(value) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("a kept dimension needs three numbers for a point or a direction")
    return [float(v) for v in value]


def from_json(data) -> list[dict]:
    """The kept dimensions read from a file, checked; raises ValueError, KeyError or TypeError when they are damaged."""
    kept = []
    for entry in data or []:
        ends = [{"origin": _vector(end["origin"]), "normal": _vector(end["normal"])} for end in entry["ends"]]
        if len(ends) != 2:
            raise ValueError("a kept dimension has two ends")
        kept.append({"id": int(entry["id"]), "value": float(entry["value"]), "anchor": _vector(entry["anchor"]), "ends": ends})
    if len({entry["id"] for entry in kept}) != len(kept):
        raise ValueError("two kept dimensions share an id")
    return kept


def end_of(face) -> dict:
    """The plane of a flat face as an end of a kept dimension."""
    normal = planar_normal(face)
    if normal is None:
        raise OperationError("a kept dimension needs flat faces")
    origin = BRepAdaptor_Surface(face).Plane().Location()
    return {"origin": [origin.X(), origin.Y(), origin.Z()], "normal": [normal.X(), normal.Y(), normal.Z()]}


def _offset(end: dict, face) -> float | None:
    """How far the plane of `face` lies from `end` along the end's normal, or None when it does not face the same way."""
    normal = planar_normal(face)
    if normal is None or _dot((normal.X(), normal.Y(), normal.Z()), end["normal"]) < 1 - TOLERANCE:
        return None
    at = BRepAdaptor_Surface(face).Plane().Location()
    return _dot((at.X() - end["origin"][0], at.Y() - end["origin"][1], at.Z() - end["origin"][2]), end["normal"])


def faces_on(topology: Topology, end: dict) -> list[int]:
    """Ids of the faces that lie on the plane of `end` and face the same way."""
    return [i for i, face in topology.faces() if (d := _offset(end, face)) is not None and abs(d) < TOLERANCE]


def distance(kept: dict) -> float:
    a, b = kept["ends"]
    return abs(_dot([q - p for p, q in zip(a["origin"], b["origin"])], a["normal"]))


def _end_faces(topology: Topology, selection: Selection) -> list[int]:
    """The two flat faces a selection's distance is measured between: two selected faces, or the faces at the ends of one straight edge."""
    if len(selection.faces) == 2 and not selection.edges:
        dimedit.plan(topology, selection, "face_distance")  # raises unless they are flat and parallel
        return list(selection.faces)
    if len(selection.edges) == 1 and not selection.faces:
        return [dimedit.plan(topology, selection, "edge_length", flip).selection["faces"][0] for flip in (False, True)]
    raise OperationError("only the distance between two flat faces, or the length of a straight edge, can be kept")


def _anchor(topology: Topology, selection: Selection, first_face: int) -> Vector:
    """Where a new kept dimension is drawn from: the start of the selected edge, else the middle of its first face."""
    if selection.edges:
        curve = BRepAdaptor_Curve(topology.edge(selection.edges[0]))
        at = curve.Value(curve.FirstParameter())
        return (at.X(), at.Y(), at.Z())
    return _centre(topology.face(first_face))


def make(topology: Topology, selection: Selection, kept_id: int) -> dict:
    """A kept dimension for the selection at its present value."""
    faces = _end_faces(topology, selection)
    ends = [end_of(topology.face(i)) for i in faces]
    kept = {"id": kept_id, "value": 0.0, "anchor": list(_anchor(topology, selection, faces[0])), "ends": ends}
    kept["value"] = distance(kept)
    return kept


def matching(topology: Topology, selection: Selection, kept: list[dict]) -> int | None:
    """The id of the kept dimension that measures the same two planes as the selection, or None."""
    try:
        ends = [end_of(topology.face(i)) for i in _end_faces(topology, selection)]
    except OperationError:
        return None
    for entry in kept:
        for mine in (ends, ends[::-1]):
            if all(_same_plane(a, b) for a, b in zip(mine, entry["ends"])):
                return entry["id"]
    return None


def _same_plane(a: dict, b: dict) -> bool:
    return _dot(a["normal"], b["normal"]) > 1 - TOLERANCE and abs(_dot([q - p for p, q in zip(a["origin"], b["origin"])], a["normal"])) < TOLERANCE


def intact(topology: Topology, kept: dict) -> bool:
    """True when both ends are found on the model."""
    return all(faces_on(topology, end) for end in kept["ends"])


def _centre(face) -> Vector:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(face, box, False, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    return ((lo.X() + hi.X()) / 2, (lo.Y() + hi.Y()) / 2, (lo.Z() + hi.Z()) / 2)


def describe(topology: Topology, kept: dict) -> dict:
    """The kept dimension for the page: its id, its value, whether both ends are found, and the two points to draw it between."""
    a, b = kept["ends"]
    anchor = kept["anchor"]
    start = _added(anchor, _scaled(a["normal"], _dot([q - p for p, q in zip(anchor, a["origin"])], a["normal"])))  # the anchor, on the first plane
    gap = _dot([q - p for p, q in zip(start, b["origin"])], a["normal"])
    return {"id": kept["id"], "value": kept["value"], "intact": intact(topology, kept), "points": [start, _added(start, _scaled(a["normal"], gap))]}


def _transformed(end: dict, trsf: gp_Trsf) -> dict:
    origin = gp_Pnt(*end["origin"]).Transformed(trsf)
    normal = gp_Dir(*end["normal"]).Transformed(trsf)
    return {"origin": [origin.X(), origin.Y(), origin.Z()], "normal": [normal.X(), normal.Y(), normal.Z()]}


def _carried(after: Topology, kept: dict, moved: dict) -> dict:
    """`kept` after a whole-body move: its ends moved with the body that carries them, when they are found there."""
    for trsf in moved.values():
        anchor = gp_Pnt(*kept["anchor"]).Transformed(trsf)
        candidate = {**kept, "anchor": [anchor.X(), anchor.Y(), anchor.Z()], "ends": [_transformed(end, trsf) for end in kept["ends"]]}
        if intact(after, candidate):
            return candidate
    return kept


def _faces(shapes: list) -> list:
    """The faces among tracked shapes, as faces (a tool may hand them over as plain shapes)."""
    return [TopoDS.Face(shape) for shape in shapes if shape.ShapeType() == TopAbs_FACE]


def _new_offsets(before: Topology, faces: list, end: dict) -> set[float]:
    """Offsets along the end's normal of the planes among `faces` that no face of `before` lay on."""
    old = {round(d, 6) for _, face in before.faces() if (d := _offset(end, face)) is not None}
    return {round(d, 6) for face in faces if (d := _offset(end, face)) is not None} - old


def _new_planes(before: Topology, after: Topology, tracked: list, end: dict) -> set[float]:
    """Where a missing end may have gone: the offsets of the new planes among the faces the tool tracked, else among
    all faces of the result. One offset is the answer; none means the face is gone; several cannot be told apart."""
    for faces in (_faces(tracked), [face for _, face in after.faces()]):
        offsets = _new_offsets(before, faces, end)
        if offsets:
            return offsets
    return set()


def _label(kept: dict) -> str:
    return f"The distance of {kept['value']:g}"


def _moved_end(end: dict, move: Vector) -> dict:
    return {"origin": _added(end["origin"], move), "normal": list(end["normal"])}


def _shifted(kept: dict, moves: list[Vector]) -> dict:
    """`kept` with each end moved by its vector; the anchor goes with the first end."""
    return {**kept, "anchor": _added(kept["anchor"], moves[0]), "ends": [_moved_end(end, move) for end, move in zip(kept["ends"], moves)]}


def _shift(before: Topology, after: Topology, tracked: list, kept: dict, end: dict) -> float:
    """How far `end` moved along its normal (0 when it is still found); raises when it is gone or cannot be traced."""
    if faces_on(after, end):
        return 0.0
    offsets = _new_planes(before, after, tracked, end)
    if not offsets:
        raise OperationError(f"{_label(kept)} is kept, and this change would remove a face it measures; release the dimension first")
    if len(offsets) > 1:  # its faces moved, and which plane each went to cannot be told
        raise OperationError(f"{_label(kept)} is kept, and this edit would change it; release the dimension first")
    return offsets.pop()


def _settled(before: Topology, after: Topology, tracked: list, kept: dict, released: bool) -> dict:
    """One kept dimension on the result, with its ends where they are now; raises when the result would change or lose it."""
    moves = [_scaled(end["normal"], _shift(before, after, tracked, kept, end)) for end in kept["ends"]]
    moved = _shifted(kept, moves)
    if _same_vector(*moves):  # nothing moved, or both faces moved together
        return moved
    if released:  # the value itself is being set: the ends go where the edit put them
        return {**moved, "value": distance(moved)}
    raise OperationError(f"{_label(kept)} is kept, and this change would move one of its faces; release the dimension or type a new value into it")


def enforce(before: Topology, after: Topology, result: OpResult, kept: list[dict], released: int | None = None) -> list[dict]:
    """The kept dimensions as they are on a tool's result (`after`), or OperationError when the result would change one.

    A whole-body move carries a dimension along, and faces that move together keep it; a change that moves one of its
    faces alone, or removes one, is refused. `released` is the id of a kept dimension whose value this very edit sets,
    so it takes the new value. A dimension whose faces were already missing before the tool ran is left as it is."""
    tracked = list(result.tracked_faces)
    held = []
    for entry in kept:
        if not intact(before, entry):
            held.append(entry)
            continue
        carried = _carried(after, entry, result.moved) if result.moved else entry
        held.append(_settled(before, after, tracked, carried, entry["id"] == released))
    return held
