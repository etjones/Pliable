"""Kept dimensions: a change that would alter the kept distance between two flat faces is refused; others go through."""

import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.gp import gp_Trsf, gp_Vec

from pliable import keptdims
from pliable.ops import OperationError, OpResult, planar_normal
from pliable.protocol import decode_binary
from pliable.server import RequestError, Session
from pliable.tools import Selection
from pliable.topology import Topology
from pliable.volume import volume_of

BLOCK_VOLUME = 40 * 30 * 20


@pytest.fixture
def block() -> Session:
    """A 40 x 30 x 20 block centered on the origin."""
    s = Session()
    s.handle({"type": "open_demo", "name": "block"})
    return s


def x_face(s: Session, sign: int) -> int:
    """The id of the flat face whose outward normal is along X in the direction of `sign`."""
    return next(i for i, f in s.document.current.faces() if planar_normal(f) is not None and planar_normal(f).X() * sign > 0.5)


def x_planes(s: Session) -> list[float]:
    return sorted({round(BRepAdaptor_Surface(f).Plane().Location().X(), 6) for _, f in s.document.current.faces() if planar_normal(f) is not None and abs(planar_normal(f).X()) > 0.5})


def keep_width(s: Session) -> dict:
    header = decode_binary(s.handle({"type": "kept_add", "selection": {"faces": [x_face(s, -1), x_face(s, 1)]}}))[0]
    return header["kept"][0]


def push(s: Session, face: int, distance: float, commit: bool = True) -> dict:
    kind = "tool_commit" if commit else "tool_preview"
    return decode_binary(s.handle({"type": kind, "tool": "push_pull", "selection": {"faces": [face]}, "params": {"distance": distance}}))[0]


def test_keeping_the_width_records_its_value_and_where_to_draw_it(block: Session) -> None:
    kept = keep_width(block)
    assert kept["value"] == pytest.approx(40)
    assert kept["intact"]
    assert abs(kept["points"][0][0] - kept["points"][1][0]) == pytest.approx(40)


def refused(s: Session, request: dict) -> str:
    """The message of the refusal; the model and the kept dimensions must be as they were."""
    before = (x_planes(s), volume_of(s.document.current.shape), s.document.kept_list())
    with pytest.raises(OperationError, match="is kept") as error:
        s.handle(request)
    assert (x_planes(s), volume_of(s.document.current.shape), s.document.kept_list()) == before
    return str(error.value)


def test_pushing_an_end_of_a_kept_dimension_is_refused(block: Session) -> None:
    keep_width(block)
    for sign, distance in ((1, 5), (-1, -3)):
        message = refused(block, {"type": "tool_commit", "tool": "push_pull", "selection": {"faces": [x_face(block, sign)]}, "params": {"distance": distance}})
        assert "40" in message and "move one of its faces" in message


def test_a_preview_of_such_a_push_is_refused_too(block: Session) -> None:
    keep_width(block)
    refused(block, {"type": "tool_preview", "tool": "push_pull", "selection": {"faces": [x_face(block, 1)]}, "params": {"distance": 5}})


def test_a_preview_of_an_allowed_change_lists_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    top = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).Z() > 0.5)
    header = push(block, top, 5, commit=False)
    assert header["kept"][0]["intact"]
    assert sorted(p[0] for p in header["kept"][0]["points"]) == pytest.approx([-20, 20])


def test_a_face_that_is_not_an_end_extends_as_before(block: Session) -> None:
    keep_width(block)
    top = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).Z() > 0.5)
    push(block, top, 5)
    assert volume_of(block.document.current.shape) == pytest.approx(40 * 30 * 25)
    assert block.document.kept_list()[0]["value"] == pytest.approx(40)


def test_adding_onto_a_kept_end_leaves_both_ends_in_place(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "add_boss", "selection": {"faces": [x_face(block, 1)]}, "params": {"diameter": 8, "height": 6}})
    assert any(BRepAdaptor_Surface(f).GetType() == GeomAbs_Cylinder for _, f in block.document.current.faces())
    assert {-20, 20} <= set(x_planes(block))
    assert volume_of(block.document.current.shape) > BLOCK_VOLUME
    assert block.document.kept_list()[0]["value"] == pytest.approx(40)


