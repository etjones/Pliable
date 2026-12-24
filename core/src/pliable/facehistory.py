"""Where each face of a tool's input went: the history of one tool run, from the kernel's own operations.

While a tool runs (`recording`, opened by Tool.execute), the shared helpers hand every kernel operation whose result
they use to `record`. `traced` then follows each face of the input forward through all of them (Modified, then
Generated), repeating until nothing new is learned, so the order of the operations and attempts that were thrown away
do not matter: an attempt's faces never reach the result. The answer is one BRepTools_History from the input's faces to
the result's: modified (kept, or split into several faces, or merged with others), generated (new faces made from it),
removed, or no entry (the same face, unchanged). A result face nothing explains is new.

Faces only; nothing is replayed and no document framework is used. See docs/protocol.md ("Keep the face history").
"""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from OCP.BRepTools import BRepTools_History
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS_Shape

from .subshapes import sub_shapes

PASSES = 6  # the measurement (scripts/history_coverage.py) never needed more than three

_made: ContextVar[list | None] = ContextVar("face_history", default=None)


@contextmanager
def recording() -> Iterator[list]:
    """Collect the kernel operations the helpers report while a tool runs; yields the list they are added to."""
    made: list = []
    token = _made.set(made)
    try:
        yield made
    finally:
        _made.reset(token)


def record(*makers: Any) -> None:
    """Report kernel operations whose result is used (makers with Modified/Generated, or with History()). Nothing
    happens outside a tool run. The history itself is read only when the run is traced, so previews pay nothing."""
    made = _made.get()
    if made is not None:
        made.extend(m for m in makers if m is not None)


class Copied:
    """A copy and the shape it copied. A copy answers slowly for a face it never saw (about 1.5 ms: it raises inside),
    so its history is built from the copied shape's own faces instead, when the run is traced."""

    def __init__(self, copy: Any, source: TopoDS_Shape) -> None:
        self.copy, self.source = copy, source

    def History(self) -> BRepTools_History:
        history = BRepTools_History()
        for face in sub_shapes(self.source, TopAbs_FACE):
            copied = self.copy.ModifiedShape(face)
            if not copied.IsSame(face):
                history.AddModified(face, copied)
        return history


def record_copy(copy: Any, source: TopoDS_Shape) -> None:
    """Report a BRepBuilderAPI_Copy of `source` (see `Copied`)."""
    record(Copied(copy, source))


class _Pairs:
    """(Old face, new face) pairs a tool reports, worked out only when the run is traced."""

    def __init__(self, pairs: Callable[[], Iterable[tuple[TopoDS_Shape, TopoDS_Shape]]], generated: bool = False) -> None:
        self.pairs, self.generated = pairs, generated


class _PairTable:
    """The history of all the pairs of a run, asked like a kernel history. One table, so an array of many copies is not
    asked copy by copy; plain lists, because reading a kernel list of several faces from Python is slow."""

    def __init__(self, reported: list[_Pairs]) -> None:
        self._found: dict[bool, dict[int, list[tuple[TopoDS_Shape, TopoDS_Shape]]]] = {False: {}, True: {}}
        for item in reported:
            for old, new in item.pairs():
                self._found[item.generated].setdefault(hash(old), []).append((old, new))

    def _of(self, shape: TopoDS_Shape, generated: bool) -> list[TopoDS_Shape]:
        return [new for old, new in self._found[generated].get(hash(shape), ()) if old.IsSame(shape)]

    def Modified(self, shape: TopoDS_Shape) -> list[TopoDS_Shape]:
        return self._of(shape, False)

    def Generated(self, shape: TopoDS_Shape) -> list[TopoDS_Shape]:
        return self._of(shape, True)


def record_placed(before: TopoDS_Shape, after: TopoDS_Shape) -> None:
    """Report that `after` is `before` put somewhere else (`Moved` with a location): the same faces in the same order."""
    record(_Pairs(lambda: zip(sub_shapes(before, TopAbs_FACE), sub_shapes(after, TopAbs_FACE), strict=True)))


def record_offset(maker: Any, source: TopoDS_Shape) -> None:
    """Report an offset of the whole of `source`. The kernel calls each moved face generated from the old one; to the
    user it is the old face, further out or in. The rounds an offset adds along edges and corners stay new faces."""
    record(_Pairs(lambda: ((face, new) for face in sub_shapes(source, TopAbs_FACE) for new in _query(maker, "Generated", face))))


def record_offspring(copy: Any, source: TopoDS_Shape) -> None:
    """Report a copy (a transform or a BRepBuilderAPI_Copy of `source`) that is added beside the original: its faces are
    new faces made from the original's, so the original keeps being the old face and the copy only knows its parent."""
    record(_Pairs(lambda: ((face, copy.ModifiedShape(face)) for face in sub_shapes(source, TopAbs_FACE)), generated=True))


def record_replacement(pairs: list[tuple[TopoDS_Shape, TopoDS_Shape]]) -> None:
    """Report the (old face, new face) pairs where the tool makes a new face the user would call the old one, such as
    the end of a push/pull: the old face then reads as modified into the new one instead of removed. Only for a face
    the tool takes away; the new face may still be cut, merged or lost by the operations after it."""
    record(_Pairs(lambda: pairs))


def record_made(pairs: list[tuple[TopoDS_Shape, TopoDS_Shape]]) -> None:
    """Report (old face, new face) pairs where the new face is made from the old one, which stays: the solid that cuts a
    copy of a hole."""
    record(_Pairs(lambda: pairs, generated=True))


