// @vitest-environment node
// Hover, focus and sticky touch hover only exist in a real browser, so this renders the app's CSS in Chromium.
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { chromium, type Browser, type Page } from "playwright-core";
// Vitest replaces CSS imports, even ?raw ones, with an empty string, so the browser reads the files itself.
const stylesheets = ["tokens", "base", "review"].map((name) =>
  decodeURIComponent(new URL(`../styles/${name}.css`, import.meta.url).pathname).replace(/^\/(?=[A-Za-z]:)/, ""));

const html = (theme: string) => `<!doctype html>
<html lang="cs" data-theme="${theme}"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body><section class="card"><div class="prose"><ul class="prose__lines">
<li><span class="vline">1. e4 e5</span><button type="button" class="btn btn--quiet prose__show" aria-pressed="false">Ukázat</button></li>
<li><span class="vline">1. d4 d5</span><button type="button" class="btn btn--quiet prose__show" aria-pressed="false">Ukázat</button></li>
</ul></div></section>
<script>
  for (const button of document.querySelectorAll(".prose__show"))
    button.addEventListener("click", () => {
      for (const other of document.querySelectorAll(".prose__show")) other.setAttribute("aria-pressed", String(other === button));
    });
</script></body></html>`;

async function open(page: Page, theme: string): Promise<void> {
  await page.setContent(html(theme));
  for (const path of stylesheets) await page.addStyleTag({ path });
  await page.addStyleTag({ content: "*, *::before, *::after { transition: none !important; animation: none !important; }" });
  const ink = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--card-ink").trim());
  expect(ink).toMatch(/^#[0-9a-f]{6}$/i);
}

interface Look {
  ratio: number;
  background: string;
  hover: boolean;
  focus: boolean;
  outline: string;
}

// Text contrast over the composited background, with any CSS colour syntax resolved by a canvas.
const look = (page: Page, nth: number): Promise<Look> =>
  page.locator(".prose__show").nth(nth).evaluate((el) => {
    const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const rgba = (css: string) => {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = css;
      ctx.fillRect(0, 0, 1, 1);
      return [...ctx.getImageData(0, 0, 1, 1).data];
    };
    const layers: number[][] = [];
    for (let node: Element | null = el; node; node = node.parentElement) {
      const layer = rgba(getComputedStyle(node).backgroundColor);
      layers.unshift(layer);
      if (layer[3] === 255) break;
    }
    const bg = layers.reduce((under, [r, g, b, a]) => [r, g, b].map((c, i) => c * (a / 255) + under[i] * (1 - a / 255)), [255, 255, 255]);
    const lum = (rgb: number[]) => {
      const [r, g, b] = rgb.map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4));
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [a, b] = [lum(rgba(getComputedStyle(el).color)), lum(bg)].sort((x, y) => y - x);
    return {
      ratio: (a + 0.05) / (b + 0.05),
      background: getComputedStyle(el).backgroundColor,
      hover: el.matches(":hover"),
      focus: el.matches(":focus-visible"),
      outline: getComputedStyle(el).outlineWidth,
    };
  });

describe.each(["light", "dark"])("active Show button in the %s theme", (theme) => {
  let browser: Browser;

  beforeAll(async () => {
    const executablePath = import.meta.env.CHROME_BIN as string | undefined;
    const windows = (globalThis as { process?: { platform?: string } }).process?.platform === "win32";
    browser = await chromium.launch(executablePath ? { executablePath } : { channel: windows ? "msedge" : "chrome" });
  }, 60_000);

  afterAll(async () => {
    await browser?.close();
  });

  test("keeps its colours while the mouse stays on it", async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await open(page, theme);
    await page.locator(".prose__show").nth(1).click();
    const hovered = await look(page, 1);
    await page.mouse.move(0, 0);
    const away = await look(page, 1);
    expect(hovered.hover).toBe(true);
    expect(hovered.ratio).toBeGreaterThanOrEqual(4.5);
    expect(hovered.background).toBe(away.background);
    await page.locator(".prose__show").nth(0).hover();
    expect((await look(page, 0)).ratio).toBeGreaterThanOrEqual(4.5);
  }, 60_000);

  test("keeps its colours and focus ring when chosen from the keyboard", async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await open(page, theme);
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await page.locator(".prose__show").nth(1).hover();
    const state = await look(page, 1);
    expect(state.focus).toBe(true);
    expect(state.outline).toBe("3px");
    expect(state.ratio).toBeGreaterThanOrEqual(4.5);
  }, 60_000);

  test("keeps its colours after a tap on a 360 px phone", async () => {
    const context = await browser.newContext({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true });
    const page = await context.newPage();
    await open(page, theme);
    const shows = page.locator(".prose__show");
    const rest = await look(page, 0);
    await shows.nth(1).tap();
    // Phones keep :hover on the tapped button; the emulator does not, so hover it explicitly.
    await shows.nth(1).hover();
    const tapped = await look(page, 1);
    expect(await shows.nth(1).getAttribute("aria-pressed")).toBe("true");
    expect(tapped.hover).toBe(true);
    expect(tapped.ratio).toBeGreaterThanOrEqual(4.5);
    await shows.nth(0).hover();
    expect((await look(page, 0)).background).toBe(rest.background);
    await context.close();
  }, 60_000);
});
