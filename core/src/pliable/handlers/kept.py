"""Session methods for kept dimensions: keeping the dimension of a selection and releasing a kept one."""

from .. import keptdims
from ..tools import Selection
from .common import RequestError


class KeptHandlers:
    """Session methods for kept dimensions: keeping the dimension of a selection and releasing a kept one."""

    def _kept_edit(self, request: dict, kind: str) -> bytes:
        """Keep the dimension of the selection (two flat faces, or a straight edge), or release a kept dimension by id."""
        document = self._require_document()
        entries = document.kept_list()
        if kind == "kept_release":
            remaining = [e for e in entries if e["id"] != request.get("kept_id")]
            if len(remaining) == len(entries):
                raise RequestError("No such kept dimension")
            entries = remaining
        else:
            topology = document.current
            selection = Selection.from_json(request.get("selection"))
            if keptdims.matching(topology, selection, entries) is not None:
                raise RequestError("This dimension is already kept")
            entries.append(keptdims.make(topology, selection, document.new_kept_id()))
        target = document.set_kept(entries)
        self._autosave()
        return self._mesh_reply(target, {}, preview=False)