def recorded() -> list | None:
    """The operations reported so far in this run, or None outside a run (the merge memory keeps a slice of them)."""
    return _made.get()


def _history(maker: Any) -> Any:
    history = getattr(maker, "History", None)
    return history() if history is not None else maker


def _histories(made: list) -> list:
    """The histories of the operations `made`, all reported pairs as one."""
    return [_PairTable([m for m in made if isinstance(m, _Pairs)])] + [_history(m) for m in made if not isinstance(m, _Pairs)]


def shapes_of(found: Any) -> list[TopoDS_Shape]:
    """The shapes of an OCCT list. Taken one by one off a copy: iterating the list from Python is hundreds of times slower."""
    if isinstance(found, list):
        return found
    size = found.Size()
    if size == 0:
        return []
    if size == 1:
        return [found.First()]
    left, out = type(found)(found), []
    while left.Size():
        out.append(left.First())
        left.RemoveFirst()
    return out


def _query(history: Any, method: str, shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    try:
        found = getattr(history, method)(shape)
    except Exception:  # some makers raise for a shape they never saw instead of answering with an empty list
        return []
    return [s for s in shapes_of(found) if s.ShapeType() == TopAbs_FACE]


class _Labels:
    """Faces met while tracing, each with the input faces it is (`kept`: only Modified steps lead to it) and the input
    faces it was made from (`made`: some step on the way generated it)."""

    def __init__(self) -> None:
        self.items: list[tuple[TopoDS_Shape, frozenset, frozenset]] = []  # (face, kept, made), as input positions
        self._buckets: dict[int, list[int]] = {}

    def find(self, shape: TopoDS_Shape) -> int | None:
        for i in self._buckets.get(hash(shape), ()):
            if self.items[i][0].IsSame(shape):
                return i
        return None

    def add(self, shape: TopoDS_Shape, kept: frozenset, made: frozenset) -> bool:
        i = self.find(shape)
        if i is None:
            self._buckets.setdefault(hash(shape), []).append(len(self.items))
            self.items.append((shape, kept, made))
            return True
        _, was_kept, was_made = self.items[i]
        if kept <= was_kept and made <= was_made:
            return False
        self.items[i] = (shape, was_kept | kept, was_made | made)
        return True


def _propagate(labels: _Labels, histories: list) -> None:
    """Ask every history about every label until nothing new is learned; a label is asked again only when it changed."""
    asked: list[dict[int, tuple]] = [{} for _ in histories]
    for _ in range(PASSES):
        changed = False
        for history, seen in zip(histories, asked):
            for i in range(len(labels.items)):
                face, kept, made = labels.items[i]
                if seen.get(i) == (kept, made):
                    continue
                seen[i] = (kept, made)
                for new in _query(history, "Modified", face):
                    changed |= labels.add(new, kept, made)
                for new in _query(history, "Generated", face):
                    changed |= labels.add(new, frozenset(), kept | made)
        if not changed:
            return


def traced(before: TopoDS_Shape, after: TopoDS_Shape, made: list) -> BRepTools_History:
    """The history of the faces of `before` in `after`, through the kernel operations `made` (see the module notes)."""
    inputs = sub_shapes(before, TopAbs_FACE)
    labels = _Labels()
    for position, face in enumerate(inputs):
        labels.add(face, frozenset({position}), frozenset())
    _propagate(labels, _histories(made))
    history, reached, told = BRepTools_History(), set(), set()
    for face in sub_shapes(after, TopAbs_FACE):
        i = labels.find(face)
        if i is None or i in told:
            continue  # new (nothing made it from an input face), or a face two bodies share, met again in the second
        told.add(i)
        _, kept, parents = labels.items[i]
        same = [p for p in kept if inputs[p].IsSame(face)]
        if same:
            reached.update(same)
            continue
        for p in kept:
            history.AddModified(inputs[p], face)
        for p in parents - kept:
            history.AddGenerated(inputs[p], face)
        reached |= kept | parents
    for position, face in enumerate(inputs):
        if position not in reached:
            history.Remove(face)
    return history


def chained(first: BRepTools_History, then: BRepTools_History) -> BRepTools_History:
    """`first` followed by `then` (from the faces of the shape `first` starts from to the faces `then` ends in).
    `first` is changed in place and returned."""
    first.Merge(then)
    return first


def successors(face: TopoDS_Shape, after: Any, history: BRepTools_History | None) -> list[int]:
    """The ids in `after` (a Topology) of the faces `face` became: itself when unchanged, else every face the history
    says it was modified into (more than one when it was split). Empty when it is gone or nothing says."""
    same = after.face_id(face)
    if same is not None:
        return [same]
    if history is None:
        return []
    return [i for f in shapes_of(history.Modified(face)) if (i := after.face_id(f)) is not None]


def offspring(face: TopoDS_Shape, after: Any, history: BRepTools_History | None) -> list[int]:
    """The ids in `after` (a Topology) of the faces made from `face`: its copies, the inner wall of a shell."""
    if history is None:
        return []
    return [i for f in shapes_of(history.Generated(face)) if (i := after.face_id(f)) is not None]


def repeated_faces(shape: TopoDS_Shape, after: Any, history: BRepTools_History) -> list[tuple[int, int]]:
    """(original, copy) ids in `after` for the faces of `shape`, the state in between, that `history` both leads on and
    copies: what mirror mode adds on the other side of a change."""
    return [(kept[0], copy) for face in sub_shapes(shape, TopAbs_FACE) if (made := offspring(face, after, history)) and (kept := successors(face, after, history)) for copy in made if copy not in kept]
