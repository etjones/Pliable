"""Kept dimensions: a distance between two flat faces that the model holds until it is changed on purpose.

A kept dimension is a plain dict stored with each document state, so it travels with undo and redo:

    {"id": 3, "value": 40.0, "anchor": [x, y, z], "ends": [{"origin": [x, y, z], "normal": [x, y, z]}, {...}]}

`anchor` is where the dimension is drawn from: an end of the edge it was kept on, or the middle of its first face.

Each end is the plane of a flat face with the face's outward normal, not a face id: ids change with every edit, a
plane does not change until that face itself is moved. After a tool has run, `enforce` finds every end again on the
result. An end that moved takes the other end with it (a push/pull of the faces on the other plane by the same
amount), so the value holds; a dimension whose end cannot be found or whose value cannot be restored refuses the
edit. Nothing here drops a kept dimension.

Prototype limits: planes are matched across the whole model (not per body), and only tool runs are checked (deleting
a body is not).
"""

import copy
from dataclasses import dataclass, field
from typing import Callable

from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Pnt, gp_Trsf

from . import dimedit
from .ops import OperationError, OpResult, planar_normal
from .tools import Selection, get_tool
from .topology import Topology

TOLERANCE = 1e-6
MAX_ROUNDS = 8  # passes over the kept dimensions before a chain that does not settle refuses the edit

Vector = tuple[float, float, float]


@dataclass
class Outcome:
    """What `enforce` made of a tool result: the result to use, the kept dimensions after it, and which ones acted."""

    result: OpResult
    kept: list[dict]
    driving: list[int] = field(default_factory=list)  # ids of the kept dimensions that moved another face


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _scaled(v, k: float) -> Vector:
    return (v[0] * k, v[1] * k, v[2] * k)


def _added(a, b) -> list[float]:
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def _same_vector(a, b) -> bool:
    return all(abs(x - y) < TOLERANCE for x, y in zip(a, b))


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


def _traced(before: Topology, after: Topology, tracked: list, end: dict) -> float | None:
    """How far a missing end moved along its normal: the one new plane among the faces the tool tracked, else among
    all faces of the result. None when there is no single answer."""
    for faces in (_faces(tracked), [face for _, face in after.faces()]):
        offsets = _new_offsets(before, faces, end)
        if len(offsets) == 1:
            return offsets.pop()
        if len(offsets) > 1:
            return None
    return None


def _refollowed(after: Topology, faces: list) -> list:
    """The tracked faces on the model a repair made: the same face where it survived, else the nearest face on its plane."""
    result = []
    for face in _faces(faces):
        if after.face_id(face) is not None:
            result.append(face)
            continue
        if planar_normal(face) is None:
            continue
        candidates = [after.face(i) for i in faces_on(after, end_of(face))]
        if candidates:
            centre = _centre(face)
            result.append(min(candidates, key=lambda f: sum((p - q) ** 2 for p, q in zip(_centre(f), centre))))
    return result


@dataclass
class _Run:
    """The state of one `enforce` call while the kept dimensions are settled."""

    before: Topology
    topology: Topology
    result: OpResult
    topology_of: Callable[[object], Topology]
    preview: bool
    shifts: list[tuple[dict, float]] = field(default_factory=list)  # ends known to have moved, and how far along their normal
    driving: list[int] = field(default_factory=list)

    def shift(self, end: dict) -> float | None:
        """How far `end` moved along its normal (0 when it is still found); None when it cannot be traced."""
        if faces_on(self.topology, end):
            return 0.0
        for known, amount in self.shifts:
            if _same_plane(known, end):
                return amount
        amount = _traced(self.before, self.topology, list(self.result.tracked_faces), end)
        if amount is not None:
            self.shifts.append((copy.deepcopy(end), amount))
        return amount

    def push(self, end: dict, move: Vector, label: str) -> None:
        """Move the faces on the plane of `end` by `move` (a vector along its normal) with a push/pull."""
        amount = _dot(move, end["normal"])
        try:
            pushed = get_tool("push_pull").execute(self.topology, Selection(faces=faces_on(self.topology, end)), {"distance": amount}, preview=self.preview)
        except OperationError as e:
            raise OperationError(f"{label} is kept, and its other face could not move to hold it ({e})") from e
        after = self.topology_of(pushed.shape)
        edges = [e for e in self.result.tracked_edges if after.edge_id(e) is not None]
        vertices = [v for v in self.result.tracked_vertices if after.vertex_id(v) is not None]
        self.result = OpResult(pushed.shape, _refollowed(after, list(self.result.tracked_faces)), edges, vertices, unified=pushed.unified, notice=self.result.notice, merged=pushed.merged)
        self.topology = after
        self.shifts.append((copy.deepcopy(end), amount))


