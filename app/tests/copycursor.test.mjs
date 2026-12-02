// The system's copy cursor over the 3D view while Apply to: Copy is on.
import test from "node:test";
import assert from "node:assert/strict";
import { CopyCursor, COPY_CURSOR } from "../src/copycursor.ts";

test("Copy on shows the system's copy cursor and Copy off gives the view its own cursor back", () => {
  const el = { style: { cursor: "" } };
  const cursor = new CopyCursor(el);
  cursor.set(true);
  assert.equal(el.style.cursor, COPY_CURSOR);
  assert.equal(COPY_CURSOR, "copy"); // the standard name: each system draws its own mark
  cursor.set(false);
  assert.equal(el.style.cursor, "");
});

test("the style is written only when the state changes, so another cursor set meanwhile is left alone", () => {
  const el = { style: { cursor: "" } };
  const cursor = new CopyCursor(el);
  cursor.set(false);
  el.style.cursor = "grab";
  cursor.set(false);
  assert.equal(el.style.cursor, "grab");
});
