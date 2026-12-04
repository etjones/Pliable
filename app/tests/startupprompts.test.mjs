import test from "node:test";
import assert from "node:assert/strict";
import { startupPromptsDisabled } from "../src/startupprompts.ts";

test("the flag turns the startup pop-ups off in development builds", () => {
  assert.equal(startupPromptsDisabled(true, "1"), true);
});
test("the flag is ignored in production builds", () => {
  assert.equal(startupPromptsDisabled(false, "1"), false);
});
test("without the flag, or with any other value, the pop-ups stay", () => {
  assert.equal(startupPromptsDisabled(true, undefined), false);
  assert.equal(startupPromptsDisabled(true, ""), false);
  assert.equal(startupPromptsDisabled(true, "0"), false);
  assert.equal(startupPromptsDisabled(true, "false"), false);
});
