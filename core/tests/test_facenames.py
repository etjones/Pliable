"""The face-id table (facenames.py): face names carried across edits by the face history, on the coverage script's models."""

from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from build123d import Box, Cylinder, Pos
import pytest

from pliable.document import Document
from pliable.facenames import Origin, _area
from pliable.ops import planar_normal, solids_of
from pliable.protocol import decode_binary
from pliable.server import Session
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology

from test_facehistory import box, face_facing, holed, two_bodies
from test_history_tools import facing, middle


def commit(document: Document, tool: str, selection: Selection, params: dict):
    result = TOOLS[tool].execute(document.current, selection, params, preview=False)
    return document.commit(result.shape, history=result.history)


def names(topology) -> list[int]:
    return list(topology.face_names.names)


def test_a_new_document_names_its_faces_in_order():
    document = Document(box())
    assert names(document.current) == [0, 1, 2, 3, 4, 5]
    assert document.current.face_names.next == 6


def test_push_pull_keeps_every_name_the_pushed_face_too():
    document = Document(box())
    before = document.current
    top = face_facing(before, 1)
    after = commit(document, "push_pull", Selection(faces=[top]), {"distance": 5.0})
    assert sorted(names(after)) == names(before)
    assert after.face_names.names[face_facing(after, 1)] == before.face_names.names[top]


def test_a_hole_keeps_every_existing_name_and_names_the_new_wall():
    document = Document(holed())
    before = document.current
    after = commit(document, "add_hole", Selection(faces=[face_facing(before, 1)]), {"diameter": 4.0})
    assert set(names(before)) <= set(names(after))
    assert [n for n in names(after) if n not in names(before)] == [before.face_names.next]


def test_names_follow_undo_and_redo():
    document = Document(box())
    first = names(document.current)
    commit(document, "push_pull", Selection(faces=[face_facing(document.current, 1)]), {"distance": 5.0})
    second = names(document.current)
    document.undo()
    assert names(document.current) == first
    document.redo()
    assert names(document.current) == second


def test_deleting_a_body_keeps_the_names_of_the_other():
    document = Document(two_bodies())
    before = document.current
    second = solids_of(before.shape)[1]
    kept = {before.face_names.names[before.face_id(f)] for f in _faces(second)}
    document.delete_body(before.bodies.bodies[0].id)
    assert set(names(document.current)) == kept


def _faces(shape) -> list:
    return [f for _, f in Topology(shape, bodies=()).faces()]


def test_equal_faces_merged_into_one_keep_the_oldest_name():
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for solid in (Box(20, 20, 20), Pos(20, 0, 0) * Box(20, 20, 20)):
        builder.Add(compound, solid.wrapped)
    document = Document(compound)
    before = document.current
    after = commit(document, "body_boolean", Selection(bodies=[b.id for b in before.bodies.bodies]), {"mode": 0})
    tops = [before.face_names.names[i] for i, f in before.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.9]
    assert after.face_names.names[face_facing(after, 1)] == min(tops)
    assert after.face_names.merged[max(tops)] == min(tops)


def test_a_committed_tool_run_carries_the_names_through_the_server():
    session = Session()
    session.document = Document(box())
    before = session.document.current
    top = face_facing(before, 1)
    selection = {"faces": [top], "edges": [], "vertices": [], "bodies": [], "axes": []}
    header = decode_binary(session.handle({"type": "tool_commit", "tool": "push_pull", "selection": selection, "params": {"distance": 4}}))[0]
    assert not header.get("error"), header.get("error")
    after = session.document.current
    assert set(names(before)) == set(names(after))


def test_mirror_mode_keeps_the_names_through_the_repeated_change():
    session = Session()
    session.document = Document(box())
    session.document.set_mirror({"name": "YZ", "plane": {"origin": [0, 0, 0], "normal": [1, 0, 0]}})
    before = session.document.current
    top = face_facing(before, 1)
    selection = {"faces": [top], "edges": [], "vertices": [], "bodies": [], "axes": []}
    reply = session.handle({"type": "tool_commit", "tool": "add_hole", "selection": selection, "params": {"diameter": 4, "offset_u": 10}})
    header = decode_binary(reply)[0]
    assert not header.get("error"), header.get("error")
    after = session.document.current
    assert after.face_count == before.face_count + 2  # the hole and its mirror image
    assert set(names(before)) <= set(names(after))
    assert sorted(set(names(after)) - set(names(before))) == [before.face_names.next, before.face_names.next + 1]


def sized(shape) -> Document:
    return Document(shape.wrapped)


def area_of(topology, name: int) -> float:
    return _area(topology.face(topology.face_names.names.index(name)))


