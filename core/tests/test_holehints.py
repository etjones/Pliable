"""Replacement hints: the face an edit makes in place of an old one keeps the old one's name (push/pull and the hole and
boss edits), and a face the user would not call the old one gets a new name."""

import pytest
from build123d import Box, Cylinder, Pos
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder

from pliable import pinrefs
from pliable.document import Document
from pliable.facehistory import recording, successors, traced
from pliable.ops import planar_normal
from pliable.pushpull_upto import pull_up_to_face
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology

from test_facehistory import box
from test_split_holes import split_hole_block


def block(*cuts):
    shape = Box(40, 30, 20)
    for cut in cuts:
        shape = shape - cut
    return shape.wrapped


THROUGH = Cylinder(4, 20)
BLIND = Pos(0, 0, 5) * Cylinder(4, 10)
STEP = Pos(0, 0, 7) * Cylinder(6, 6)
BOSS = (Box(40, 30, 20) + Pos(0, 0, 12.5) * Cylinder(5, 5)).wrapped


def part(face) -> tuple:
    """What a face is, without its size: a flat face's normal, or the kind of a round one."""
    normal = planar_normal(face)
    if normal is not None:
        return ("plane", round(normal.X()), round(normal.Y()), round(normal.Z()))
    kind = BRepAdaptor_Surface(face).GetType()
    return ("cone",) if kind == GeomAbs_Cone else ("round",)


def round_face(topology, radius: float) -> int:
    for i, face in topology.faces():
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() == GeomAbs_Cylinder and abs(surface.Cylinder().Radius() - radius) < 1e-6:
            return i
    raise AssertionError(f"no round face of radius {radius}")


def top_of(topology) -> int:
    """The flat face facing up that lies highest."""
    ups = [(pinrefs.plane_of(f)["origin"][2], i) for i, f in topology.faces() if part(f) == ("plane", 0, 0, 1)]
    return max(ups)[1]


def edited(shape, tool: str, pick, params: dict):
    document = Document(shape)
    before = document.current
    face = top_of(before) if pick == "top" else round_face(before, pick)
    result = TOOLS[tool].execute(before, Selection(faces=[face]), params, preview=False)
    return before, document.commit(result.shape, history=result.history)


def named(topology) -> dict[int, object]:
    return {name: topology.face(i) for i, name in enumerate(topology.face_names.names)}


SAME_FACES = {
    "pull": (box(), "push_pull", "top", {"distance": 5.0}),
    "push": (box(), "push_pull", "top", {"distance": -5.0}),
    "push past a hole's floor": (block(BLIND), "push_pull", "top", {"distance": -3.0}),
    "pull a boss's top": (BOSS, "push_pull", "top", {"distance": 3.0}),
    "push a hole's wall": (block(THROUGH), "push_pull", 4, {"distance": 1.0}),
    "resize a through hole": (block(THROUGH), "resize_hole", 4, {"diameter": 10.0}),
    "resize a blind hole": (block(BLIND), "resize_hole", 4, {"diameter": 10.0}),
    "resize a counterbore": (block(THROUGH, STEP), "resize_hole", 6, {"diameter": 14.0}),
    "resize a boss": (BOSS, "resize_hole", 5, {"diameter": 12.0}),
    "move a blind hole": (block(BLIND), "move_hole", 4, {"dx": 3.0}),
    "move a boss": (BOSS, "edit_boss", 5, {"dx": 3.0}),
    "edit a blind hole": (block(BLIND), "edit_hole", 4, {"diameter": 10.0, "depth": 5.0, "dx": 3.0}),
    "edit a counterbored hole": (block(THROUGH, STEP), "edit_hole", 4, {"diameter": 6.0, "step_depth": 3.0, "dx": 3.0}),
    "resize an existing counterbore": (block(THROUGH, STEP), "convert_to_counterbore", 4, {"bore_diameter": 16.0}),
}


@pytest.mark.parametrize("case", SAME_FACES)
def test_every_face_keeps_its_name(case):
    before, after = edited(*SAME_FACES[case])
    old, new = named(before), named(after)
    assert set(new) == set(old)
    assert {name: part(face) for name, face in new.items()} == {name: part(face) for name, face in old.items()}


