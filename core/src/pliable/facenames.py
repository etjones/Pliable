"""The face-id table: a name (a number) for each face of a document state that stays with the face across edits.

Face ids are positions in one state's topology and change with every edit; a face's name is carried from the state
before through the edit's face history (facehistory.py): an unchanged face, or one modified into exactly one face,
keeps its name. Every other face of the new state gets a new name: faces made by the edit, the pieces of a split face
and a face several faces were merged into (which piece of a split, if any, keeps the name is the owner's rule still to
come). Without a history only unchanged faces keep their names. Names are never reused within a document.
"""

from dataclasses import dataclass

from OCP.BRepTools import BRepTools_History

from .facehistory import successors
from .topology import Topology


@dataclass(frozen=True)
class FaceNames:
    names: tuple[int, ...]  # by face id
    next: int  # the next unused name


def fresh(topology: Topology) -> FaceNames:
    """Names for a state with no state before it (a new or opened document)."""
    return FaceNames(tuple(range(topology.face_count)), topology.face_count)


def carried(before: Topology, names: FaceNames, after: Topology, history: BRepTools_History | None) -> FaceNames:
    """The names of `after`, the state an edit made from `before` (named `names`), through the edit's `history`."""
    claims: dict[int, list[int]] = {}
    for i, face in before.faces():
        targets = successors(face, after, history)
        if len(targets) == 1:
            claims.setdefault(targets[0], []).append(names.names[i])
    out, next_name = [], names.next
    for j in range(after.face_count):
        claimed = claims.get(j, [])
        if len(claimed) == 1:
            out.append(claimed[0])
        else:  # new, a piece of a split, or several faces merged into one
            out.append(next_name)
            next_name += 1
    return FaceNames(tuple(out), next_name)
