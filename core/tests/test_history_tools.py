"""The tools that build their result themselves (not through the shared helpers) hand over where each face went: every old
face leads to the face the user would call the same one, and a copy's faces are new faces made from the original's."""

import pytest
from build123d import Axis, Box, Cylinder, Pos, fillet
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopoDS import TopoDS_Shape

from pliable import pinneddims, pinrefs
from pliable.document import Document
from pliable.facehistory import shapes_of, successors
from pliable.ops import planar_normal
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology

from test_facehistory import box, holed, two_bodies


def middle(face) -> tuple[float, float, float]:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    p = props.CentreOfMass()
    return p.X(), p.Y(), p.Z()


def facing(topology: Topology, *normal: int) -> int:
    return next(i for i, f in topology.faces() if (n := planar_normal(f)) is not None and (round(n.X()), round(n.Y()), round(n.Z())) == normal)


def edited(shape: TopoDS_Shape, tool: str, params: dict, pick=None):
    before = Document(shape).current
    selection = pick(before) if pick else Selection()
    result = TOOLS[tool].execute(before, selection, params, preview=False)
    return before, Topology(result.shape, bodies=()), result


def one_to_one(before: Topology, after: Topology, result) -> dict[int, int]:
    """Where each old face went, checking that each went to one face and no two to the same."""
    went = {i: successors(face, after, result.history) for i, face in before.faces()}
    assert all(len(ids) == 1 for ids in went.values()), went
    assert len({ids[0] for ids in went.values()}) == before.face_count
    return {i: ids[0] for i, ids in went.items()}


def end(before: Topology) -> Selection:
    return Selection(faces=[facing(before, 1, 0, 0)])


def first_body(before: Topology) -> Selection:
    return Selection(bodies=[before.bodies.bodies[0].id])


@pytest.mark.parametrize("tool, params, place", [
    ("move_body", {"dx": 5.0, "dz": -2.0}, lambda p: (p[0] + 5, p[1], p[2] - 2)),
    ("move_body", {"su": 2.0, "pivot": 1.0}, lambda p: (2 * p[0], 2 * p[1], 2 * p[2])),
    ("move_body", {"sx": 2.0, "dz": 3.0, "pivot": 1.0}, lambda p: (2 * p[0], p[1], p[2] + 3)),
    ("scale_body", {"factor": 2.0}, lambda p: (2 * p[0], 2 * p[1], 2 * p[2])),
    ("scale_body", {"factor": 2.0, "scaling": 1.0}, lambda p: (2 * p[0], p[1], p[2])),
])
def test_a_moved_or_scaled_body_keeps_each_face_where_the_change_puts_it(tool, params, place):
    shape = Pos(3, 0, 0) * Box(40, 30, 20)
    before, after, result = edited(shape.wrapped, tool, params)
    for old, new in one_to_one(before, after, result).items():
        assert middle(after.face(new)) == pytest.approx(place(middle(before.face(old))), abs=1e-4)


def test_moving_one_body_keeps_the_faces_of_both():
    before, after, result = edited(two_bodies(), "move_body", {"dz": 5.0}, first_body)
    one_to_one(before, after, result)


def test_a_drag_and_its_commit_give_the_same_history():
    """The commit takes the other bodies' merge from the drag's memory (mergememo.py)."""
    before = Document(two_bodies()).current
    TOOLS["move_body"].execute(before, first_body(before), {"dz": 4.0}, preview=True)
    result = TOOLS["move_body"].execute(before, first_body(before), {"dz": 5.0}, preview=False)
    one_to_one(before, Topology(result.shape, bodies=()), result)


def test_moving_an_edge_keeps_every_face_also_when_the_move_was_worked_out_before():
    before = Document(box()).current
    params = {"dx": -2.0, "dz": 3.0}
    tool, pick = TOOLS["move_body"], Selection(edges=[0])
    tool.handle_list(before, pick, params)  # works the move out for the gizmo, outside a run
    result = tool.execute(before, pick, params, preview=False)
    after = Topology(result.shape, bodies=())
    for old, new in one_to_one(before, after, result).items():
        assert planar_normal(after.face(new)).Dot(planar_normal(before.face(old))) > 0.8


