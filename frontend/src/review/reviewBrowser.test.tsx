// @vitest-environment node
// Pointer states and touch scrolling need the app's actual CSS in a real browser.
import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { chromium, type Browser, type Page } from "playwright-core";
import { ReviewMoveList } from "./ReviewMoveList";

// Vitest replaces CSS imports, even ?raw ones, with an empty string, so the browser reads the files itself.
const stylesheets = ["tokens", "base", "review"].map((name) =>
  decodeURIComponent(new URL(`../styles/${name}.css`, import.meta.url).pathname).replace(/^\/(?=[A-Za-z]:)/, ""));

let browser: Browser;
const phone = { viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true };

beforeAll(async () => {
  const executablePath = import.meta.env.CHROME_BIN as string | undefined;
  const windows = (globalThis as { process?: { platform?: string } }).process?.platform === "win32";
  browser = await chromium.launch(executablePath ? { executablePath } : { channel: windows ? "msedge" : "chrome" });
}, 60_000);

afterAll(async () => {
  await browser?.close();
}, 60_000);

async function render(page: Page, theme: string, content: string) {
  await page.setContent(`<!doctype html>
<html lang="cs" data-theme="${theme}"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body>${content}</body></html>`);
  for (const path of stylesheets) await page.addStyleTag({ path });
}

test("a swipe on the phone move list scrolls the page both ways, including back from the bottom", async () => {
  const page = await browser.newPage(phone);
  const sans = Array.from({ length: 40 }, (_, i) => ["Nf3", "Nf6", "Ng1", "Ng8"][i % 4]);
  await render(page, "light", renderToStaticMarkup(
    <section className="card rv-list">
      <ReviewMoveList sans={sans} classes={sans.map(() => null)} startPly={0} firstMoveNumber={1} current={0} onSelect={() => undefined} />
    </section>,
  ));
  const cdp = await page.context().newCDPSession(page);
  const swipe = async (selector: string, dy: number) => {
    const { x, y } = await page.locator(selector).evaluate((el) => {
      const box = el.getBoundingClientRect();
      return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    for (let i = 1; i <= 6; i++) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y + dy * i / 6 }] });
    }
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  };
  const bottom = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
  expect(bottom).toBeGreaterThan(0);
  await swipe(".rmoves__row:nth-child(10) .rmoves__no", -240);
  await expect.poll(() => page.evaluate(() => scrollY), { timeout: 3_000 }).toBe(bottom);
  await swipe(".rmoves__row:nth-child(12) button:first-of-type .san", 240);
  await expect.poll(() => page.evaluate(() => scrollY), { timeout: 3_000 }).toBe(0);
  await page.close();
}, 60_000);

const lines = `<section class="card"><div class="prose"><ul class="prose__lines">
<li><span class="vline">1. e4 e5</span><button type="button" class="btn btn--quiet prose__show" aria-pressed="false">Ukázat</button></li>
<li><span class="vline">1. d4 d5</span><button type="button" class="btn btn--quiet prose__show" aria-pressed="false">Ukázat</button></li>
</ul></div></section>`;

interface Look {
  ratio: number;
  color: string;
  background: string;
  hover: boolean;
  focus: boolean;
  outline: string;
}

function observeButtons() {
  const buttons = document.querySelectorAll<HTMLButtonElement>(".prose__show");
  const target = buttons[1];
  const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
  const rgba = (css: string) => {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    return [...ctx.getImageData(0, 0, 1, 1).data];
  };
  const look = (nth: number): Look => {
    const el = buttons[nth];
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
      color: getComputedStyle(el).color,
      background: getComputedStyle(el).backgroundColor,
      hover: el.matches(":hover"),
      focus: el.matches(":focus-visible"),
      outline: getComputedStyle(el).outlineWidth,
    };
  };

  let frames: Promise<Look[]>;
  target.addEventListener("click", () => {
    target.setAttribute("aria-pressed", String(target.getAttribute("aria-pressed") !== "true"));
    frames = new Promise<Look[]>((resolve) => {
      // Sample synchronously before the first paint, then at every frame through two idle frames.
      const samples = [look(1)];
      let idle = 0;
      const sample = () => {
        samples.push(look(1));
        idle = target.getAnimations().length ? 0 : idle + 1;
        if (idle < 2) requestAnimationFrame(sample);
        else resolve(samples);
      };
      requestAnimationFrame(sample);
    });
  });
  return { look, frames: () => frames };
}

async function open(page: Page, theme: string, input: "mouse" | "keyboard" | "touch") {
  await render(page, theme, lines);
  const ink = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--card-ink").trim());
  expect(ink).toMatch(/^#[0-9a-f]{6}$/i);
  const button = page.locator(".prose__show").nth(1);
  if (input !== "touch") await button.hover();
  // Let stylesheet loading and the initial hover finish before measuring the press.
  await page.evaluate(async () => {
    await Promise.all(document.getAnimations().map((animation) => animation.finished));
  });
  const probe = await page.evaluateHandle(observeButtons);
  const look = (nth: number) => probe.evaluate((p, index) => p.look(index), nth);
  const toggle = async (pressed: boolean) => {
    if (input === "keyboard") await page.keyboard.press("Enter");
    else if (input === "touch") {
      await button.tap();
      await button.hover(); // Reproduce sticky hover even when the emulator drops it after a tap.
    } else await button.click();
    expect(await button.getAttribute("aria-pressed")).toBe(String(pressed));
    const frames = await probe.evaluate((p) => p.frames());
    if (input !== "touch") expect(frames.every((frame) => frame.hover)).toBe(true);
    if (input === "keyboard") expect(frames.every((frame) => frame.focus && frame.outline === "3px")).toBe(true);
    const ratios = frames.map((frame) => frame.ratio);
    const trace = ratios.map((r) => r.toFixed(2)).join(", ");
    expect.soft(Math.min(...ratios), `aria-pressed=${pressed}, contrast by frame: ${trace}`).toBeGreaterThanOrEqual(4.5);
    const state = await look(1);
    expect(state.hover).toBe(true);
    expect(state.ratio).toBeGreaterThanOrEqual(4.5);
    return state;
  };
  return { look, toggle };
}

describe.each(["light", "dark"])("active Show button in the %s theme", (theme) => {
  test("keeps its colours while the mouse stays on it", async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const { look, toggle } = await open(page, theme, "mouse");
    const hovered = await toggle(true);
    await page.mouse.move(0, 0);
    const away = await look(1);
    expect(hovered.background).toBe(away.background);
    expect(hovered.color).toBe(away.color);
    await toggle(false);
    await page.locator(".prose__show").nth(0).hover();
    expect((await look(0)).ratio).toBeGreaterThanOrEqual(4.5);
    await page.close();
  }, 60_000);

  test("keeps its colours and focus ring when chosen from the keyboard", async () => {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const { toggle } = await open(page, theme, "keyboard");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await toggle(true);
    await toggle(false);
    await page.close();
  }, 60_000);

  test("keeps its colours after a tap on a 360 px phone", async () => {
    const context = await browser.newContext(phone);
    const page = await context.newPage();
    const { look, toggle } = await open(page, theme, "touch");
    const shows = page.locator(".prose__show");
    const rest = await look(0);
    await toggle(true);
    await toggle(false);
    await shows.nth(0).hover();
    expect((await look(0)).background).toBe(rest.background);
    await context.close();
  }, 60_000);
});
