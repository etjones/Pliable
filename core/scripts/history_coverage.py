"""Measure how well OCCT's own operation history explains the faces each tool's result has.

Usage: uv run python scripts/history_coverage.py [TOOL ...] [--fixture NAME ...] [--json PATH]

Every OCCT maker class with history is replaced (before pliable is imported) by a subclass that records each instance.
After a tool runs, the faces of its final result (after face merging) are traced back to the input faces through the
recorded makers' Modified / Generated / IsDeleted, repeated until nothing new is learned. Faces nothing explains are
"untraced"; input faces nothing reaches and no history deletes are "lost". One JSON line per tool and fixture is printed.
This is a measuring script only: production code must not replace OCCT classes.
"""

import argparse
import importlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

RECORDED: list[Any] = []
MODULES = ["BRepAlgoAPI", "BRepBuilderAPI", "BRepFilletAPI", "BRepOffsetAPI", "BRepPrimAPI", "BRepFeat", "BOPAlgo", "ShapeUpgrade"]


def _recording(cls: type) -> type | None:
    def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
        cls.__init__(self, *args, **kwargs)
        RECORDED.append(self)

    try:
        return type(cls.__name__, (cls,), {"__init__": __init__})
    except TypeError:
        return None


def patch_occt() -> list[str]:
    patched = []
    for name in MODULES:
        module = importlib.import_module(f"OCP.{name}")
        for attr, cls in list(vars(module).items()):
            if isinstance(cls, type) and (hasattr(cls, "Modified") or hasattr(cls, "History")) and hasattr(cls, "Shape"):
                sub = _recording(cls)
                if sub is not None:
                    setattr(module, attr, sub)
                    patched.append(attr)
    return patched


PATCHED = patch_occt()

from build123d import Axis, Box, Cylinder, Pos, fillet  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane  # noqa: E402
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_ShapeEnum  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402
from OCP.TopoDS import TopoDS, TopoDS_Shape  # noqa: E402

from pliable.document import Document  # noqa: E402
from pliable.tools import TOOLS, Selection  # noqa: E402
from pliable.topology import Topology  # noqa: E402


def sub_shapes(shape: TopoDS_Shape, kind: TopAbs_ShapeEnum) -> list[TopoDS_Shape]:
    out, explorer = [], TopExp_Explorer(shape, kind)
    while explorer.More():
        s = explorer.Current()
        if not any(s.IsSame(o) for o in out):
            out.append(s)
        explorer.Next()
    return out


class Labels:
    """Shapes with the set of original sources they descend from (empty set = new, made by a maker from nothing)."""

    def __init__(self) -> None:
        self.items: list[list[Any]] = []
        self.buckets: dict[int, list[int]] = {}

    def _index(self, shape: TopoDS_Shape) -> int | None:
        for i in self.buckets.get(hash(shape), []):
            if self.items[i][0].IsSame(shape):
                return i
        return None

    def find(self, shape: TopoDS_Shape) -> tuple[frozenset, str] | None:
        i = self._index(shape)
        return None if i is None else (self.items[i][1], self.items[i][2])

    def add(self, shape: TopoDS_Shape, src: frozenset, kind: str) -> bool:
        i = self._index(shape)
        if i is not None:
            _, old, k = self.items[i]
            if src <= old:
                return False
            self.items[i] = [shape, old | src, k if k == kind else "merged"]
            return True
        self.buckets.setdefault(hash(shape), []).append(len(self.items))
        self.items.append([shape, src, kind])
        return True


def _history(maker: Any) -> Any:
    try:
        return maker.History() if hasattr(maker, "History") else maker
    except Exception:
        return None


def _query(history: Any, method: str, shape: TopoDS_Shape) -> list[TopoDS_Shape]:
    try:
        return list(getattr(history, method)(shape))
    except Exception:
        return []


def _deleted(history: Any, shape: TopoDS_Shape) -> bool:
    for method in ("IsDeleted", "IsRemoved"):
        if hasattr(history, method):
            try:
                return bool(getattr(history, method)(shape))
            except Exception:
                return False
    return False


def _output(maker: Any) -> TopoDS_Shape | None:
    try:
        shape = maker.Shape()
        return None if shape.IsNull() else shape
    except Exception:
        return None


