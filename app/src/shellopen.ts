/** Project files the desktop shell hands to the page: one double-clicked in the file manager, or named when the program
 *  was started. The shell calls `__pliableOpenProject(name, data)` with the file's name and its bytes in base64. A file
 *  that arrives before the page has its first model waits for it (the start-up would otherwise load over it); one that
 *  arrived before this script ran is left by the shell in `__pliablePendingOpen`. */

export interface OpenWindow {
  __pliableOpenProject?: (name: string, data: string) => void;
  __pliablePendingOpen?: [string, string];
}

/** Let the shell open project files with `open`. Returns the function to call once the page has its first model: files
 *  are opened from then on, starting with the last one that arrived early. */
export function installShellOpen(w: OpenWindow, open: (name: string, data: string) => void): () => void {
  let ready = false;
  let early: [string, string] | null = w.__pliablePendingOpen ?? null;
  delete w.__pliablePendingOpen;
  w.__pliableOpenProject = (name, data) => {
    if (typeof name !== "string" || typeof data !== "string") return;
    if (ready) open(name, data);
    else early = [name, data];
  };
  return () => {
    ready = true;
    const file = early;
    early = null;
    if (file) open(...file);
  };
}
