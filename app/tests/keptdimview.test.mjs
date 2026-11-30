import { test } from "node:test";
import assert from "node:assert/strict";
import { drivingNotice, keptDimension, keptExtras, keptText, withKeepMenu } from "../src/keptdimview.ts";

const entry = { id: 3, value: 40, intact: true, points: [[20, 0, 0], [-20, 0, 0]] };

test("a kept dimension is drawn between its two points with the lock mark and its id", () => {
  const dim = keptDimension(entry, false, () => {});
  assert.equal(dim.kind, "linear");
  assert.deepEqual(dim.points, entry.points);
  assert.equal(dim.text, keptText(40));
  assert.ok(dim.text.endsWith(" 40"));
  assert.equal(dim.kept, 3);
  assert.equal(dim.selected, false);
});

test("the kept dimension that moves another face is highlighted, the others are not", () => {
  const other = { ...entry, id: 4 };
  const [first, second] = keptExtras([entry, other], [4], () => {});
  assert.equal(first.selected, false);
  assert.equal(second.selected, true);
});

test("a kept dimension whose first face is gone has nowhere to be drawn", () => {
  assert.deepEqual(keptExtras([{ id: 5, value: 10, intact: false }], [], () => {}), []);
});

test("a right-click on a kept dimension passes its id to the menu", () => {
  const seen = [];
  const [dim] = keptExtras([entry], [], (id) => seen.push(id));
  dim.menu({});
  assert.deepEqual(seen, [3]);
});

test("only a face distance or an edge length gets the Keep menu", () => {
  const measured = [
    { kind: "linear", text: "40", points: [], edit: { kind: "face_distance", value: 40, canFlip: true } },
    { kind: "linear", text: "30", points: [], edit: { kind: "edge_length", value: 30, canFlip: true } },
    { kind: "diameter", text: "Ø6", points: [], edit: { kind: "hole_diameter", value: 6, canFlip: false } },
    { kind: "linear", text: "12", points: [], editNote: "not editable" },
  ];
  const out = withKeepMenu(measured, () => {});
  assert.deepEqual(out.map((d) => typeof d.menu), ["function", "function", "undefined", "undefined"]);
  assert.deepEqual(out.map((d) => d.text), ["40", "30", "Ø6", "12"]);
});

test("a measured dimension that is already kept shows the lock mark and its menu gets the kept id", () => {
  const seen = [];
  const [dim] = withKeepMenu([{ kind: "linear", text: "40", points: [], kept: 7, edit: { kind: "face_distance", value: 40, canFlip: true } }], (id) => seen.push(id));
  assert.equal(dim.text, keptText(40));
  dim.menu({});
  assert.deepEqual(seen, [7]);
});

test("the notice names the kept value", () => {
  assert.equal(drivingNotice(25.4), "Distance kept at 25.4: the opposite face moves too");
});
