import test from "node:test";
import assert from "node:assert/strict";
import { installShellOpen } from "../src/shellopen.ts";

test("a file from the shell is opened once the page has its first model", () => {
  const opened = [];
  const w = {};
  const ready = installShellOpen(w, (name, data) => opened.push([name, data]));
  w.__pliableOpenProject("early.plbl", "AAAA");
  w.__pliableOpenProject("later.plbl", "BBBB");
  assert.deepEqual(opened, [], "the start-up has not loaded its model yet");
  ready();
  assert.deepEqual(opened, [["later.plbl", "BBBB"]], "the last file that arrived early");
  w.__pliableOpenProject("next.plbl", "CCCC");
  assert.deepEqual(opened.at(-1), ["next.plbl", "CCCC"]);
  ready(); // a reconnect to the core
  assert.equal(opened.length, 2, "nothing is opened twice");
});

test("a file the shell left before the page's script ran is found", () => {
  const opened = [];
  const w = { __pliablePendingOpen: ["left.plbl", "AAAA"] };
  const ready = installShellOpen(w, (name, data) => opened.push([name, data]));
  assert.equal(w.__pliablePendingOpen, undefined);
  ready();
  assert.deepEqual(opened, [["left.plbl", "AAAA"]]);
});

test("anything that is not a name and its data is ignored", () => {
  const opened = [];
  const w = {};
  installShellOpen(w, (name, data) => opened.push([name, data]))();
  w.__pliableOpenProject("only-a-name.plbl");
  w.__pliableOpenProject(1, 2);
  assert.deepEqual(opened, []);
});
