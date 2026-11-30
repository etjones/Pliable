import { test } from "node:test";
import assert from "node:assert/strict";
import { keptDimension, withLocks } from "../src/keptdimview.ts";

const entry = { id: 3, value: 40, intact: true, points: [[20, 0, 0], [-20, 0, 0]] };

test("a kept dimension is drawn between its two points with a closed lock that releases it", () => {
  const released = [];
  const dim = keptDimension(entry, (id) => released.push(id));
  assert.equal(dim.kind, "linear");
  assert.deepEqual(dim.points, entry.points);
  assert.equal(dim.text, "40");
  assert.equal(dim.kept, 3);
  assert.equal(dim.lock.closed, true);
  dim.lock.toggle();
  assert.deepEqual(released, [3]);
});

test("only a face distance or an edge length gets a lock, and it is open until the dimension is kept", () => {
  const measured = [
    { kind: "linear", text: "40", points: [], edit: { kind: "face_distance", value: 40, canFlip: true } },
    { kind: "linear", text: "30", points: [], edit: { kind: "edge_length", value: 30, canFlip: true } },
    { kind: "diameter", text: "Ø6", points: [], edit: { kind: "hole_diameter", value: 6, canFlip: false } },
    { kind: "linear", text: "12", points: [], editNote: "not editable" },
  ];
  const out = withLocks(measured, () => {}, () => {});
  assert.deepEqual(out.map((d) => d.lock?.closed), [false, false, undefined, undefined]);
  assert.deepEqual(out.map((d) => d.text), ["40", "30", "Ø6", "12"]);
});

test("the open lock keeps the dimension", () => {
  let kept = 0;
  const [dim] = withLocks([{ kind: "linear", text: "40", points: [], edit: { kind: "face_distance", value: 40, canFlip: true } }], () => kept++, () => {});
  dim.lock.toggle();
  assert.equal(kept, 1);
});

test("a measured dimension that is already kept has a closed lock that releases that kept dimension", () => {
  const released = [];
  const [dim] = withLocks([{ kind: "linear", text: "40", points: [], kept: 7, edit: { kind: "face_distance", value: 40, canFlip: true } }], () => {}, (id) => released.push(id));
  assert.equal(dim.lock.closed, true);
  dim.lock.toggle();
  assert.deepEqual(released, [7]);
});