def propagate(labels: Labels, makers: list[Any]) -> None:
    """Follow every labeled shape through every maker's history until nothing new is learned."""
    histories = [h for h in (_history(m) for m in makers) if h is not None]
    seen: dict[int, dict[int, frozenset]] = {i: {} for i in range(len(histories))}
    for _ in range(6):
        changed = False
        for h, history in enumerate(histories):
            for i, (shape, src, kind) in enumerate(list(labels.items)):
                if seen[h].get(i) == src:
                    continue
                seen[h][i] = src
                for new in _query(history, "Modified", shape):
                    changed |= labels.add(new, src, "mod" if kind in ("orig", "mod") else kind)
                for new in _query(history, "Generated", shape):
                    if new.ShapeType() == TopAbs_FACE:
                        changed |= labels.add(new, src, "gen")
        if not changed:
            return


def mark_new(labels: Labels, makers: list[Any]) -> None:
    """Faces of a maker's output that nothing explains are new faces that maker made (primitives, built faces)."""
    for maker in makers:
        shape = _output(maker)
        if shape is None:
            continue
        for face in sub_shapes(shape, TopAbs_FACE):
            if labels.find(face) is None:
                labels.add(face, frozenset(), "new")


def signature(face: TopoDS_Shape) -> tuple:
    surface = BRepAdaptor_Surface(TopoDS.Face(face))
    t = surface.GetType()
    if t == GeomAbs_Plane:
        p = surface.Plane()
        n, o = p.Axis().Direction(), p.Location()
        d = n.X() * o.X() + n.Y() * o.Y() + n.Z() * o.Z()
        return ("plane", round(abs(n.X()), 4), round(abs(n.Y()), 4), round(abs(n.Z()), 4), round(abs(d), 4))
    if t == GeomAbs_Cylinder:
        return ("cyl", round(surface.Cylinder().Radius(), 4))
    return ("other", int(t))


@dataclass
class Trace:
    final_faces: int = 0
    unchanged: int = 0
    mod: int = 0
    merged: int = 0
    gen: int = 0
    new: int = 0
    untraced: int = 0
    untraced_geo: int = 0
    in_deleted: int = 0
    in_lost: int = 0
    in_split: int = 0
    params: dict = field(default_factory=dict)
    makers: dict = field(default_factory=dict)


def _label_inputs(before: TopoDS_Shape) -> tuple[Labels, list[TopoDS_Shape]]:
    labels = Labels()
    in_faces = sub_shapes(before, TopAbs_FACE)
    for i, f in enumerate(in_faces):
        labels.add(f, frozenset({f"F{i}"}), "orig")
    for i, e in enumerate(sub_shapes(before, TopAbs_EDGE)):
        labels.add(e, frozenset({f"E{i}"}), "orig")
    return labels, in_faces


def _classify(result: Trace, kind: str, src: frozenset) -> set[str]:
    faces_src = {s for s in src if s.startswith("F")}
    if kind == "new" and not src:
        result.new += 1
    elif kind == "gen" or not faces_src:
        result.gen += 1
    elif len(faces_src) > 1:
        result.merged += 1
    else:
        result.mod += 1
    return faces_src


def _count_inputs(result: Trace, in_faces: list[TopoDS_Shape], reached: set[str], makers: list[Any]) -> None:
    histories = [h for h in (_history(m) for m in makers) if h is not None]
    for i, f in enumerate(in_faces):
        if f"F{i}" in reached:
            continue
        if any(_deleted(h, f) for h in histories):
            result.in_deleted += 1
        else:
            result.in_lost += 1


def trace(before: TopoDS_Shape, after: TopoDS_Shape, makers: list[Any]) -> Trace:
    labels, in_faces = _label_inputs(before)
    propagate(labels, makers)
    mark_new(labels, makers)
    propagate(labels, makers)
    result = Trace()
    for m in makers:
        result.makers[type(m).__name__] = result.makers.get(type(m).__name__, 0) + 1
    in_sigs = {signature(f) for f in in_faces}
    reached: set[str] = set()
    children: dict[str, int] = {}
    for face in sub_shapes(after, TopAbs_FACE):
        result.final_faces += 1
        same = {f"F{i}" for i, f in enumerate(in_faces) if face.IsSame(f)}
        if same:
            result.unchanged += 1
            reached |= same
            continue
        found = labels.find(face)
        if found is None:
            result.untraced += 1
            result.untraced_geo += signature(face) in in_sigs
            continue
        src, kind = found
        reached |= src
        for s in _classify(result, kind, src):
            children[s] = children.get(s, 0) + 1
    result.in_split = sum(1 for n in children.values() if n > 1)
    _count_inputs(result, in_faces, reached, makers)
    return result


