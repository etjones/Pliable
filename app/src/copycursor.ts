/** The pointer over the 3D view while Apply to: Copy is on: the system's own copy cursor, so each system draws the mark its users know
 *  (a green plus badge on a Mac, a small plus box on Windows). The style is written only when the state changes, so nothing else's cursor is disturbed. */
export const COPY_CURSOR = "copy";

export class CopyCursor {
  private on = false;
  private readonly el: { style: { cursor: string } };

  constructor(el: { style: { cursor: string } }) {
    this.el = el;
  }

  /** Show the copy cursor (`copy` true) or give the view its own cursor back. */
  set(copy: boolean) {
    if (copy === this.on) return;
    this.on = copy;
    this.el.style.cursor = copy ? COPY_CURSOR : "";
  }
}
