/** Kept dimensions in the 3D view: the lock mark on their value, the Keep and Release menu entries, and the notice when one moves another face. */
import type { Dimension } from "./dimensions.ts";
import { showNumber } from "./precision.ts";

/** A kept dimension as the core lists it in every mesh reply (`kept`). */
export interface KeptEntry {
  id: number;
  value: number;
  /** False when a face it measures is gone from the model. */
  intact: boolean;
  /** The two points to draw it between; absent when its first face is gone. */
  points?: number[][];
}

/** The measured dimensions that can be kept: the distance between two flat faces, and the length of a straight edge. */
const KEEPABLE = new Set(["face_distance", "edge_length"]);
const LOCK = "\u{1F512}";

export function keptText(value: number): string {
  return `${LOCK} ${showNumber(value)}`;
}

/** What the status line says while a kept dimension moves another face. */
export function drivingNotice(value: number): string {
  return `Distance kept at ${showNumber(value)}: the opposite face moves too`;
}

/** The drawn dimension of a kept entry (highlighted while it is the one acting), or null when it has nowhere to be drawn. */
export function keptDimension(entry: KeptEntry, driving: boolean, menu: (e: MouseEvent) => void): Dimension | null {
  if (!entry.points) return null;
  return { kind: "linear", text: keptText(entry.value), points: entry.points, editNote: "Kept dimension: right-click to release it", selected: driving, kept: entry.id, menu };
}

/** The measured dimensions with a right-click menu on the ones that can be kept; one already kept (`kept`: its id) shows the lock mark. */
export function withKeepMenu(measured: Dimension[], menu: (keptId: number | null, e: MouseEvent) => void): Dimension[] {
  return measured.map((d) => {
    if (!d.edit || !KEEPABLE.has(d.edit.kind)) return d;
    const keptId = d.kept ?? null;
    return { ...d, text: keptId === null ? d.text : `${LOCK} ${d.text}`, menu: (e: MouseEvent) => menu(keptId, e) };
  });
}

/** The kept dimensions to draw beside the measured ones: every entry that has a place. */
export function keptExtras(entries: KeptEntry[], driving: number[], menu: (id: number, e: MouseEvent) => void): Dimension[] {
  return entries.flatMap((entry) => {
    const dim = keptDimension(entry, driving.includes(entry.id), (e) => menu(entry.id, e));
    return dim ? [dim] : [];
  });
}