def new_names(before, after) -> list[int]:
    return sorted(set(names(after)) - set(names(before)))


def test_the_largest_piece_of_a_split_face_keeps_the_name_and_the_other_knows_it():
    document = sized(Box(40, 30, 20))
    before = document.current
    top = before.face_names.names[face_facing(before, 1)]
    after = commit(document, "inset_face", Selection(faces=[face_facing(before, 1)]), {"distance": 2.0})
    [piece] = new_names(before, after)
    assert after.face_names.origins[piece] == Origin((top,), True)
    assert area_of(after, top) == pytest.approx(36 * 26)
    assert area_of(after, piece) == pytest.approx(40 * 30 - 36 * 26)


def test_the_first_of_two_equal_pieces_keeps_the_name():
    document = sized(Box(40, 30, 20))
    before = document.current
    top_id = face_facing(before, 1)
    top = before.face_names.names[top_id]
    after = commit(document, "divide_face", Selection(faces=[top_id]), {})
    halves = [i for i, n in enumerate(names(after)) if n == top or after.face_names.origins.get(n) == Origin((top,), True)]
    assert len(halves) == 2
    assert area_of(after, names(after)[halves[0]]) == pytest.approx(area_of(after, names(after)[halves[1]]))
    assert names(after)[halves[0]] == top


def test_a_sliver_does_not_take_over_the_face_it_is_merged_into():
    """The sliver is the older face; the large one's name stays."""
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for solid in (Pos(-10.05, 0, 0) * Box(0.1, 20, 20), Box(20, 20, 20)):
        builder.Add(compound, solid.wrapped)
    document = Document(compound)
    before = document.current
    tops = sorted((before.face_names.names[i], middle(f)[0]) for i, f in before.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.9)
    assert tops[0][1] < -10  # the sliver's top has the older name
    after = commit(document, "body_boolean", Selection(bodies=[b.id for b in before.bodies.bodies]), {"mode": 0})
    assert after.face_names.names[face_facing(after, 1)] == tops[1][0]
    assert after.face_names.merged[tops[0][0]] == tops[1][0]


def test_a_name_is_not_used_again_after_undo():
    document = sized(Box(40, 30, 20))
    first = document.current
    undone = new_names(first, commit(document, "add_hole", Selection(faces=[face_facing(first, 1)]), {"diameter": 4.0}))
    document.undo()
    again = new_names(first, commit(document, "add_hole", Selection(faces=[face_facing(first, 1)]), {"diameter": 6.0}))
    assert undone and again and not set(undone) & set(again)


def test_origins_and_merges_follow_undo():
    document = sized(Box(40, 30, 20))
    commit(document, "inset_face", Selection(faces=[face_facing(document.current, 1)]), {"distance": 2.0})
    assert document.current.face_names.origins
    document.undo()
    assert not document.current.face_names.origins


def test_a_duplicated_body_is_new_and_knows_its_original():
    document = sized(Box(40, 30, 20))
    before = document.current
    document.duplicate_body(before.bodies.bodies[0].id)
    after = document.current
    assert set(names(before)) < set(names(after))
    copies = new_names(before, after)
    assert sorted(after.face_names.origins[n].parents[0] for n in copies) == sorted(names(before))
    assert not any(after.face_names.origins[n].piece for n in copies)


def test_the_inner_walls_of_a_shell_know_the_outer_ones():
    document = Document(box())
    before = document.current
    opened = face_facing(before, 1)
    after = commit(document, "shell", Selection(faces=[opened]), {"thickness": 2.0})
    assert set(names(before)) <= set(names(after))
    parents = {after.face_names.origins[n] for n in new_names(before, after)}
    assert parents == {Origin((n,), False) for i, n in enumerate(names(before)) if i != opened}


def wall(topology) -> int:
    return next(i for i, f in topology.faces() if planar_normal(f) is None)


@pytest.mark.parametrize("tool, params", [("move_hole", {"dx": 15.0, "copy": 1.0}), ("edit_hole", {"dx": 15.0, "copy": 1.0}), ("edit_hole", {"dx": 15.0, "copy": 1.0, "diameter": 6.0}), ("linear_array", {"count": 2, "rows": 1, "dx": 15.0})])
def test_a_copied_hole_knows_its_original(tool, params):
    document = sized(Box(60, 30, 20) - Pos(-10, 0, 0) * Cylinder(4, 20))
    before = document.current
    bore = before.face_names.names[wall(before)]
    after = commit(document, tool, Selection(faces=[wall(before)]), params)
    [copy] = new_names(before, after)
    assert after.face_names.origins[copy] == Origin((bore,), False)
    assert middle(after.face(names(after).index(bore)))[0] == pytest.approx(-10)
    assert middle(after.face(names(after).index(copy)))[0] == pytest.approx(5)


