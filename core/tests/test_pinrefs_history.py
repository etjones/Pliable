"""Pinned-dimension references follow the face history first (pinrefs.followed with a history), geometry only where the
history says nothing, and are lost, never moved, when the two disagree."""

from build123d import Box, Cylinder, Pos
from OCP.BRepTools import BRepTools_History

from pliable import pinrefs
from pliable.document import Document
from pliable.ops import planar_normal
from pliable.protocol import decode_binary
from pliable.server import Session
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology


def topology(shape) -> Topology:
    return Topology(shape.wrapped, bodies=())


def face_at(t: Topology, z: float, nz: float = 1.0):
    """The flat face whose normal is along Z (up for `nz` 1) and whose plane is at height `z`."""
    return next(f for _, f in t.faces() if (n := planar_normal(f)) is not None and abs(n.Z() - nz) < 1e-9 and abs(pinrefs.plane_of(f)["origin"][2] - z) < 1e-6)


def side(t: Topology):
    return next(f for _, f in t.faces() if (n := planar_normal(f)) is not None and abs(n.X() - 1) < 1e-9)


BEFORE = topology(Pos(0, 0, 10) * Box(40, 30, 20))  # top at z = 20
TOP = pinrefs.plane_of(face_at(BEFORE, 20))


def stepped() -> Topology:
    """The block made taller (top at 25) with a boss on it (top at 28): two new planes facing up, so geometry cannot tell
    which one the old top became."""
    return topology(Pos(0, 0, 12.5) * Box(40, 30, 25) + Pos(10, 0, 26.5) * Box(6, 6, 3))


def test_geometry_alone_cannot_tell_which_new_plane_the_top_became():
    assert pinrefs.followed(BEFORE, stepped(), [], TOP) is None


def test_the_history_says_which_new_plane_the_top_became():
    after = stepped()
    history = BRepTools_History()
    history.AddModified(face_at(BEFORE, 20), face_at(after, 25))
    followed = pinrefs.followed(BEFORE, after, [], TOP, history)
    assert followed is not None and pinrefs.same(followed, {"origin": [0, 0, 25], "normal": [0, 0, 1]})
    assert followed["origin"][:2] == TOP["origin"][:2]  # moved along its normal only


def test_a_history_that_disagrees_with_geometry_loses_the_reference():
    after = topology(Pos(0, 0, 12.5) * Box(40, 30, 25))  # geometry: the one new plane facing up, at 25
    assert pinrefs.same(pinrefs.followed(BEFORE, after, [], TOP), {"origin": [0, 0, 25], "normal": [0, 0, 1]})
    history = BRepTools_History()
    history.AddModified(face_at(BEFORE, 20), face_at(after, 0, -1.0))  # says the top became the bottom
    assert pinrefs.followed(BEFORE, after, [], TOP, history) is None


def test_a_face_the_history_turns_loses_the_reference():
    after = topology(Pos(0, 0, 12.5) * Box(40, 30, 25))
    history = BRepTools_History()
    history.AddModified(face_at(BEFORE, 20), side(after))
    assert pinrefs.followed(BEFORE, after, [], TOP, history) is None


def test_with_nothing_in_the_history_geometry_decides():
    after = topology(Pos(0, 0, 12.5) * Box(40, 30, 25))
    assert pinrefs.followed(BEFORE, after, [], TOP, BRepTools_History()) == pinrefs.followed(BEFORE, after, [], TOP)


def test_a_preview_is_traced_when_the_model_asks_for_it():
    document = Document(Box(40, 30, 20).wrapped)
    current = document.current
    top = next(i for i, f in current.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.5)
    assert TOOLS["push_pull"].execute(current, Selection(faces=[top]), {"distance": 2.0}, preview=True).history is None
    current.trace_faces = True
    assert TOOLS["push_pull"].execute(current, Selection(faces=[top]), {"distance": 2.0}, preview=True).history is not None


def test_the_server_traces_previews_only_while_a_dimension_is_pinned():
    session = Session()
    session.handle({"type": "open_demo", "name": "block"})
    faces = session.document.current.faces()
    x_faces = [i for i, f in faces if (n := planar_normal(f)) is not None and abs(n.X()) > 0.5]
    preview = {"type": "tool_preview", "tool": "push_pull", "selection": {"faces": [x_faces[0]]}, "params": {"distance": 2}}
    session.handle(preview)
    assert session.document.current.trace_faces is False
    session.handle({"type": "pin_add", "selection": {"faces": x_faces}})
    header = decode_binary(session.handle(preview))[0]
    assert session.document.current.trace_faces is True
    assert len(header["pinned"]) == 1


def test_a_plane_stays_when_only_one_of_its_faces_is_pushed():
    before = Document((Box(40, 30, 20) - Pos(0, 0, 5) * Box(10, 30, 10)).wrapped).current  # a groove leaves two tops on one plane
    tops = [i for i, f in before.faces() if (n := planar_normal(f)) is not None and n.Z() > 0.9 and abs(pinrefs.plane_of(f)["origin"][2] - 10) < 1e-6]
    assert len(tops) == 2
    ref = pinrefs.plane_of(before.face(tops[0]))
    for pushed in tops:
        result = TOOLS["push_pull"].execute(before, Selection(faces=[pushed]), {"distance": 4.0}, preview=False)
        assert pinrefs.followed(before, Topology(result.shape, bodies=()), result.tracked_faces, ref, result.history) == ref


def test_an_axis_stays_when_only_one_of_two_holes_on_it_is_resized():
    fork = Box(40, 30, 30) - Box(40, 30, 10) - Cylinder(4, 30) + Pos(18, 0, 0) * Box(4, 30, 30)
    before = Document(fork.wrapped).current
    walls = [i for i, f in before.faces() if pinrefs.axis_of(f) is not None]
    assert len(walls) == 2
    ref = pinrefs.axis_of(before.face(walls[0]))
    result = TOOLS["resize_hole"].execute(before, Selection(faces=[walls[1]]), {"diameter": 10.0}, preview=False)
    followed = pinrefs.followed(before, Topology(result.shape, bodies=()), result.tracked_faces, ref, result.history)
    assert followed is not None and pinrefs.same(followed, ref)
