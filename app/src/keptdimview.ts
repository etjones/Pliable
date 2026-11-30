/** Kept dimensions in the 3D view: the lock beside a dimension that can be kept (open) or is kept (closed). */
import type { Dimension } from "./dimensions.ts";
import { showNumber } from "./precision.ts";

/** A kept dimension as the core lists it in every mesh reply (`kept`). */
export interface KeptEntry {
  id: number;
  value: number;
  /** False when a face it measures is gone from the model. */
  intact: boolean;
  /** The two points to draw it between. */
  points: number[][];
}

/** The measured dimensions that can be kept: the distance between two flat faces, and the length of a straight edge. */
const KEEPABLE = new Set(["face_distance", "edge_length"]);

/** The drawn dimension of a kept entry: its value with a closed lock that releases it. */
export function keptDimension(entry: KeptEntry, release: (id: number) => void): Dimension {
  return { kind: "linear", text: showNumber(entry.value), points: entry.points, kept: entry.id, lock: { closed: true, toggle: () => release(entry.id) } };
}

/** The measured dimensions with a lock on the ones that can be kept: open on one that is not kept, closed on one that is (`kept`: its id). */
export function withLocks(measured: Dimension[], keep: () => void, release: (id: number) => void): Dimension[] {
  return measured.map((d) => {
    if (!d.edit || !KEEPABLE.has(d.edit.kind)) return d;
    const keptId = d.kept ?? null;
    return { ...d, lock: keptId === null ? { closed: false, toggle: keep } : { closed: true, toggle: () => release(keptId) } };
  });
}