def test_typing_a_value_into_a_kept_dimension_changes_it(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "dimension_edit", "selection": {"faces": [x_face(block, -1), x_face(block, 1)]}, "dimension": "face_distance", "value": 50, "commit": True})
    assert x_planes(block)[1] - x_planes(block)[0] == pytest.approx(50)
    assert block.document.kept_list()[0]["value"] == pytest.approx(50)
    assert "50" in refused(block, {"type": "tool_commit", "tool": "push_pull", "selection": {"faces": [x_face(block, 1)]}, "params": {"distance": 2}})


def test_growing_a_body_with_several_parallel_faces_is_refused_as_a_change_not_as_a_removed_face() -> None:
    bracket = Session()
    bracket.handle({"type": "open_demo", "name": "bracket"})
    for edge, _ in bracket.document.current.edges():
        try:
            bracket.handle({"type": "kept_add", "selection": {"edges": [edge]}})
        except (OperationError, RequestError):
            continue
        if bracket.document.kept_list()[0]["value"] == pytest.approx(10):
            break
        bracket.handle({"type": "kept_release", "kept_id": bracket.document.kept_list()[0]["id"]})
    with pytest.raises(OperationError, match="is kept, and this edit would change it"):
        bracket.handle({"type": "tool_preview", "tool": "offset_body", "selection": {}, "params": {"distance": 1}})


def test_undo_and_redo_carry_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "move_body", "selection": {"bodies": [1]}, "params": {"dx": 7}})
    block.handle({"type": "undo"})
    assert sorted(end["origin"][0] for end in block.document.kept_list()[0]["ends"]) == pytest.approx([-20, 20])
    block.handle({"type": "undo"})
    assert block.document.kept_list() == []
    block.handle({"type": "redo"})
    assert len(block.document.kept_list()) == 1


def test_a_released_dimension_no_longer_acts(block: Session) -> None:
    kept = keep_width(block)
    refused(block, {"type": "tool_commit", "tool": "push_pull", "selection": {"faces": [x_face(block, 1)]}, "params": {"distance": 5}})
    block.handle({"type": "kept_release", "kept_id": kept["id"]})
    push(block, x_face(block, 1), 5)
    assert x_planes(block) == [-20, 25]


def test_an_edge_length_is_kept_as_the_distance_between_its_end_faces(block: Session) -> None:
    t = block.document.current
    edge = next(i for i, e in t.edges() if all(abs(planar_normal(f).X()) < 0.5 for f in t.edge_faces(e)))
    header = decode_binary(block.handle({"type": "kept_add", "selection": {"edges": [edge]}}))[0]
    assert header["kept"][0]["value"] == pytest.approx(40)
    start, end = header["kept"][0]["points"]
    curve = BRepAdaptor_Curve(t.edge(edge))
    ends = [curve.Value(p) for p in (curve.FirstParameter(), curve.LastParameter())]
    drawn = [c for point in sorted([start, end]) for c in point]
    assert drawn == pytest.approx([c for point in sorted([p.X(), p.Y(), p.Z()] for p in ends) for c in point])  # drawn along the edge it was kept on
    refused(block, {"type": "tool_commit", "tool": "push_pull", "selection": {"faces": [x_face(block, 1)]}, "params": {"distance": 5}})


def rib_x_faces(s: Session) -> list[int]:
    """The two X faces of a 10 mm cube joined onto the top of the block."""
    return [i for i, f in s.document.current.faces() if planar_normal(f) is not None and abs(planar_normal(f).X()) > 0.5 and abs(abs(BRepAdaptor_Surface(f).Plane().Location().X()) - 20) > 1]