@pytest.mark.parametrize("tool, params", [("edit_boss", {"dx": 15.0, "copy": 1.0}), ("linear_array", {"count": 2, "rows": 1, "dx": 15.0})])
def test_a_copied_boss_knows_its_original(tool, params):
    document = sized(Box(60, 30, 20) + Pos(-10, 0, 15) * Cylinder(4, 10))
    before = document.current
    post = before.face_names.names[wall(before)]
    after = commit(document, tool, Selection(faces=[wall(before)]), params)
    walls = [n for n in new_names(before, after) if planar_normal(after.face(names(after).index(n))) is None]
    assert [after.face_names.origins[n] for n in walls] == [Origin((post,), False)]


def test_a_pushed_copy_of_a_body_knows_its_original():
    document = Document(box())
    before = document.current
    after = commit(document, "push_pull", Selection(faces=[face_facing(before, 1)]), {"distance": 5.0, "copy": 1.0})
    assert set(names(before)) < set(names(after))
    assert sorted(after.face_names.origins[n].parents[0] for n in new_names(before, after)) == sorted(names(before))


def mirrored_edit(shape, tool: str, pick, params: dict):
    session = Session()
    session.document = Document(shape)
    session.document.set_mirror({"name": "YZ", "plane": {"origin": [0, 0, 0], "normal": [1, 0, 0]}})
    before = session.document.current
    selection = {"faces": [pick(before)], "edges": [], "vertices": [], "bodies": [], "axes": []}
    header = decode_binary(session.handle({"type": "tool_commit", "tool": tool, "selection": selection, "params": params}))[0]
    assert not header.get("error"), header.get("error")
    return before, session.document.current


def test_the_mirror_image_of_a_new_hole_knows_that_hole():
    """Both are made by the same edit."""
    before, after = mirrored_edit(box(), "add_hole", lambda t: face_facing(t, 1), {"diameter": 4, "offset_u": 10})
    at = {n: middle(after.face(names(after).index(n)))[0] for n in new_names(before, after)}
    assert len(at) == 2
    [copy] = [n for n in at if n in after.face_names.origins]
    assert after.face_names.origins[copy] == Origin((next(n for n in at if n != copy),), False)


def name_at(topology, i: int) -> int:
    return topology.face_names.names[i]


@pytest.mark.parametrize("distance", [4, -4])
def test_mirror_mode_push_pull_keeps_the_face_on_both_sides(distance):
    before, after = mirrored_edit(box(), "push_pull", lambda t: facing(t, 1, 0, 0), {"distance": distance})
    assert sorted(names(after)) == names(before)
    for side in (1, -1):
        assert name_at(after, facing(after, side, 0, 0)) == name_at(before, facing(before, side, 0, 0))


def test_mirror_mode_does_not_pair_faces_of_a_model_that_is_not_symmetric():
    before, after = mirrored_edit((Pos(3, 0, 0) * Box(40, 30, 20)).wrapped, "push_pull", lambda t: facing(t, 1, 0, 0), {"distance": 4})
    assert name_at(after, facing(after, 1, 0, 0)) == name_at(before, facing(before, 1, 0, 0))
    assert len(set(names(after))) == after.face_count


@pytest.mark.parametrize("diameter", [6, 10])
def test_mirror_mode_resizes_both_holes_and_keeps_their_names(diameter):
    shape = (Box(60, 30, 20) - Pos(-15, 0, 0) * Cylinder(4, 20) - Pos(15, 0, 0) * Cylinder(4, 20)).wrapped
    before, after = mirrored_edit(shape, "resize_hole", lambda t: next(i for i, f in t.faces() if planar_normal(f) is None and middle(f)[0] > 0), {"diameter": diameter})

    def bores(topology) -> dict[int, float]:
        return {name_at(topology, i): round(middle(f)[0], 3) for i, f in topology.faces() if planar_normal(f) is None}

    assert bores(after) == bores(before)


@pytest.mark.parametrize("offset", [0.0, 5.0, -5.0])
def test_a_body_cut_in_two_and_joined_again_has_its_old_names(offset):
    document = sized(Box(40, 30, 20))
    before = document.current
    commit(document, "cut_plane", Selection(), {"nx": 1.0, "ny": 0.0, "nz": 0.0, "position": offset})
    assert len(document.current.bodies.bodies) == 2
    after = commit(document, "body_boolean", Selection(bodies=[b.id for b in document.current.bodies.bodies]), {"mode": 0})
    assert after.face_count == 6
    assert sorted(names(after)) == names(before)
