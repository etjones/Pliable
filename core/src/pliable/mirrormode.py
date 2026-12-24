"""Mirror modeling mode: a change made on one side of a chosen plane is repeated on the other side.

A change is the material an operation added (new minus old) and the material it removed (old minus new). The added
part is mirrored in the plane and fused in, the removed part is mirrored and cut out, so a model that was symmetric
stays symmetric. Whole-body moves are not mirrored (they have no added or removed material of their own to repeat)."""

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepTools import BRepTools_History
from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

from .facehistory import record_offspring, record_replacement, shapes_of
from .ops import OperationError, OpResult, _boolean, _follow, _volume_of, solids_of, unify_result
from .subshapes import sub_shapes
from .symmetric import TOLERANCE, centre_and_area

MIN_VOLUME = 1e-6


def _mirrored(shape, plane: dict) -> BRepBuilderAPI_Transform:
    trsf = gp_Trsf()
    trsf.SetMirror(gp_Ax2(gp_Pnt(*plane["origin"]), gp_Dir(*plane["normal"])))
    maker = BRepBuilderAPI_Transform(shape, trsf, True)
    record_offspring(maker, shape)
    return maker


def _material(op) -> object | None:
    """A boolean whose result holds material, else None."""
    if op is None or not solids_of(op.Shape()) or _volume_of(op.Shape()) < MIN_VOLUME:
        return None
    return op


def _twin(faces: list, face, plane: dict):
    """The one of `faces` that is the mirror image of `face` in `plane` (same kind of surface, same area, mirrored middle), or None."""
    trsf = gp_Trsf()
    trsf.SetMirror(gp_Ax2(gp_Pnt(*plane["origin"]), gp_Dir(*plane["normal"])))
    kind, (centre, area) = BRepAdaptor_Surface(face).GetType(), centre_and_area(face)
    mirrored = gp_Pnt(*centre).Transformed(trsf)
    for other in faces:
        if other.IsSame(face) or BRepAdaptor_Surface(other).GetType() != kind:
            continue
        other_centre, other_area = centre_and_area(other)
        if abs(other_area - area) <= TOLERANCE * max(1.0, area) and gp_Pnt(*other_centre).Distance(mirrored) <= TOLERANCE:
            return other
    return None


def _record_replaced(old, history: BRepTools_History | None, plane: dict, shape, repeat, change, image: BRepBuilderAPI_Transform) -> None:
    """Report the faces that the change, repeated by `repeat` on `shape`, takes away on the other side: where the change
    itself replaced the face opposite such a face, the mirror image of the replacement replaces it. `change` is the
    boolean that made the changed material, `image` its mirror image."""
    if history is None:
        return
    gone = [face for face in sub_shapes(shape, TopAbs_FACE) if repeat.IsDeleted(face)]
    if not gone:
        return
    faces = [TopoDS.Face(face) for face in sub_shapes(old, TopAbs_FACE)]
    pairs = []
    for face in faces:
        lost = [g for g in _became(history, face) if any(g.IsSame(d) for d in gone)]
        twin = _twin(faces, face, plane) if lost else None
        if twin is None:
            continue
        own = {hash(f) for f in sub_shapes(change.Shape(), TopAbs_FACE)}
        images = [image.ModifiedShape(f) for new in _became(history, twin) for f in _follow(change, [new]) if hash(f) in own]
        pairs += [(g, made) for g in lost for made in images]
    record_replacement(pairs)


def _became(history: BRepTools_History, face) -> list:
    """The faces `face` was changed into, itself when it was not changed."""
    return [] if history.IsRemoved(face) else shapes_of(history.Modified(face)) or [face]


def mirror_result(old, result: OpResult, plane: dict) -> OpResult:
    """`result` with its change to `old` repeated on the other side of `plane`."""
    new = result.shape
    if new.IsSame(old) or not solids_of(new):
        return result
    shape, tracked = new, list(result.tracked_faces)
    if not solids_of(old):
        return result  # nothing to compare with: a first body is mirrored by building the second half later
    added = _material(_boolean(new, old, False, glue=False))
    removed = _material(_boolean(old, new, False, glue=False))
    if added is not None:
        image = _mirrored(added.Shape(), plane)
        fuse = _boolean(shape, image.Shape(), True, glue=False)
        if fuse is None:
            raise OperationError("Mirror mode could not repeat this change on the other side; turn mirror mode off to do it")
        _record_replaced(old, result.history, plane, shape, fuse, added, image)
        shape, tracked = fuse.Shape(), _follow(fuse, tracked)
    if removed is not None:
        image = _mirrored(removed.Shape(), plane)
        cut = _boolean(shape, image.Shape(), False, glue=False)
        if cut is None:
            raise OperationError("Mirror mode could not repeat this cut on the other side; turn mirror mode off to do it")
        _record_replaced(old, result.history, plane, shape, cut, removed, image)
        shape, tracked = cut.Shape(), _follow(cut, tracked)
    if shape is new:
        return result
    return unify_result(OpResult(shape, tracked, list(result.tracked_edges), list(result.tracked_vertices)))
