"""Apply to: Copy on the hole and boss move tools: the original stays and a moved copy is cut (a hole) or fused (a boss) beside it."""

from OCP.TopoDS import TopoDS_Shape
from OCP.gp import gp_Trsf, gp_Vec

from ..feature_finder import selected_features
from ..holes import follow_cylinder
from ..ops import MIN_DISTANCE, OpResult, solids_of
from ..pushpull_modes import nothing_to_subtract
from ..tools import Param
from ..volume import volume_of
from .arrays import _copy_at, _feature_holes, _feature_solid
from .solids import _combine, _compound, finish

COPY = Param("copy", "number", 0)
NO_MOVE = "Move the copy away from the original first"
REMOVES_NOTHING = "The copy of the hole removes nothing: move it onto the body"
OFF_BODY = "The copy of the boss must stand on the body"
_CHANGE = 1e-6  # the least volume a copy must remove or add


def wants_copy(values: dict) -> bool:
    return values.get("copy", 0.0) >= 0.5


def _refusal(before: TopoDS_Shape, after: TopoDS_Shape, boss: bool) -> str | None:
    """Why a copy is refused: a hole that removes nothing, or a boss that adds nothing or floats free of the body."""
    change = volume_of(after) - volume_of(before)
    if boss:
        return OFF_BODY if change < _CHANGE or len(solids_of(after)) > len(solids_of(before)) else None
    return REMOVES_NOTHING if -change < _CHANGE else None


def unmoved_copy(shape: TopoDS_Shape, faces: list, preview: bool) -> OpResult:
    """A copy with no move would lie on its original: a commit refuses, a preview keeps the model and says why."""
    return nothing_to_subtract(shape, faces, (), preview, NO_MOVE)


def place_copies(shape: TopoDS_Shape, placed: list[tuple[TopoDS_Shape, bool]], faces: list, preview: bool) -> OpResult:
    """Cut or fuse each (solid at the copy's place, is a boss) into `shape`. A copy that is refused leaves the model as it
    is: a commit raises, a preview carries the reason and the selected `faces`."""
    result = shape
    for boss in (False, True):
        solids = [solid for solid, is_boss in placed if is_boss == boss]
        if not solids:
            continue
        before = result
        result = _combine(before, _compound(solids), fuse=boss)
        message = _refusal(before, result, boss)
        if message:
            return nothing_to_subtract(shape, faces, () if boss else solids, preview, message)
    return finish(result)


def copy_selected(topology, selection, offset: gp_Vec, preview: bool, radius: float | None = None) -> OpResult:
    """A copy of every selected hole (whole: counterbore, countersink and thread) and boss, moved by `offset`; a boss copy
    takes `radius` when given. The walls of the copies are tracked, so the copies are selected afterwards."""
    faces = [topology.face(i) for i in selection.faces]
    if offset.Magnitude() < MIN_DISTANCE:
        return unmoved_copy(topology.shape, faces, preview)
    holes = _feature_holes(topology, selection)
    if not holes:
        selected_features(topology, selection)  # raises with the reason the selection is not round walls
    move = gp_Trsf()
    move.SetTranslation(offset)
    placed = [(_copy_at(_feature_solid(h, radius if h.boss else None), move), h.boss) for h in holes]
    result = place_copies(topology.shape, placed, faces, preview)
    if not result.notice:
        for face in faces:
            result.tracked_faces += follow_cylinder(result.shape, face, offset, radius)
    return result
