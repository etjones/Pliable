import { test } from "node:test";
import assert from "node:assert/strict";
import { createKeptDims } from "../src/keptdimwire.ts";

const entry = { id: 3, value: 40, intact: true, points: [[20, 0, 0], [-20, 0, 0]] };

function wired() {
  const sent = [];
  let extra = [];
  const kept = createKeptDims({ overlay: { setExtra: (dims) => (extra = dims) }, request: (kind, args) => sent.push({ kind, args }), selection: () => ({ edges: [7] }), hidden: () => false });
  return { kept, sent, extra: () => extra };
}

test("releasing a kept dimension names it as kept_id, never as id or type, which belong to the request itself", () => {
  const { kept, sent, extra } = wired();
  kept.onKept([entry]);
  extra()[0].lock.toggle();
  assert.deepEqual(sent, [{ kind: "kept_release", args: { kept_id: 3 } }]);
});

test("keeping a measured dimension sends the selection", () => {
  const { kept, sent } = wired();
  const [dim] = kept.decorateMeasured([{ kind: "linear", text: "30", points: [], edit: { kind: "edge_length", value: 30, canFlip: true } }]);
  dim.lock.toggle();
  assert.deepEqual(sent, [{ kind: "kept_add", args: { selection: { edges: [7] } } }]);
});
