"""Apply to: Copy on the hole and boss move tools: the original stays and a moved copy is cut or fused beside it."""

import math

import pytest
from OCP.BRepAdaptor import BRepAdaptor_Surface

import hole_scenes as scenes
from pliable.ops import OperationError
from pliable.tools import Selection, get_tool
from pliable.topology import Topology
from test_array_hole_features import KINDS, a_wall, holes_of, one_hole, same_hole
from test_features import faces_where, run, volume
from test_holes import top_face

BOSS_VOLUME = math.pi * 25 * 10


def boss_block() -> Topology:
    block = scenes.block()  # 40 x 30 x 20, top at z = 10
    return Topology(run("add_boss", block, faces=[top_face(block)], diameter=10, height=10).shape)  # one body with the block


def boss_face(topology: Topology) -> int:
    (face,) = faces_where(topology, "Cylinder", Radius=5)
    return face


def preview(tool: str, topology: Topology, face: int, **params):
    return get_tool(tool).execute(topology, Selection(faces=[face]), params, preview=True)


@pytest.mark.parametrize("tool", ["hole_features", "edit_hole", "move_hole", "edit_boss"])
def test_the_move_tools_of_holes_and_bosses_take_copy(tool):
    assert get_tool(tool).params[-1].name == "copy"
    assert get_tool(tool).params[-1].default == 0


@pytest.mark.parametrize("kind", KINDS)
def test_copy_of_one_hole_keeps_the_original_and_adds_the_same_hole(kind):
    block, holed = one_hole(**KINDS[kind])
    single = volume(block.shape) - volume(holed.shape)
    result = run("hole_features", holed, faces=[a_wall(holed)], dx=12, copy=1)
    after = Topology(result.shape)
    assert volume(block.shape) - volume(after.shape) == pytest.approx(2 * single, rel=1e-6)
    holes = holes_of(after)
    assert sorted(holes) == [(0.0, 0.0), (12.0, 0.0)]
    same_hole(holes[0.0, 0.0], holes[12.0, 0.0])


def test_the_copy_is_selected_afterwards():
    _, holed = one_hole()
    result = run("hole_features", holed, faces=[a_wall(holed)], dx=12, copy=1)
    assert result.tracked_faces
    for face in result.tracked_faces:
        assert BRepAdaptor_Surface(face).Cylinder().Axis().Location().X() == pytest.approx(12)


def test_copy_with_a_new_diameter_changes_only_the_copy():
    _, holed = one_hole()
    result = run("hole_features", holed, faces=[a_wall(holed)], dx=12, diameter=8, copy=1)
    holes = holes_of(Topology(result.shape))
    assert holes[0.0, 0.0].diameter == pytest.approx(5)
    assert holes[12.0, 0.0].diameter == pytest.approx(8)


def test_several_holes_copy_by_the_same_move():
    _, holed = one_hole()
    two = Topology(run("move_hole", holed, faces=[a_wall(holed)], dx=10, copy=1).shape)
    walls = faces_where(two, "Cylinder", Radius=2.5)
    assert len(walls) == 2
    four = Topology(run("move_hole", two, faces=walls, dy=8, copy=1).shape)
    assert sorted(holes_of(four)) == [(0.0, 0.0), (0.0, 8.0), (10.0, 0.0), (10.0, 8.0)]


def test_copy_of_a_boss_keeps_the_original_and_adds_one():
    topology = boss_block()
    result = run("edit_boss", topology, faces=[boss_face(topology)], dx=12, copy=1)
    assert volume(result.shape) - volume(topology.shape) == pytest.approx(BOSS_VOLUME, rel=1e-4)
    assert len(faces_where(Topology(result.shape), "Cylinder", Radius=5)) == 2
    moved = run("move_hole", topology, faces=[boss_face(topology)], dx=12, copy=1)
    assert volume(moved.shape) - volume(topology.shape) == pytest.approx(BOSS_VOLUME, rel=1e-4)


def test_a_copy_that_overlaps_the_original_is_allowed():
    block, holed = one_hole()
    single = volume(block.shape) - volume(holed.shape)
    result = run("hole_features", holed, faces=[a_wall(holed)], dx=2, copy=1)
    removed = volume(block.shape) - volume(result.shape)
    assert single < removed < 2 * single


@pytest.mark.parametrize("tool", ["hole_features", "move_hole"])
def test_a_hole_copy_off_the_body_is_refused(tool):
    _, holed = one_hole()
    wall = a_wall(holed)
    with pytest.raises(OperationError, match="removes nothing"):
        run(tool, holed, faces=[wall], dx=100, copy=1)
    shown = preview(tool, holed, wall, dx=100, copy=1)
    assert volume(shown.shape) == pytest.approx(volume(holed.shape))
    assert "removes nothing" in shown.notice


def test_a_boss_copy_off_the_body_is_refused():
    topology = boss_block()
    with pytest.raises(OperationError, match="stand on the body"):
        run("edit_boss", topology, faces=[boss_face(topology)], dx=100, copy=1)
    shown = preview("edit_boss", topology, boss_face(topology), dx=100, copy=1)
    assert volume(shown.shape) == pytest.approx(volume(topology.shape))
    assert "stand on the body" in shown.notice


@pytest.mark.parametrize("tool", ["hole_features", "move_hole", "edit_boss"])
def test_copy_without_a_move_is_refused(tool):
    if tool == "edit_boss":
        topology = boss_block()
        face = boss_face(topology)
    else:
        _, topology = one_hole()
        face = a_wall(topology)
    with pytest.raises(OperationError, match="Move the copy"):
        run(tool, topology, faces=[face], copy=1)
    shown = preview(tool, topology, face, copy=1)
    assert volume(shown.shape) == pytest.approx(volume(topology.shape))
    assert "Move the copy" in shown.notice


def test_a_cylinder_body_standing_on_another_body_is_not_copied_as_a_boss():
    topology = scenes.boss()  # the post is its own body: its copy would float free of it
    with pytest.raises(OperationError, match="stand on the body"):
        run("edit_boss", topology, faces=[boss_face(topology)], dx=12, copy=1)


def test_without_copy_the_hole_still_moves():
    block, holed = one_hole()
    result = run("hole_features", holed, faces=[a_wall(holed)], dx=12)
    assert sorted(holes_of(Topology(result.shape))) == [(12.0, 0.0)]
    assert volume(result.shape) == pytest.approx(volume(holed.shape), rel=1e-6)