@pytest.fixture
def ribbed(block: Session) -> Session:
    """The block with a 10 mm cube joined onto its top, the cube's width along X kept."""
    block.handle({"type": "tool_commit", "tool": "add_box", "selection": {}, "params": {"width": 10, "depth": 10, "height": 10, "x": 0, "y": 0, "z": 15, "new_body": 1}})
    block.handle({"type": "tool_commit", "tool": "body_boolean", "selection": {"bodies": [b.id for b in block.document.current.bodies.bodies]}, "params": {"mode": 0}})
    assert len(block.document.current.bodies.bodies) == 1
    assert len(rib_x_faces(block)) == 2
    block.handle({"type": "kept_add", "selection": {"faces": rib_x_faces(block)}})
    assert block.document.kept_list()[0]["value"] == pytest.approx(10)
    return block


def test_a_stretch_that_moves_one_kept_end_along_the_dimension_is_refused(block: Session) -> None:
    keep_width(block)
    refused(block, {"type": "tool_commit", "tool": "stretch", "selection": {"faces": [x_face(block, 1)]}, "params": {"dx": 5}})


def test_a_stretch_across_the_dimension_goes_through(block: Session) -> None:
    keep_width(block)
    top = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).Z() > 0.5)
    block.handle({"type": "tool_commit", "tool": "stretch", "selection": {"faces": [top]}, "params": {"dz": 5}})
    assert volume_of(block.document.current.shape) == pytest.approx(40 * 30 * 25)
    assert block.document.kept_list()[0]["value"] == pytest.approx(40)


def test_faces_that_move_together_keep_the_dimension_and_take_it_along(block: Session) -> None:
    """The rule itself, on a result in which both ends moved by the same amount (as a stretch of both would leave them)."""
    before = block.document.current
    kept = [keptdims.make(before, Selection(faces=[x_face(block, -1), x_face(block, 1)]), 1)]
    shift = gp_Trsf()
    shift.SetTranslation(gp_Vec(3, 0, 0))
    after = Topology(BRepBuilderAPI_Transform(before.shape, shift, True).Shape())
    held = keptdims.enforce(before, after, OpResult(after.shape, []), kept)
    assert sorted(end["origin"][0] for end in held[0]["ends"]) == pytest.approx([-17, 23])
    assert held[0]["value"] == pytest.approx(40)
    assert keptdims.intact(after, held[0])


def test_a_stretch_that_moves_one_end_of_the_rib_is_refused(ribbed: Session) -> None:
    refused(ribbed, {"type": "tool_commit", "tool": "stretch", "selection": {"faces": rib_x_faces(ribbed)[:1]}, "params": {"dx": 3}})


def test_keeping_the_same_dimension_twice_is_refused(block: Session) -> None:
    keep_width(block)
    with pytest.raises(RequestError):
        keep_width(block)


def test_an_edit_that_tilts_a_kept_end_is_refused_and_nothing_changes(block: Session) -> None:
    keep_width(block)
    with pytest.raises(OperationError, match="is kept"):
        block.handle({"type": "tool_commit", "tool": "draft", "selection": {"faces": [x_face(block, 1)]}, "params": {"angle": 5}})
    assert x_planes(block) == [-20, 20]
    assert volume_of(block.document.current.shape) == pytest.approx(BLOCK_VOLUME)
    assert len(block.document.kept_list()) == 1


def test_moving_the_whole_body_carries_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "move_body", "selection": {"bodies": [1]}, "params": {"dx": 7}})
    assert sorted(end["origin"][0] for end in block.document.kept_list()[0]["ends"]) == pytest.approx([-13, 27])
    assert block.document.kept_list()[0]["anchor"][0] == pytest.approx(-13)
    assert x_planes(block) == [-13, 27]


def test_turning_the_whole_body_turns_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "move_body", "selection": {"bodies": [1]}, "params": {"rz": 90}})
    kept = block.document.kept_list()[0]
    assert all(abs(end["normal"][1]) == pytest.approx(1) for end in kept["ends"])
    assert decode_binary(block.handle({"type": "undo"}))[0]["kept"][0]["intact"]
