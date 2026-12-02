/** "Apply to: Original | Copy" of Move/Rotate/Scale: the texts in one table (so they can be translated later) and the rule for when the choice shows.
 *  Pure data and logic, no DOM (toolformmove.ts draws it). */
export type ApplyTo = "original" | "copy";

/** Every word of the control: its label, and each button's text and tooltip. */
export const APPLY_TO_TEXT: { label: string; choices: Record<ApplyTo, { text: string; title: string; icon: string }> } = {
  label: "Apply to",
  choices: {
    original: { text: "Original", title: "Original: move, rotate or scale this body.", icon: "applyOriginal" },
    copy: { text: "Copy", title: "Copy: leave this body alone and make a new body with the change.", icon: "applyCopy" },
  },
};

/** What the choice copies, by the tool that carries it: a body (Move/Rotate/Scale), a hole (the Hole Editor's forms) or a boss (the Boss Editor's form). */
export type ApplyToKind = "body" | "hole" | "boss";

const KIND_OF: Record<string, ApplyToKind> = { move_body: "body", hole_features: "hole", move_hole: "hole", edit_boss: "boss" };

/** The kind of thing the open tool's choice copies, or null for a tool that has no such choice. */
export function applyToKind(toolId: string | null): ApplyToKind | null {
  return (toolId !== null && KIND_OF[toolId]) || null;
}

/** The two tooltips for a kind: the body's are the table's own, a hole's and a boss's name the feature. */
export function applyToTitles(kind: ApplyToKind): Record<ApplyTo, string> {
  if (kind === "body") return { original: APPLY_TO_TEXT.choices.original.title, copy: APPLY_TO_TEXT.choices.copy.title };
  return { original: `Original: move or change this ${kind}.`, copy: `Copy: leave this ${kind} alone and make a new ${kind} with the change.` };
}

/** Whether the choice shows in a form of the Hole Editor or Boss Editor: always for several holes and for bosses; in the one-hole form only for an existing hole
 *  (`newHole`: the form is placing a new hole on a flat face, which has nothing to copy). */
export function featureApplyToVisible(toolId: string, newHole: boolean): boolean {
  return applyToKind(toolId) !== null && !(toolId === "hole_features" && newHole);
}

/** The parameter of the tool that carries the choice (0 original, 1 copy). */
export const APPLY_TO_PARAM = "copy";

/** Whether the choice shows: the selection is whole bodies (bodies, or faces that only name a body), not edges or vertices; a kept sketch being moved shows it too.
 *  With nothing selected the tool acts on the whole model, which it does only when the model has one body (with several it waits for a selection). */
export function applyToVisible(selection: readonly { kind: string }[], movingSketch: boolean, bodyCount: number): boolean {
  if (movingSketch) return true; // a kept sketch can be copied too
  if (selection.length === 0) return bodyCount === 1;
  return selection.every((s) => s.kind === "body" || s.kind === "face");
}
