/** Wires the kept dimensions into the page: draws them with every mesh, opens their right-click menu and sends Keep and Release to the core. */
import type { Dimension, DimensionOverlay } from "./dimensions.ts";
import { drivingNotice, keptExtras, withKeepMenu, type KeptEntry } from "./keptdimview.ts";
import { openRowMenuItems } from "./rowmenu.ts";

export interface KeptDimDeps {
  overlay: DimensionOverlay;
  status: HTMLElement;
  /** Send a request that answers with the document state (the page then shows it). */
  request(kind: string, args: Record<string, unknown>): void;
  /** The current selection as the core takes it. */
  selection(): unknown;
  /** True while kept dimensions are not drawn (an open sketch has the view). */
  hidden(): boolean;
}

export function createKeptDims(d: KeptDimDeps) {
  function menu(keptId: number | null, e: MouseEvent) {
    const item = keptId === null
      ? { label: "Keep this dimension", title: "Hold this value: an edit that moves one of its faces moves the other too", run: () => d.request("kept_add", { selection: d.selection() }) }
      : { label: "Release this dimension", title: "Stop holding this value", run: () => d.request("kept_release", { id: keptId }) };
    openRowMenuItems(e.clientX, e.clientY, [item]);
  }

  /** Called with every mesh shown: draws the kept dimensions on it and says so when one moved another face. */
  function onKept(kept: KeptEntry[], driving: number[], preview: boolean) {
    d.overlay.setExtra(d.hidden() ? [] : keptExtras(kept, preview ? driving : [], menu)); // highlighted only while the change is being previewed
    const acting = kept.find((entry) => driving.includes(entry.id));
    if (preview && acting) d.status.textContent = drivingNotice(acting.value);
  }

  function decorateMeasured(dims: Dimension[]): Dimension[] {
    return withKeepMenu(dims, menu);
  }

  return { onKept, decorateMeasured };
}
