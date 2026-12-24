"""Where each face of a tool's input went: the history of one tool run, from the kernel's own operations.

While a tool runs (`recording`, opened by Tool.execute), the shared helpers hand every kernel operation whose result
they use to `record`. `traced` then follows each face of the input forward through all of them (Modified, then
Generated), repeating until nothing new is learned, so the order of the operations and attempts that were thrown away
do not matter: an attempt's faces never reach the result. The answer is one BRepTools_History from the input's faces to
the result's: modified (kept, or split into several faces, or merged with others), generated (new faces made from it),
removed, or no entry (the same face, unchanged). A result face nothing explains is new.

Faces only; nothing is replayed and no document framework is used. See docs/protocol.md ("Keep the face history").
"""

from collections.abc import Iterator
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


def record_replacement(pairs: list[tuple[TopoDS_Shape, TopoDS_Shape]]) -> None:
    """Report the (old face, new face) pairs where the tool makes a new face the user would call the old one, such as
    the end of a push/pull: the old face then reads as modified into the new one instead of removed. Only for a face
    the tool takes away; the new face may still be cut, merged or lost by the operations after it."""
    if _made.get() is None or not pairs:
        return
    history = BRepTools_History()
    for old, new in pairs:
        history.AddModified(old, new)
    record(history)


def recorded() -> list | None:
    """The operations reported so far in this run, or None outside a run (the merge memory keeps a slice of them)."""
    return _made.get()


def _history(maker: Any) -> Any:
    history = getattr(maker, "History", None)
    return history() if history is not None else maker


def _shapes(found: Any) -> list[TopoDS_Shape]:
    """The shapes of an OCCT list; First/Last avoid iterating, which is about a hundred times slower from Python."""
    size = found.Size()
    if size == 0:
        return []
    if size == 1:
        return [found.First()]
    if size == 2:
        return [found.First(), found.Last()]
    return list(found)


def _query(history: Any, method: str, shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    try:
        found = getattr(history, method)(shape)
    except Exception:  # some makers raise for a shape they never saw instead of answering with an empty list
        return []
    return [s for s in _shapes(found) if s.ShapeType() == TopAbs_FACE]


class _Labels:
    """Faces met while tracing, each with the input faces it descends from and whether any step generated it."""

    def __init__(self) -> None:
        self.items: list[list] = []  # [face, sources (frozenset of input positions), generated]
        self._buckets: dict[int, list[int]] = {}

    def find(self, shape: TopoDS_Shape) -> int | None:
        for i in self._buckets.get(hash(shape), ()):
            if self.items[i][0].IsSame(shape):
                return i
        return None

    def add(self, shape: TopoDS_Shape, sources: frozenset, generated: bool) -> bool:
        i = self.find(shape)
        if i is None:
            self._buckets.setdefault(hash(shape), []).append(len(self.items))
            self.items.append([shape, sources, generated])
            return True
        _, old, was = self.items[i]
        if sources <= old and was <= generated:
            return False
        self.items[i] = [shape, old | sources, was and generated]
        return True


def _propagate(labels: _Labels, histories: list) -> None:
    """Ask every history about every label until nothing new is learned; a label is asked again only when it changed."""
    asked: list[dict[int, tuple]] = [{} for _ in histories]
    for _ in range(PASSES):
        changed = False
        for history, seen in zip(histories, asked):
            for i in range(len(labels.items)):
                face, sources, generated = labels.items[i]
                if seen.get(i) == (sources, generated):
                    continue
                seen[i] = (sources, generated)
                for method, makes in (("Modified", generated), ("Generated", True)):
                    for new in _query(history, method, face):
                        changed |= labels.add(new, sources, makes)
        if not changed:
            return


def traced(before: TopoDS_Shape, after: TopoDS_Shape, made: list) -> BRepTools_History:
    """The history of the faces of `before` in `after`, through the kernel operations `made` (see the module notes)."""
    inputs = sub_shapes(before, TopAbs_FACE)
    labels = _Labels()
    for position, face in enumerate(inputs):
        labels.add(face, frozenset({position}), False)
    _propagate(labels, [_history(m) for m in made])
    history, reached = BRepTools_History(), set()
    for face in sub_shapes(after, TopAbs_FACE):
        i = labels.find(face)
        if i is None:
            continue  # new: nothing made it from an input face
        _, sources, generated = labels.items[i]
        same = [p for p in sources if inputs[p].IsSame(face)]
        if same:
            reached.update(same)
            continue
        for p in sources:
            (history.AddGenerated if generated else history.AddModified)(inputs[p], face)
            reached.add(p)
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
    return [i for f in _shapes(history.Modified(face)) if (i := after.face_id(f)) is not None]
