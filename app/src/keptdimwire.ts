/** Wires the kept dimensions into the page: draws them with every mesh and sends Keep and Release to the core when a lock is clicked. */
import type { Dimension, DimensionOverlay } from "./dimensions.ts";
import { keptDimension, withLocks, type KeptEntry } from "./keptdimview.ts";

export interface KeptDimDeps {
  overlay: DimensionOverlay;
  /** Send a request that answers with the document state (the page then shows it). */
  request(kind: string, args: Record<string, unknown>): void;
  /** The current selection as the core takes it. */
  selection(): unknown;
  /** True while kept dimensions are not drawn (an open sketch has the view). */
  hidden(): boolean;
}

export function createKeptDims(d: KeptDimDeps) {
  const keep = () => d.request("kept_add", { selection: d.selection() });
  const release = (id: number) => d.request("kept_release", { kept_id: id });

  /** Called with every mesh shown: draws the kept dimensions on it. */
  function onKept(kept: KeptEntry[]) {
    d.overlay.setExtra(d.hidden() ? [] : kept.map((entry) => keptDimension(entry, release)));
  }

  function decorateMeasured(dims: Dimension[]): Dimension[] {
    return withLocks(dims, keep, release);
  }

  return { onKept, decorateMeasured };
}
