import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { GameState, LiveComment } from "../api/types";
import { setLanguage } from "../i18n";
import { CoachCard, restoreBoardView } from "./CoachCard";
import { afterConfirm } from "./liveCoach";
import type { LiveCoach } from "./useLiveCoach";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const state = {
  startFen: START,
  moves: [
    { uci: "e2e4", san: "e4", by: "human" },
    { uci: "e7e5", san: "e5", by: "bot" },
    { uci: "f1c4", san: "Bc4", by: "human" },
  ],
} as unknown as GameState;
const plain = (html: string) => html.replace(/\u00a0/g, " ");

function card(comment: LiveComment, revealed = { hint: false, solution: false }) {
  const coach: LiveCoach = {
    enabled: true,
    toggling: false,
    thinking: null,
    comments: [{ ply: 2, uci: "f1c4", line: "e2e4 e7e5 f1c4", comment }],
    error: null,
    setEnabled: () => undefined,
    revealed,
    reveal: () => undefined,
  };
  return plain(renderToStaticMarkup(<CoachCard state={state} coach={coach} />));
}

const base = { ply: 2, uci: "f1c4", san: "Bc4", tier: "engine" as const };
const quick: LiveComment = { ...base, cls: "excellent", final: false, preliminary: true, pending: false, text: "Střelec míří na f7." };

