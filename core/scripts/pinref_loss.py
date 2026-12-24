"""Count the references pinned dimensions would lose on the demo models: by geometry alone, and with the face history first.

Usage: uv run python scripts/pinref_loss.py [--demo NAME ...] [--tool ID ...] [--edits N] [--refs N]

For each demo model and each edit tool, the first few selections the tool accepts are committed (with its drag value
set to 2 when its default changes nothing). Every plane of a flat face and every axis of a round face of the model
before the edit is then followed onto the result twice with `pinrefs.followed`: without the history (as before the
face history existed) and with it. One line per tool and demo, then the totals:
lost_geo / lost_hist   references each way loses
gained                 lost by geometry, followed with the history
dropped                followed by geometry, lost with the history (the history disagrees or the faces turned)
moved                  followed both ways to different places (should be 0: the history never rebinds silently)
This is a measuring script; it changes nothing.
"""

import argparse
import json
import time
from typing import Any

from pliable import pinneddims, pinrefs
from pliable.demos import DEMOS, load_demo
from pliable.document import Document
from pliable.ops import planar_normal
from pliable.tools import TOOLS, Selection
from pliable.topology import Topology

TOOL_IDS = ["push_pull", "add_hole", "fillet_chamfer", "resize_hole", "move_hole", "delete_face", "draft", "align_face", "add_slot", "cut_plane", "shell", "offset_body", "resize_fillet", "round_face"]


def references(topology: Topology, limit: int) -> list[dict]:
    """The distinct planes of the flat faces and axes of the round faces, at most `limit` of each."""
    planes: list[dict] = []
    axes: list[dict] = []
    for _, face in topology.faces():
        if planar_normal(face) is not None:
            ref = pinrefs.plane_of(face)
            if len(planes) < limit and not any(pinrefs.same(ref, p) for p in planes):
                planes.append(ref)
        elif (ref := pinrefs.axis_of(face)) is not None and len(axes) < limit and not any(pinrefs.same(ref, a) for a in axes):
            axes.append(ref)
    return planes + axes


def selections(topology: Topology) -> list[Selection]:
    picks = [Selection(faces=[i]) for i, _ in topology.faces()]
    picks += [Selection(edges=[i]) for i, _ in topology.edges()]
    return [Selection(bodies=[b.id for b in topology.bodies.bodies[:1]])] + picks


def param_sets(tool: Any) -> list[dict]:
    drag = next((p for p in tool.params if p.drag), None) or next((p for p in tool.params if p.kind == "length" and p.default == 0), None)
    return [{}] if drag is None else [{drag.name: 2.0}, {drag.name: -2.0}]


def edits(tool: Any, topology: Topology, count: int, tries: int = 60):
    """Up to `count` committed results of the tool on `topology` that change the model: (result, its topology)."""
    found, tried = [], 0
    for selection in selections(topology):
        if len(found) >= count or tried >= tries:
            break
        try:
            if not tool.available(topology, selection):
                continue
        except Exception:
            continue
        tried += 1
        for params in param_sets(tool):
            try:
                result = tool.execute(topology, selection, params, preview=False)
            except Exception:
                continue
            if result.shape is not None and not result.shape.IsSame(topology.shape) and result.history is not None:
                found.append((result, Topology(result.shape, bodies=())))
                break
    return found


def tally(before: Topology, after: Topology, result: Any, refs: list[dict]) -> dict:
    counts = {"refs": 0, "lost_geo": 0, "lost_hist": 0, "gained": 0, "dropped": 0, "moved": 0}
    tracked = pinneddims._faces(list(result.tracked_faces))  # as pinned dimensions see them
    for ref in refs:
        geo = pinrefs.followed(before, after, tracked, ref)
        hist = pinrefs.followed(before, after, tracked, ref, result.history)
        counts["refs"] += 1
        counts["lost_geo"] += geo is None
        counts["lost_hist"] += hist is None
        counts["gained"] += geo is None and hist is not None
        counts["dropped"] += geo is not None and hist is None
        counts["moved"] += geo is not None and hist is not None and not pinrefs.same(geo, hist)
    return counts


def measure(demo: str, tool_id: str, edit_count: int, ref_limit: int) -> dict:
    topology = Document(load_demo(demo)).current
    refs = references(topology, ref_limit)
    total = {"demo": demo, "tool": tool_id, "edits": 0}
    for result, after in edits(TOOLS[tool_id], topology, edit_count):
        total["edits"] += 1
        for key, value in tally(topology, after, result, refs).items():
            total[key] = total.get(key, 0) + value
    return total


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo", action="append", help=f"demo models (default: all of {', '.join(DEMOS)})")
    parser.add_argument("--tool", action="append", help="tool ids (default: a set of common edit tools)")
    parser.add_argument("--edits", type=int, default=3, help="edits per tool and demo")
    parser.add_argument("--refs", type=int, default=40, help="at most this many planes and this many axes per model")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    totals: dict[str, int] = {}
    for demo in args.demo or list(DEMOS):
        for tool_id in args.tool or TOOL_IDS:
            start = time.time()
            row = measure(demo, tool_id, args.edits, args.refs)
            row["seconds"] = round(time.time() - start, 1)
            print(json.dumps(row), flush=True)
            for key, value in row.items():
                if isinstance(value, int) and key != "seconds":
                    totals[key] = totals.get(key, 0) + value
    print(json.dumps({"total": totals}))


if __name__ == "__main__":
    main()
