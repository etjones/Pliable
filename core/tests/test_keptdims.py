"""Kept dimensions: a distance between two flat faces is held through edits, or the edit is refused."""

import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder

from pliable.ops import OperationError, planar_normal
from pliable.protocol import decode_binary
from pliable.server import RequestError, Session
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


def test_pushing_one_end_moves_the_other_so_the_width_holds(block: Session) -> None:
    kept = keep_width(block)
    header = push(block, x_face(block, 1), 5)
    assert x_planes(block) == [-15, 25]
    assert volume_of(block.document.current.shape) == pytest.approx(BLOCK_VOLUME)
    assert header["keptDriving"] == [kept["id"]]
    assert header["kept"][0]["value"] == pytest.approx(40)
    assert header["selection"]["faces"] == [x_face(block, 1)]


def test_a_preview_shows_the_follow_without_changing_the_model(block: Session) -> None:
    keep_width(block)
    header = push(block, x_face(block, 1), 5, commit=False)
    assert sorted(p[0] for p in header["kept"][0]["points"]) == pytest.approx([-15, 25])
    assert x_planes(block) == [-20, 20]


def test_pushing_the_other_end_holds_the_width_too(block: Session) -> None:
    keep_width(block)
    push(block, x_face(block, -1), -3)
    assert x_planes(block) == [-17, 23]


def test_a_face_that_is_not_an_end_extends_as_before(block: Session) -> None:
    keep_width(block)
    top = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).Z() > 0.5)
    header = push(block, top, 5)
    assert volume_of(block.document.current.shape) == pytest.approx(40 * 30 * 25)
    assert "keptDriving" not in header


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
    push(block, x_face(block, 1), 2)
    assert x_planes(block)[1] - x_planes(block)[0] == pytest.approx(50)


def test_undo_and_redo_carry_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    push(block, x_face(block, 1), 5)
    block.handle({"type": "undo"})
    assert x_planes(block) == [-20, 20]
    assert block.document.kept_list()[0]["ends"][1]["origin"][0] == pytest.approx(20)
    block.handle({"type": "undo"})
    assert block.document.kept_list() == []
    block.handle({"type": "redo"})
    assert len(block.document.kept_list()) == 1


def test_a_released_dimension_no_longer_acts(block: Session) -> None:
    kept = keep_width(block)
    block.handle({"type": "kept_release", "id": kept["id"]})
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
    header = push(block, x_face(block, 1), 5)
    assert x_planes(block) == [-15, 25]
    assert sorted(p[0] for p in header["kept"][0]["points"]) == pytest.approx([-15, 25])


def test_two_kept_dimensions_that_share_a_face_both_hold(block: Session) -> None:
    keep_width(block)
    push(block, x_face(block, 1), 0)  # no change: only makes sure a zero push is harmless
    block.handle({"type": "tool_commit", "tool": "add_boss", "selection": {"faces": [x_face(block, 1)]}, "params": {"diameter": 8, "height": 6}})
    cap = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).X() > 0.5 and abs(BRepAdaptor_Surface(f).Plane().Location().X() - 26) < 1e-6)
    block.handle({"type": "kept_add", "selection": {"faces": [x_face_at(block, 20), cap]}})
    push(block, cap, 4)
    assert x_planes(block) == [-16, 24, 30]


def x_face_at(s: Session, x: float) -> int:
    return next(i for i, f in s.document.current.faces() if planar_normal(f) is not None and planar_normal(f).X() > 0.5 and abs(BRepAdaptor_Surface(f).Plane().Location().X() - x) < 1e-6)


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


def hole_axis_x(s: Session) -> float:
    return next(BRepAdaptor_Surface(f).Cylinder().Location().X() for _, f in s.document.current.faces() if BRepAdaptor_Surface(f).GetType() == GeomAbs_Cylinder)


def test_a_hole_between_the_ends_stays_where_it_is(block: Session) -> None:
    top = next(i for i, f in block.document.current.faces() if planar_normal(f) is not None and planar_normal(f).Z() > 0.5)
    block.handle({"type": "tool_commit", "tool": "add_hole", "selection": {"faces": [top]}, "params": {"diameter": 6}})
    keep_width(block)
    push(block, x_face(block, 1), 5)
    assert x_planes(block) == [-15, 25]
    assert hole_axis_x(block) == pytest.approx(0)


def test_moving_the_whole_body_carries_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "move_body", "selection": {"bodies": [1]}, "params": {"dx": 7}})
    assert sorted(end["origin"][0] for end in block.document.kept_list()[0]["ends"]) == pytest.approx([-13, 27])
    assert block.document.kept_list()[0]["anchor"][0] == pytest.approx(-13)
    push(block, x_face(block, 1), 5)
    assert x_planes(block) == [-8, 32]


def test_turning_the_whole_body_turns_the_kept_dimension(block: Session) -> None:
    keep_width(block)
    block.handle({"type": "tool_commit", "tool": "move_body", "selection": {"bodies": [1]}, "params": {"rz": 90}})
    kept = block.document.kept_list()[0]
    assert all(abs(end["normal"][1]) == pytest.approx(1) for end in kept["ends"])
    assert decode_binary(block.handle({"type": "undo"}))[0]["kept"][0]["intact"]
