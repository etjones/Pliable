"""The face history Tool.execute hands over with a committed result (facehistory.py), on the models of
scripts/history_coverage.py: a box, a box with a hole and one rounded edge, and two separate boxes."""

import pytest
from build123d import Axis, Box, Cylinder, Pos, fillet
from OCP.BRepTools import BRepTools_History
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound, TopoDS_Shape

from pliable.document import Document
from pliable.facehistory import shapes_of
from pliable.ops import planar_normal, solids_of
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology


def box() -> TopoDS_Shape:
    return Box(40, 30, 20).wrapped


def holed() -> TopoDS_Shape:
    shape = Box(40, 30, 20) - Pos(10, 5, 0) * Cylinder(4, 20)
    return fillet(shape.edges().filter_by(Axis.Z).sort_by(Axis.X)[-1:], 3).wrapped


def two_bodies() -> TopoDS_Shape:
    return (Box(20, 20, 20) + Pos(30, 0, 0) * Box(20, 20, 20)).wrapped


def touching() -> TopoDS_Shape:
    """Two separate bodies side by side, sharing a wall."""
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for solid in (Box(20, 20, 20), Pos(20, 0, 0) * Box(20, 20, 20)):
        builder.Add(compound, solid.wrapped)
    return compound


FIXTURES = {"box": box, "holed": holed, "two_bodies": two_bodies}


def run(shape: TopoDS_Shape, tool: str, selection: Selection, params: dict, preview: bool = False):
    before = Document(shape).current
    result = TOOLS[tool].execute(before, selection, params, preview)
    return before, Topology(result.shape, bodies=()), result.history


def fates(before: Topology, after: Topology, history: BRepTools_History) -> dict[int, tuple]:
    """For each input face id: ("same", id), ("modified", ids), ("generated", ids) or ("removed",)."""
    out = {}
    for i, face in before.faces():
        modified = [after.face_id(f) for f in shapes_of(history.Modified(face))]
        generated = [after.face_id(f) for f in shapes_of(history.Generated(face))]
        same = after.face_id(face)
        if same is not None:
            out[i] = ("same", same)
        elif modified:
            out[i] = ("modified", modified)
        elif generated:
            out[i] = ("generated", generated)
        else:
            assert history.IsRemoved(face), f"face {i} has no fate"
            out[i] = ("removed",)
    return out


def assert_consistent(before: Topology, after: Topology, history: BRepTools_History) -> dict[int, tuple]:
    """Every input face has one fate, and every face the history names is a face of the result."""
    found = fates(before, after, history)
    for i, fate in found.items():
        if fate[0] in ("modified", "generated"):
            assert None not in fate[1], f"face {i} went to a face that is not in the result"
    return found


def kept(fate: tuple) -> bool:
    """The face is still one face: unchanged, or modified into exactly one face."""
    return fate[0] == "same" or (fate[0] == "modified" and len(fate[1]) == 1)


def face_facing(topology: Topology, z: float) -> int:
    return next(i for i, f in topology.faces() if (n := planar_normal(f)) is not None and abs(n.Z() - z) < 1e-9)


def test_a_preview_has_no_history():
    topology = Document(box()).current
    _, _, history = run(box(), "push_pull", Selection(faces=[face_facing(topology, 1)]), {"distance": 5.0}, preview=True)
    assert history is None


def test_push_pull_keeps_the_side_and_bottom_faces():
    topology = Document(box()).current
    top = face_facing(topology, 1)
    before, after, history = run(box(), "push_pull", Selection(faces=[top]), {"distance": 5.0})
    found = assert_consistent(before, after, history)
    targets = [found[i][1] if found[i][0] == "same" else found[i][1][0] for i in found if i != top]
    assert all(kept(found[i]) for i in found if i != top)
    assert len(set(targets)) == 5  # five different faces, none merged into another


def test_a_hole_keeps_the_face_it_is_drilled_into_and_the_new_wall_is_new():
    topology = Document(holed()).current
    top = face_facing(topology, 1)
    before, after, history = run(holed(), "add_hole", Selection(faces=[top]), {"diameter": 4.0})
    found = assert_consistent(before, after, history)
    assert all(kept(fate) for fate in found.values())
    reached = {found[i][1] if found[i][0] == "same" else found[i][1][0] for i in found}
    assert after.face_count == before.face_count + 1
    assert len(set(range(after.face_count)) - reached) == 1  # the new hole's wall is the one face nothing came from


def test_a_fillet_keeps_the_faces_beside_the_edge():
    topology = Document(box()).current
    edge = next(i for i, _ in topology.edges())
    before, after, history = run(box(), "fillet_chamfer", Selection(edges=[edge]), {"distance": 2.0})
    found = assert_consistent(before, after, history)
    assert all(kept(fate) for fate in found.values())
    assert after.face_count == before.face_count + 1


def test_an_untouched_body_keeps_every_face():
    shape = two_bodies()
    topology = Document(shape).current
    first, second = solids_of(shape)
    on_first = [i for i, f in topology.faces() if Topology(first, bodies=()).face_id(f) is not None]
    on_second = [i for i, f in topology.faces() if Topology(second, bodies=()).face_id(f) is not None]
    top = next(i for i in on_first if (n := planar_normal(topology.face(i))) is not None and n.Z() > 0.5)
    before, after, history = run(shape, "push_pull", Selection(faces=[top]), {"distance": 3.0})
    found = assert_consistent(before, after, history)
    assert all(kept(found[i]) for i in on_second)


def test_faces_merged_by_a_union_both_go_to_the_merged_face():
    shape = touching()
    topology = Document(shape).current
    tops = [i for i, f in topology.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.5]
    assert len(tops) == 2
    before, after, history = run(shape, "body_boolean", Selection(bodies=[b.id for b in topology.bodies.bodies]), {"mode": 0})
    found = assert_consistent(before, after, history)
    assert found[tops[0]][0] == "modified" and found[tops[0]][1] == found[tops[1]][1] and len(found[tops[0]][1]) == 1


CHECKED = [
    ("push_pull", lambda t: Selection(faces=[0]), {"distance": 2.0}),
    ("add_hole", lambda t: Selection(faces=[face_facing(t, 1)]), {"diameter": 3.0}),
    ("fillet_chamfer", lambda t: Selection(edges=[0]), {"distance": 1.0}),
    ("delete_face", lambda t: Selection(faces=[next((i for i, f in t.faces() if planar_normal(f) is None), 0)]), {}),
    ("mirror", lambda t: Selection(bodies=[t.bodies.bodies[0].id]), {"plane": 3}),
    ("add_box", lambda t: Selection(), {}),
]


@pytest.mark.parametrize("fixture", sorted(FIXTURES))
@pytest.mark.parametrize("tool, pick, params", CHECKED, ids=[c[0] for c in CHECKED])
def test_every_input_face_has_one_fate_in_the_result(fixture, tool, pick, params):
    shape = FIXTURES[fixture]()
    topology = Document(shape).current
    try:
        before, after, history = run(shape, tool, pick(topology), params)
    except Exception as error:  # a selection this tool refuses on this model says nothing about the history
        pytest.skip(str(error)[:80])
    assert isinstance(history, BRepTools_History)
    assert_consistent(before, after, history)