def test_the_bore_and_the_step_keep_their_own_names():
    before, after = edited(block(THROUGH, STEP), "edit_hole", 4, {"diameter": 6.0, "dx": 3.0})
    assert after.face_names.names[round_face(after, 3)] == before.face_names.names[round_face(before, 4)]
    assert after.face_names.names[round_face(after, 6)] == before.face_names.names[round_face(before, 6)]


@pytest.mark.parametrize("tool, params, added", [
    ("convert_to_counterbore", {}, [("plane", 0, 0, 1), ("round",)]),
    ("convert_to_counterbore", {"end": 1}, [("plane", 0, 0, -1), ("round",)]),
    ("convert_to_countersink", {}, [("cone",)]),
])
def test_a_step_added_to_a_hole_is_named_anew_and_the_bore_keeps_its_name(tool, params, added):
    before, after = edited(block(THROUGH), tool, 4, params)
    old, new = named(before), named(after)
    assert set(old) <= set(new)
    # The opening of a plain through hole can be read at either end, so only the kind of the added flat face is fixed.
    kinds = sorted(part(face)[0] for name, face in new.items() if name not in old)
    assert kinds == sorted(p[0] for p in added)
    assert after.face_names.names[round_face(after, 4)] == before.face_names.names[round_face(before, 4)]


def test_a_floor_that_is_cut_through_loses_its_name():
    before, after = edited(block(BLIND), "edit_hole", 4, {"depth": 20.0})
    assert len(set(named(before)) - set(named(after))) == 1
    assert set(named(after)) < set(named(before))


def test_a_bore_that_starts_under_a_skin_does_not_take_the_step_over():
    before, after = edited(block(THROUGH, STEP), "edit_hole", 4, {"start": 3.0})
    names = before.face_names.names
    step = {names[round_face(before, 6)]}
    assert not step & set(named(after))
    assert names[round_face(before, 4)] in named(after)
    assert max(named(after)) == before.face_names.next  # the bore's new end


def test_a_copied_hole_does_not_take_the_name_of_the_original():
    before, after = edited(block(THROUGH), "move_hole", 4, {"dx": 12.0, "copy": 1.0})
    assert set(named(before)) <= set(named(after))
    assert after.face_count == before.face_count + 1


def test_up_to_a_face_keeps_the_name_of_the_pulled_face():
    # A step: the low top (z = 10) is pulled up to the plane of the high one (z = 20), with a separate target.
    before = Topology((Box(40, 30, 20) + Pos(-10, 0, 15) * Box(20, 30, 10)).wrapped, bodies=())
    faces = [(pinrefs.plane_of(f)["origin"][2], f) for _, f in before.faces() if part(f) == ("plane", 0, 0, 1)]
    low, high = min(faces, key=lambda p: p[0])[1], max(faces, key=lambda p: p[0])[1]
    with recording() as made:
        result = pull_up_to_face(before.shape, [low], high, None, "auto", False)
    after = Topology(result.shape, bodies=())
    history = traced(before.shape, after.shape, made)
    # Both tops end in the one flat face, which the history says of each.
    assert successors(low, after, history) == successors(high, after, history) != []


@pytest.mark.parametrize("pick", [0, 1])
def test_both_halves_of_a_split_wall_lead_to_the_resized_wall(pick):
    before = split_hole_block()
    halves = [i for i, f in before.faces() if part(f) == ("round",)]
    result = TOOLS["resize_hole"].execute(before, Selection(faces=[halves[pick]]), {"diameter": 12.0}, preview=False)
    after = Document(result.shape).current
    walls = {i for i, f in after.faces() if part(f) == ("round",)}
    for half in halves:
        found = successors(before.face(half), after, result.history)
        assert found and set(found) <= walls


def test_pushing_one_of_two_faces_on_one_plane_moves_only_that_one():
    before = Document(block(Pos(0, 0, 5) * Box(10, 30, 10))).current
    top = top_of(before)
    result = TOOLS["push_pull"].execute(before, Selection(faces=[top]), {"distance": 4.0}, preview=False)
    after = Document(result.shape).current
    [kept] = successors(before.face(top), after, result.history)
    assert pinrefs.plane_of(after.face(kept))["origin"][2] == pytest.approx(14)