def fixtures() -> dict[str, TopoDS_Shape]:
    box = Box(40, 30, 20)
    holed = box - Pos(10, 5, 0) * Cylinder(4, 20)
    rounded = fillet(holed.edges().filter_by(Axis.Z).sort_by(Axis.X)[-1:], 3)
    two = Box(20, 20, 20) + Pos(30, 0, 0) * Box(20, 20, 20)
    return {"box": box.wrapped, "holed": rounded.wrapped, "two_bodies": two.wrapped}


def candidates(topology: Topology) -> list[tuple[str, Selection]]:
    picks: list[tuple[str, Selection]] = [("none", Selection()), ("body", Selection(bodies=[b.id for b in topology.bodies.bodies[:1]]))]
    picks += [(f"face{i}", Selection(faces=[i])) for i, _ in topology.faces()]
    picks += [(f"edge{i}", Selection(edges=[i])) for i, _ in topology.edges()]
    if topology.face_count > 1:
        picks.append(("face0+1", Selection(faces=[0, 1])))
    if len(topology.bodies.bodies) > 1:
        picks.append(("bodies", Selection(bodies=[b.id for b in topology.bodies.bodies])))
    return picks


def param_sets(tool: Any) -> list[dict]:
    """The tool's defaults, then its drag length (or a zero-default length) set to 2, for tools whose default changes nothing."""
    drag = next((p for p in tool.params if p.drag), None) or next((p for p in tool.params if p.kind == "length" and p.default == 0), None)
    return [{}] if drag is None else [{}, {drag.name: 2.0}]


def unchanged(before: TopoDS_Shape, after: TopoDS_Shape) -> bool:
    a, b = sub_shapes(before, TopAbs_FACE), sub_shapes(after, TopAbs_FACE)
    return len(a) == len(b) and all(any(f.IsSame(g) for g in a) for f in b)


def run_tool(tool: Any, shape: TopoDS_Shape, max_tries: int = 40) -> tuple[str, Trace | str]:
    name, outcome = "-", "no parameters tried"
    for params in param_sets(tool):
        name, outcome = _run_with(tool, shape, params, max_tries)
        if isinstance(outcome, Trace):
            outcome.params = params
            return name, outcome
    return name, outcome


def _run_with(tool: Any, shape: TopoDS_Shape, params: dict, max_tries: int) -> tuple[str, Trace | str]:
    """Run the tool with the first selection it accepts that changes the model, and trace the result."""
    topology = Document(shape).current
    error = "no selection fits"
    tried = 0
    for name, selection in candidates(topology):
        try:
            if not tool.available(topology, selection):
                continue
        except Exception:
            continue
        tried += 1
        if tried > max_tries:
            break
        RECORDED.clear()
        try:
            result = tool.execute(topology, selection, params, preview=False)
        except Exception as e:
            error = str(e)[:90]
            continue
        if result.shape is None or unchanged(topology.shape, result.shape):
            error = "no change"
            continue
        return name, trace(topology.shape, result.shape, list(RECORDED))
    return "-", error


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tools", nargs="*", help="tool ids to measure (default: all)")
    parser.add_argument("--fixture", action="append", help="fixture to use: box, holed, two_bodies (default: all)")
    parser.add_argument("--json", help="also write every row and the patched class names to this file")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    shapes = {k: v for k, v in fixtures().items() if not args.fixture or k in args.fixture}
    rows = []
    for tool_id, tool in TOOLS.items():
        if args.tools and tool_id not in args.tools:
            continue
        for fixture_name, shape in shapes.items():
            start = time.time()
            selection, outcome = run_tool(tool, shape)
            row = {"tool": tool_id, "fixture": fixture_name, "selection": selection, "seconds": round(time.time() - start, 2)}
            row.update(outcome.__dict__ if isinstance(outcome, Trace) else {"error": outcome})
            rows.append(row)
            print(json.dumps(row), flush=True)
    if args.json:
        with open(args.json, "w") as out:
            json.dump({"patched": PATCHED, "rows": rows}, out, indent=1)


if __name__ == "__main__":
    main()