describe("CoachCard grades", () => {
  afterEach(() => setLanguage("cs"));

  it("shows an estimate too close to call as a neutral “…” with no word and no text", () => {
    const html = card({ ...base, cls: "inaccuracy", final: false, preliminary: false, pending: true, text: "Hidden." });
    expect(html).toContain("live__grade--pending");
    expect(html).toContain("Hodnotím…");
    expect(html).not.toContain("Nepřesnost");
    expect(html).not.toContain("live__grade--inaccuracy");
    expect(html).not.toContain("Hidden.");
    setLanguage("en");
    expect(card({ ...base, cls: "inaccuracy", final: false, pending: true, text: "" })).toContain("Checking…");
  });

  it("marks a clear estimate as preliminary, and a failed confirmation keeps the mark", () => {
    const html = card(quick);
    expect(html).toContain("Výborný");
    expect(html).toContain("předběžně");
    expect(html).toContain("Střelec míří na f7.");
    expect(card(afterConfirm(quick, null))).toContain("předběžně");
    expect(card(afterConfirm(quick, { ...quick, unconfirmed: true }))).toContain("předběžně");
    const confirmed = card(afterConfirm(quick, { ...quick, cls: "good", final: true, preliminary: false }));
    expect(confirmed).toContain("Dobrý");
    expect(confirmed).not.toContain("předběžně");
    setLanguage("en");
    expect(card(quick)).toContain("preliminary");
  });

  it("writes the solution in words, with its moves in notation under them", () => {
    const comment: LiveComment = {
      ...base,
      cls: "miss",
      final: true,
      text: "",
      prompt: {
        question: "Vidíš, jak šlo dát mat?",
        hint: "Podívej se na pěšce na f7.",
        hintSquares: ["f7"],
        solution: { text: "Dáma vezme pěšce na f7 a je to mat.", line: "4. Dxf7#", moves: ["h5f7"], san: ["Qxf7#"], fen: START },
      },
    };
    expect(card(comment)).not.toContain("Dáma vezme pěšce");
    const html = card(comment, { hint: false, solution: true });
    expect(html).toContain("Dáma vezme pěšce na f7 a je to mat.");
    expect(html).toMatch(/live__line.*xf7#/);
  });

  it("keeps the prompt's buttons in the card's footer, outside the part that scrolls", () => {
    const comment: LiveComment = {
      ...base,
      cls: "miss",
      final: true,
      text: "",
      prompt: {
        question: "Vidíš, jak šlo dát mat?",
        hint: "Podívej se na pěšce na f7.",
        hintSquares: ["f7"],
        solution: { text: "Dáma vezme pěšce na f7 a je to mat.", line: "4. Dxf7#", moves: ["h5f7"], san: ["Qxf7#"], fen: START },
      },
    };
    const html = card(comment, { hint: true, solution: false });
    const foot = html.indexOf('class="live__foot');
    expect(foot).toBeGreaterThan(html.indexOf("Podívej se na pěšce na f7."));
    expect(html.slice(foot)).toContain("Ukázat řešení");
    expect(html.slice(0, foot)).not.toContain("<button");
    expect(html.slice(0, foot)).toContain("</ol></div>");
  });

  it("brings the grade under a phone's pinned board when the card fits, and the box just opened before all", () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const comment: LiveComment = {
      ...base,
      cls: "miss",
      final: true,
      text: "",
      prompt: {
        question: "Vidíš, jak šlo dát mat?",
        hint: "Podívej se na pěšce na f7.",
        hintSquares: ["f7"],
        solution: { text: "Dáma vezme pěšce na f7 a je to mat.", line: "4. Dxf7#", moves: ["h5f7"], san: ["Qxf7#"], fen: START },
      },
    };
    function Harness() {
      const [revealed, setRevealed] = useState({ hint: false, solution: false });
      const coach: LiveCoach = {
        enabled: true,
        toggling: false,
        thinking: null,
        comments: [{ ply: 2, uci: "f1c4", line: "e2e4 e7e5 f1c4", comment }],
        error: null,
        setEnabled: () => undefined,
        revealed,
        reveal: (part) => setRevealed((now) => ({ ...now, [part]: true })),
      };
      return <CoachCard state={state} coach={coach} view={{ after: false, shown: true, live: false, show: () => undefined, back: () => undefined }} />;
    }
    // The pinned board and status end at 410 px of an 844 px phone screen.
    const game = document.createElement("div");
    game.className = "game game--prompt";
    const status = document.createElement("p");
    status.className = "game__status";
    status.style.top = "380px";
    Object.defineProperty(status, "offsetHeight", { value: 30 });
    game.append(status);
    const el = document.createElement("div");
    game.append(el);
    document.body.append(game);
    const matchMedia = window.matchMedia;
    window.matchMedia = ((query: string) => ({ matches: query.includes("max-width: 900px"), media: query })) as unknown as typeof window.matchMedia;
    Object.defineProperty(window, "innerHeight", { value: 844, configurable: true });
    const scrollBy = vi.spyOn(window, "scrollBy").mockImplementation(() => undefined);
    let tops = { item: 300, box: 500, foot: 650 };
    const rect = vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const at = (top: number, bottom = top + 60) => ({ top, bottom }) as DOMRect;
      if (this.classList.contains("live__item--fresh")) return at(tops.item);
      if (this.classList.contains("live__reveal")) return at(tops.box);
      if (this.classList.contains("live__foot")) return at(tops.foot - 60, tops.foot);
      return at(0);
    });
    const root = createRoot(el);
    const press = (label: string) =>
      act(() => [...el.querySelectorAll("button")].find((button) => button.textContent === label)?.click());
    try {
      act(() => root.render(<Harness />));
      // The whole card fits under the pinned block: the grade comes right under it (410 + 8 px of room).
      press("Nápověda");
      expect(scrollBy).toHaveBeenLastCalledWith({ top: 300 - 418 });
      expect(document.activeElement?.classList.contains("live__reveal")).toBe(true);
      // A long card: its buttons come up to the screen's foot, unless that would hide the opened box.
      tops = { item: 100, box: 600, foot: 1000 };
      press("Ukázat řešení");
      expect(scrollBy).toHaveBeenLastCalledWith({ top: 1000 - 836 });
      expect(el.textContent).toContain("Dáma vezme pěšce na f7 a je to mat.");
    } finally {
      act(() => root.unmount());
      game.remove();
      rect.mockRestore();
      scrollBy.mockRestore();
      window.matchMedia = matchMedia;
      Object.defineProperty(window, "innerHeight", { value: 768, configurable: true });
      vi.unstubAllGlobals();
    }
  });

  it("puts a phone's board back in view when the prompt closes, and leaves a visible board alone", () => {
    const matchMedia = window.matchMedia;
    const scrollBy = vi.spyOn(window, "scrollBy").mockImplementation(() => undefined);
    const main = document.createElement("div");
    let top = -124;
    vi.spyOn(main, "getBoundingClientRect").mockImplementation(() => ({ top }) as DOMRect);
    try {
      window.matchMedia = ((query: string) => ({ matches: true, media: query })) as unknown as typeof window.matchMedia;
      restoreBoardView(main);
      expect(scrollBy).toHaveBeenLastCalledWith({ top: -124 - 8 });
      scrollBy.mockClear();
      top = 40;
      restoreBoardView(main);
      expect(scrollBy).not.toHaveBeenCalled();
      top = -124;
      window.matchMedia = ((query: string) => ({ matches: false, media: query })) as unknown as typeof window.matchMedia;
      restoreBoardView(main);
      expect(scrollBy).not.toHaveBeenCalled();
    } finally {
      scrollBy.mockRestore();
      window.matchMedia = matchMedia;
    }
  });
});