@pytest.mark.parametrize("distance", [1.0, -1.0])
def test_an_offset_body_keeps_its_faces_and_only_its_rounds_are_new(distance):
    before, after, result = edited(box(), "offset_body", {"distance": distance})
    went = one_to_one(before, after, result)
    for old, new in went.items():
        n, a, b = planar_normal(before.face(old)), middle(before.face(old)), middle(after.face(new))
        assert b == pytest.approx((a[0] + distance * n.X(), a[1] + distance * n.Y(), a[2] + distance * n.Z()), abs=1e-6)
    assert all(planar_normal(f) is None for i, f in after.faces() if i not in went.values())


def test_a_drafted_wall_is_still_that_wall():
    before, after, result = edited(holed(), "draft", {"angle": 3.0}, end)
    wall = one_to_one(before, after, result)[facing(before, 1, 0, 0)]
    assert 0.99 < planar_normal(after.face(wall)).X() < 0.9999


def test_a_shell_keeps_the_outside_and_makes_the_inside_from_it():
    before, after, result = edited(box(), "shell", {"thickness": 2.0}, lambda t: Selection(faces=[facing(t, 0, 0, 1)]))
    went = one_to_one(before, after, result)  # the opened face became the rim
    for old, new in went.items():
        inner = [after.face_id(f) for f in shapes_of(result.history.Generated(before.face(old)))]
        assert len(inner) == (0 if old == facing(before, 0, 0, 1) else 1)
        assert middle(after.face(new)) == pytest.approx(middle(before.face(old)), abs=1.5)
        for i in inner:
            assert planar_normal(after.face(i)).Dot(planar_normal(before.face(old))) == pytest.approx(-1)


@pytest.mark.parametrize("tool, params", [("divide_face", {}), ("inset_face", {"distance": 2.0})])
def test_only_the_divided_face_is_split(tool, params):
    before, after, result = edited(box(), tool, params, lambda t: Selection(faces=[facing(t, 0, 0, 1)]))
    for i, face in before.faces():
        assert len(successors(face, after, result.history)) == (2 if i == facing(before, 0, 0, 1) else 1)


@pytest.mark.parametrize("tool, params", [("fillet_per_edge", {}), ("variable_fillet", {})])
def test_a_rounded_edge_adds_one_face_and_keeps_the_others(tool, params):
    before, after, result = edited(box(), tool, params, lambda t: Selection(edges=[0]))
    one_to_one(before, after, result)
    assert after.face_count == before.face_count + 1


@pytest.mark.parametrize("tool, params", [
    ("linear_array", {"count": 2, "rows": 1, "dx": 60.0}),
    ("concentric_array", {"count": 1, "rings": 2, "spacing": 60.0}),
    ("circular_array", {"count": 2}),
    ("mirror", {"plane": 3}),
    ("move_body", {"dx": 60.0, "copy": 1.0}),
])
def test_a_copy_is_new_and_knows_its_original(tool, params):
    shape = (Pos(30, 0, 0) * Box(40, 30, 20)).wrapped
    before, after, result = edited(shape, tool, params)
    went = one_to_one(before, after, result)
    assert after.face_count == 2 * before.face_count
    for old, new in went.items():
        assert middle(after.face(new)) == pytest.approx(middle(before.face(old)), abs=1e-6)  # the name stays with the original
    parents = {after.face_id(f): i for i, face in before.faces() for f in shapes_of(result.history.Generated(face))}
    assert sorted(parents) == sorted(set(range(after.face_count)) - set(went.values()))


def test_copied_holes_leave_the_names_of_the_original_alone():
    shape = (Box(60, 30, 20) - Pos(-20, 0, 0) * Cylinder(4, 20)).wrapped
    before, after, result = edited(shape, "linear_array", {"count": 3, "rows": 1, "dx": 15.0}, lambda t: Selection(faces=[i for i, f in t.faces() if planar_normal(f) is None]))
    went = one_to_one(before, after, result)
    wall = next(i for i, f in before.faces() if planar_normal(f) is None)
    assert middle(after.face(went[wall]))[0] == pytest.approx(-20)
    assert len(shapes_of(result.history.Generated(before.face(wall)))) == 2


