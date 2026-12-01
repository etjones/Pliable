import { expect, test, type Locator, type Page } from "@playwright/test";
import { clickFace, clickableFaces, dragFace, emptySpot, modelView, openApp } from "./app.ts";

type Spot = { x: number; y: number };
type Picker = { __pliableTest: { pickAt(x: number, y: number): { kind: string; id: number } | null } };

const closedLock = (page: Page): Locator => page.locator("svg g:has(> title:text-is('Kept dimension: click to release it'))");

/** One place on the canvas for every edge a click can reach now. */
async function edgeSpots(page: Page): Promise<Spot[]> {
  return page.evaluate(() => {
    const hook = (window as unknown as Picker).__pliableTest;
    const box = document.querySelector("#viewport canvas")!.getBoundingClientRect();
    const found = new Map<number, { x: number; y: number }>();
    for (let y = box.top + 4; y < box.bottom - 4; y += 6) {
      for (let x = box.left + 4; x < box.right - 4; x += 6) {
        if (document.elementFromPoint(x, y)?.tagName !== "CANVAS") continue;
        const picked = hook.pickAt(x, y);
        if (picked?.kind === "edge" && !found.has(picked.id)) found.set(picked.id, { x, y });
      }
    }
    return [...found.values()];
  });
}

async function press(page: Page, at: Spot): Promise<void> {
  await page.mouse.move(at.x, at.y);
  await page.mouse.click(at.x, at.y);
}

const OPEN = "Click to keep dimension";
const CLOSED = "Kept dimension: click to release it";

/** The middle of each lock with this tooltip that a press can reach (a toolbar or panel can lie over a dimension). */
async function lockSpots(page: Page, tip: string): Promise<Spot[]> {
  return page.evaluate((text) => {
    const out: { x: number; y: number }[] = [];
    for (const title of document.querySelectorAll("svg g > title")) {
      if (title.textContent !== text) continue;
      const box = title.parentElement!.getBoundingClientRect();
      const at = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
      if (title.parentElement!.contains(document.elementFromPoint(at.x, at.y))) out.push(at);
    }
    return out;
  }, tip);
}

async function pressLock(page: Page, tip: string): Promise<void> {
  await expect.poll(async () => (await lockSpots(page, tip)).length).toBeGreaterThan(0);
  await press(page, (await lockSpots(page, tip))[0]);
}

/** Select edges until `count` of them have been kept with their locks, and return where each was clicked. Only an edge whose lock can be pressed is kept. */
async function keepEdges(page: Page, count: number): Promise<Spot[]> {
  const kept: Spot[] = [];
  for (const at of await edgeSpots(page)) {
    await press(page, at);
    const offered = await expect.poll(async () => (await lockSpots(page, OPEN)).length, { timeout: 1000 }).toBe(1).then(() => true, () => false);
    if (!offered) continue;
    await pressLock(page, OPEN);
    await expect(closedLock(page)).toHaveCount(kept.push(at));
    if (kept.length === count) return kept;
  }
  throw new Error(`Only ${kept.length} of ${count} edges on the sample could be kept`);
}

const keepAnEdge = async (page: Page): Promise<Spot> => (await keepEdges(page, 1))[0];

async function clearSelection(page: Page): Promise<void> {
  await press(page, await emptySpot(page));
  await expect.poll(async () => (await modelView(page)).selection).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  // Without the browser's own save dialog (which a test cannot answer) the page saves by downloading.
  await page.addInitScript(() => delete (window as { showSaveFilePicker?: unknown }).showSaveFilePicker);
  await openApp(page);
});

test("a kept dimension stays on screen with a closed lock, and its lock releases it", async ({ page }) => {
  const edge = await keepAnEdge(page);
  await clearSelection(page);
  await expect(closedLock(page)).toHaveCount(1);
  await press(page, edge); // with nothing selected the tool strip can lie over the dimension, so it is released with its edge selected again
  await pressLock(page, CLOSED);
  await expect(closedLock(page)).toHaveCount(0);
  await expect.poll(async () => (await lockSpots(page, OPEN)).length).toBe(1);
});

test("a kept dimension is still there after the page is loaded again", async ({ page }) => {
  await keepAnEdge(page);
  await page.reload();
  await expect(page.locator("#status")).toContainText(/\d+ faces/);
  await expect(closedLock(page)).toHaveCount(1);
});

test("a saved project brings its kept dimension back when it is opened", async ({ page }) => {
  await keepAnEdge(page);
  await clearSelection(page);
  const download = page.waitForEvent("download");
  await page.locator("#menubtn").click();
  await page.locator("#saveproject").click();
  const saved = await (await download).path();
  if (!(await page.locator("#menupanel").isVisible())) await page.locator("#menubtn").click();
  await page.locator("#demo").selectOption("bracket");
  await expect(closedLock(page)).toHaveCount(0);
  await page.locator("#projectfile").setInputFiles(saved);
  await expect(closedLock(page)).toHaveCount(1);
});

test("pulling a face that a kept dimension measures is refused and leaves the model as it was", async ({ page }) => {
  test.setTimeout(120_000);
  await keepEdges(page, 4);
  await clearSelection(page);
  const before = (await modelView(page)).bounds;
  let refused = 0;
  for (const { id } of await clickableFaces(page)) {
    const face = (await clickableFaces(page)).find((f) => f.id === id);
    if (!face) continue;
    await clickFace(page, face);
    await page.getByRole("button", { name: "Got it" }).click({ timeout: 1000 }).catch(() => undefined);
    const now = (await clickableFaces(page)).find((f) => f.id === id);
    if (!now) continue;
    await dragFace(page, now, 50);
    const kept = await page.locator("#status").filter({ hasText: "is kept" }).isVisible({ timeout: 2000 }).catch(() => false);
    if (kept) {
      refused++;
      expect((await modelView(page)).bounds).toEqual(before);
      break;
    }
    if ((await modelView(page)).canUndo) await page.locator("#undo").click();
    await clearSelection(page);
  }
  expect(refused, "one pull was refused").toBe(1);
  await expect(closedLock(page)).toHaveCount(4);
});
