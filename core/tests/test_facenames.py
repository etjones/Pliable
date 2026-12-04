"""The face-id table (facenames.py): face names carried across edits by the face history, on the coverage script's models."""

from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from build123d import Box, Pos

from pliable.document import Document
from pliable.ops import solids_of
from pliable.protocol import decode_binary
from pliable.server import Session
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology

from test_facehistory import box, face_facing, holed, two_bodies


def commit(document: Document, tool: str, selection: Selection, params: dict):
    result = TOOLS[tool].execute(document.current, selection, params, preview=False)
    return document.commit(result.shape, history=result.history)


def names(topology) -> list[int]:
    return list(topology.face_names.names)


def test_a_new_document_names_its_faces_in_order():
    document = Document(box())
    assert names(document.current) == [0, 1, 2, 3, 4, 5]
    assert document.current.face_names.next == 6


def test_push_pull_keeps_the_names_of_the_faces_it_does_not_replace():
    document = Document(box())
    before = document.current
    top = face_facing(before, 1)
    after = commit(document, "push_pull", Selection(faces=[top]), {"distance": 5.0})
    kept = set(names(before)) - {before.face_names.names[top]}
    assert kept <= set(names(after))
    assert len(set(names(after))) == after.face_count  # every face has its own name
    assert max(names(after)) >= 6  # the new cap is named anew (until push/pull says it replaces the top)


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


def test_faces_merged_into_one_get_a_new_name():
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for solid in (Box(20, 20, 20), Pos(20, 0, 0) * Box(20, 20, 20)):
        builder.Add(compound, solid.wrapped)
    document = Document(compound)
    before = document.current
    after = commit(document, "body_boolean", Selection(bodies=[b.id for b in before.bodies.bodies]), {"mode": 0})
    top = face_facing(after, 1)
    assert after.face_names.names[top] >= before.face_names.next


def test_a_committed_tool_run_carries_the_names_through_the_server():
    session = Session()
    session.document = Document(box())
    before = session.document.current
    top = face_facing(before, 1)
    selection = {"faces": [top], "edges": [], "vertices": [], "bodies": [], "axes": []}
    header = decode_binary(session.handle({"type": "tool_commit", "tool": "push_pull", "selection": selection, "params": {"distance": 4}}))[0]
    assert not header.get("error"), header.get("error")
    after = session.document.current
    assert set(names(before)) - {before.face_names.names[top]} <= set(names(after))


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