def _label(kept: dict) -> str:
    return f"The distance of {kept['value']:g}"


def _moved_end(end: dict, move: Vector) -> dict:
    return {"origin": _added(end["origin"], move), "normal": list(end["normal"])}


def _shifted(kept: dict, moves: list[Vector]) -> dict:
    """`kept` with each end moved by its vector; the anchor goes with the first end."""
    return {**kept, "anchor": _added(kept["anchor"], moves[0]), "ends": [_moved_end(end, move) for end, move in zip(kept["ends"], moves)]}


def _settle(run: _Run, kept: dict, released: bool) -> tuple[dict, bool]:
    """One kept dimension against the present result: `(the dimension with its ends where they are now, whether a face was pushed)`."""
    shifts = [run.shift(end) for end in kept["ends"]]
    if any(s is None for s in shifts):
        raise OperationError(f"{_label(kept)} is kept, and this change would remove a face it measures; release the dimension first")
    moves = [_scaled(end["normal"], s) for end, s in zip(kept["ends"], shifts)]
    if _same_vector(*moves):
        return _shifted(kept, moves), False
    if released:  # the value itself is being set: the ends go where the edit put them
        changed = _shifted(kept, moves)
        return {**changed, "value": distance(changed)}, False
    still = [abs(s) < TOLERANCE for s in shifts]
    if not any(still):
        raise OperationError(f"{_label(kept)} is kept, and this change moves its two faces by different amounts")
    follower, leader = (0, 1) if still[0] else (1, 0)
    run.push(kept["ends"][follower], moves[leader], _label(kept))
    run.driving.append(kept["id"])
    return _shifted(kept, [moves[leader], moves[leader]]), True


def _check(topology: Topology, kept: dict) -> None:
    if not intact(topology, kept) or abs(distance(kept) - kept["value"]) > TOLERANCE:
        raise OperationError(f"{_label(kept)} is kept, and this change cannot hold it; release the dimension first")


def enforce(before: Topology, result: OpResult, kept: list[dict], topology_of: Callable[[object], Topology], preview: bool, released: int | None = None) -> Outcome:
    """Hold every kept dimension on a tool's result, or raise OperationError.

    `topology_of` makes the topology of a shape (as the result would be previewed); `released` is the id of a kept
    dimension whose value this very edit sets, so it takes the new value instead of being restored.
    A dimension whose ends were already missing before the tool ran is left as it is."""
    live = [entry for entry in kept if intact(before, entry)]
    if not live:
        return Outcome(result, kept)
    run = _Run(before, topology_of(result.shape), result, topology_of, preview)
    current = {entry["id"]: (_carried(run.topology, entry, result.moved) if result.moved else entry) for entry in live}
    for _ in range(MAX_ROUNDS):
        pushed = False
        for kept_id in list(current):
            current[kept_id], moved = _settle(run, current[kept_id], kept_id == released)
            pushed = pushed or moved
        if not pushed:
            break
    else:
        raise OperationError("The kept dimensions could not all be held by this change")
    for entry in current.values():
        _check(run.topology, entry)
    return Outcome(run.result, [current.get(entry["id"], entry) for entry in kept], run.driving)