@pytest.mark.parametrize("params", [{"distance": 5.0}, {"distance": -5.0}, {"distance": 5.0, "symmetric": 1.0}])
def test_a_pad_kept_as_a_new_body_leaves_the_pulled_face_its_name(params):
    """The body and the pad share the pulled face: one face of the result, not two parts of a split one."""
    before, after, result = edited(box(), "push_pull", {**params, "mode": "new"}, end)
    went = one_to_one(before, after, result)
    for old, new in went.items():
        assert middle(after.face(new)) == pytest.approx(middle(before.face(old)), abs=1e-6)


def test_a_pad_pulled_up_to_a_face_as_a_new_body_leaves_the_pulled_face_its_name():
    before = Document(two_bodies()).current
    pulled, target = min(((i, j) for i, f in before.faces() for j, g in before.faces() if (n := planar_normal(f)) is not None and (m := planar_normal(g)) is not None
        and n.X() > 0.9 and m.X() < -0.9 and middle(g)[0] > middle(f)[0] + 1), key=lambda pair: middle(before.face(pair[1]))[0])
    result = TOOLS["push_pull"].execute(before, Selection(faces=[pulled]), {"distance": 1.0, "mode": "new", "extent": "face", "target": target}, preview=False)
    one_to_one(before, Topology(result.shape, bodies=()), result)


def test_an_extruded_edge_leaves_the_body_alone():
    before, after, result = edited(box(), "extrude_edge", {"dx": 1.0, "dy": 1.0, "dz": 1.0}, lambda t: Selection(edges=[0]))
    one_to_one(before, after, result)
    assert after.face_count == before.face_count + 1


def bar() -> TopoDS_Shape:
    return (Box(60, 20, 10) - Pos(-5, 0, 0) * Cylinder(3, 10)).wrapped


@pytest.mark.parametrize("params", [{"dx": 8.0}, {"dz": 4.0}, {"dx": 5.0, "mode": 1.0}, {"dx": -5.0, "mode": 1.0}])
def test_a_stretched_bar_keeps_its_faces(params):
    before, after, result = edited(bar(), "stretch", params, end)
    went = one_to_one(before, after, result)
    moved = middle(after.face(went[facing(before, 1, 0, 0)]))
    assert moved == pytest.approx((30 + params.get("dx", 0.0), 0, params.get("dz", 0.0)), abs=1e-6)


def test_fillets_made_again_by_a_stretch_keep_their_names():
    shape = fillet(Box(60, 20, 10).edges().filter_by(Axis.X), 2).wrapped
    before, after, result = edited(shape, "stretch", {"dy": 4.0, "dz": 4.0}, end)
    went = one_to_one(before, after, result)
    for old, new in went.items():
        assert (planar_normal(before.face(old)) is None) == (planar_normal(after.face(new)) is None)
        a, b = middle(before.face(old)), middle(after.face(new))
        if planar_normal(before.face(old)) is None:  # each round stays in its own corner
            assert (a[1] > 0) == (b[1] > 2) and (a[2] > 0) == (b[2] > 2)


def test_a_shortening_that_removes_a_hole_keeps_the_other_faces():
    before, after, result = edited(bar(), "stretch", {"dx": -34.0}, end)
    gone = [i for i, f in before.faces() if not successors(f, after, result.history)]
    assert gone == [i for i, f in before.faces() if planar_normal(f) is None]
    assert after.face_count == before.face_count - 1


def test_a_carried_dimension_is_not_traced_again():
    """A step of 10 moved up by 10: the low top lands on the plane the high top had."""
    before = Document((Box(40, 30, 20) + Pos(10, 0, 15) * Box(20, 30, 10)).wrapped).current
    tops = sorted((pinrefs.plane_of(f)["origin"][2], i) for i, f in before.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.9)
    ends = [pinrefs.plane_of(before.face(i)) for _, i in tops]
    entry = {"kind": "distance", "anchor": [0.0, 0.0, 0.0], "ends": ends}
    result = TOOLS["move_body"].execute(before, Selection(), {"dz": 10.0}, preview=False)
    [held] = pinneddims.follow(before, Topology(result.shape, bodies=()), result, [entry])
    assert [e["origin"][2] for e in held["ends"]] == pytest.approx([20, 30])
