"""The face-id table: a name (a number) for each face of a document state that stays with the face across edits.

Face ids are positions in one state's topology and change with every edit; a face's name is carried from the state
before through the edit's face history (facehistory.py). The rules (owner, 2026-12-24):

- an unchanged face, or one modified into one face, keeps its name;
- of the pieces of a split face the largest keeps the name (the first in face order among equals); the others get new
  names whose origin is the split face;
- of faces merged into one the largest one's name stays (the oldest name among equals); the others end, and `merged`
  says into which name;
- a copy, and a face made from another (a shell's inner wall), gets a new name whose origin is that face.

A new face with no origin was made by the edit alone. Without a history only unchanged faces keep their names. Names
are never reused within a document. Origins and merges are kept, so a user of the names can tell that a face was split
or merged instead of silently following its largest piece.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools_History
from OCP.GProp import GProp_GProps
from OCP.TopoDS import TopoDS_Face

from .facehistory import offspring, successors
from .topology import Topology

EQUAL = 1e-6  # areas this close (relative) count as the same size


@dataclass(frozen=True)
class Origin:
    """Where a new name came from: the names of the faces it is a `piece` of, or else was copied or made from."""

    parents: tuple[int, ...]
    piece: bool


@dataclass(frozen=True)
class FaceNames:
    names: tuple[int, ...]  # by face id
    next: int  # the next unused name
    origins: dict[int, Origin] = field(default_factory=dict)  # by name; never changed in place
    merged: dict[int, int] = field(default_factory=dict)  # a name that ended in a merge -> the name it was merged into


def fresh(topology: Topology) -> FaceNames:
    """Names for a state with no state before it (a new or opened document)."""
    return FaceNames(tuple(range(topology.face_count)), topology.face_count)


def _area(face: TopoDS_Face) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return abs(props.Mass())


def _largest(items: list[int], area: Callable[[int], float], order: Callable[[int], int]) -> int:
    """The item with the largest area; among equals the one that comes first by `order`."""
    if len(items) == 1:
        return items[0]
    areas = {i: area(i) for i in items}
    enough = max(areas.values()) * (1 - EQUAL)
    return min((i for i in items if areas[i] >= enough), key=order)


def _heirs(before: Topology, names: FaceNames, after: Topology, targets: dict[int, list[int]]) -> tuple[dict[int, int], dict[int, int]]:
    """Which face of `before` gives its name to a face of `after` ({new id: old id}), and the names that end in a merge."""
    claims: dict[int, list[int]] = {}
    for i, found in targets.items():
        if found:
            claims.setdefault(_largest(found, lambda j: _area(after.face(j)), lambda j: j), []).append(i)
    heirs = {j: _largest(olds, lambda i: _area(before.face(i)), lambda i: names.names[i]) for j, olds in claims.items()}
    ended = {names.names[i]: names.names[heirs[j]] for j, olds in claims.items() for i in olds if i != heirs[j]}
    return heirs, ended


def _parents(targets: dict[int, list[int]], names: FaceNames) -> dict[int, tuple[int, ...]]:
    """For each new face id, the names of the old faces that lead to it."""
    parents: dict[int, list[int]] = {}
    for i, found in targets.items():
        for j in found:
            parents.setdefault(j, []).append(names.names[i])
    return {j: tuple(sorted(old)) for j, old in parents.items()}


def carried(before: Topology, names: FaceNames, after: Topology, history: BRepTools_History | None, repeated: list[tuple[int, int]] | None = None) -> FaceNames:
    """The names of `after`, the state an edit made from `before` (named `names`), through the edit's `history`.
    `repeated` are (original, copy) face ids of `after` for copies of faces the edit itself made (mirror mode)."""
    targets = {i: list(dict.fromkeys(successors(face, after, history))) for i, face in before.faces()}
    made = {i: offspring(face, after, history) for i, face in before.faces()}
    heirs, ended = _heirs(before, names, after, targets)
    pieces, sources = _parents(targets, names), _parents(made, names)
    out, next_name, origins = [], names.next, {}
    for j in range(after.face_count):
        if j in heirs:
            out.append(names.names[heirs[j]])
            continue
        if j in pieces or j in sources:
            origins[next_name] = Origin(pieces.get(j) or sources[j], j in pieces)
        out.append(next_name)
        next_name += 1
    for original, copy in repeated or ():
        if copy not in heirs and out[copy] not in origins:
            origins[out[copy]] = Origin((out[original],), False)
    return FaceNames(tuple(out), next_name, {**names.origins, **origins}, {**names.merged, **ended})
