import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { DrillExplainBranch, DrillExplanation } from "../api/types";
import { setLanguage } from "../i18n";
import { DrillExplain, explainBranch, lineBrush, type ExplainRole } from "./DrillExplain";

// A synthetic position: the best line wins back a pawn only on its 9th move, the try is the plan's later move.
const FEN = "7k/4b2p/3p2p1/2n5/P5b1/8/1P2PPPP/3R2K1 w - - 0 1";
const BEST = ["b2b4", "c5a4", "h2h3", "g4h5", "g1f1", "h8g8", "f1e1", "e7f6", "d1d6", "f6g7"];
const BEST_SAN = ["b4", "Nxa4", "h3", "Bh5", "Kf1", "Kg8", "Ke1", "Bf6", "Rxd6", "Bg7"];

const material = (start: number, end: number, low: number) => ({ start, end, low, high: start, change: end - start, temporary: end > low });

function branch(roles: ExplainRole[], moves: string[], san: string[], text: string, cls: DrillExplainBranch["cls"]): DrillExplainBranch {
  return {
    role: roles[0],
    roles,
    uci: moves[0],
    san: san[0],
    cls,
    text,
    line: { id: `drill-12-x-${roles[0]}`, label: "Pokračování", fen: FEN, moves, san },
    material: material(-1, -1, -2),
    outcome: "equal",
    reason: "settled",
    settled: true,
    extended: 0,
  };
}

const CS: DrillExplanation = {
  v: 1,
  lang: "cs",
  kind: "order",
  headline: "Správný nápad, ale ve špatném pořadí: nejdřív tah pěšcem na b4.",
  branches: [
    branch(["best"], BEST, BEST_SAN, "Táhneš pěšcem na b4 a napadáš soupeřova jezdce na c5.", "best"),
    branch(["attempt"], ["h2h3", "g4d7", "b2b4", "d7a4"], ["h3", "Bd7", "b4", "Bxa4"], "Tah pěšcem na h3 k plánu patří, ale až později.", "mistake"),
    branch(["played"], ["g1f1", "c5a4"], ["Kf1", "Nxa4"], "Po tahu z partie soupeř bere jezdcem tvého pěšce na a4.", "mistake"),
  ],
  alternatives: [],
  tip: "Na pořadí tahů záleží.",
  polished: false,
};

let el: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  setLanguage("cs");
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
});

afterEach(() => {
  act(() => root.unmount());
  el.remove();
});

function Harness({ explanation, first }: { explanation: DrillExplanation; first: ExplainRole }) {
  const [role, setRole] = useState<ExplainRole>(first);
  const [index, setIndex] = useState(0);
  return (
    <DrillExplain
      explanation={explanation}
      role={role}
      onRole={(r) => {
        setRole(r);
        setIndex(0);
      }}
      index={index}
      onStep={setIndex}
    />
  );
}

// Czech text keeps one-letter prepositions with the next word (a no-break space).
const plain = (node: Element | null | undefined) => node?.textContent?.replace(/\u00a0/g, " ");
const tabs = () => [...el.querySelectorAll<HTMLButtonElement>(".explain__tabs .rv-branch")];
const labels = () => tabs().map(plain);
const pressed = () => plain(tabs().find((tab) => tab.getAttribute("aria-pressed") === "true"));
const text = () => el.querySelector(".explain__text")?.textContent;
const written = () => el.querySelectorAll(".explain .vline__move").length;

it("compares the best move, the try and the game move, each with its own text and whole line (cs)", async () => {
  await act(async () => root.render(<Harness explanation={CS} first="best" />));
  expect(el.querySelector(".explain__headline")?.textContent).toBe(CS.headline);
  expect(labels()).toEqual(["Nejlepší tah", "Tvůj pokus", "Tah z partie"]);
  expect(pressed()).toBe("Nejlepší tah");
  expect(text()).toBe(CS.branches[0].text);
  // The best line is longer than the usual ten written moves: all of it is written, nothing hidden behind "…".
  expect(written()).toBe(10);
  expect(el.querySelector(".explain .vline__more")).toBeNull();
  expect(el.querySelector(".explain__label")?.textContent).toBe("Příště");
  expect(el.querySelector(".explain__tip-text")?.textContent).toBe(CS.tip);

  await act(async () => tabs()[2].click());
  expect(pressed()).toBe("Tah z partie");
  expect(text()).toBe(CS.branches[2].text);
  expect(written()).toBe(2);
  expect(plain(el.querySelector(".explain .vline__label"))).toBe("Tah z partie");

  await act(async () => tabs()[1].click());
  expect(text()).toBe(CS.branches[1].text);
  expect(written()).toBe(4);
});

it("names merged moves and the tabs in English", async () => {
  setLanguage("en");
  const solved: DrillExplanation = {
    ...CS,
    lang: "en",
    kind: "best",
    headline: "Well done – that's the best move.",
    branches: [
      { ...CS.branches[0], role: "best", roles: ["best", "attempt"], text: "You move your pawn to b4, attacking the opponent's knight on c5." },
      { ...CS.branches[2], text: "After your game move your opponent takes your pawn on a4 with the knight." },
    ],
    tip: "Move order matters.",
  };
  await act(async () => root.render(<Harness explanation={solved} first="attempt" />));
  expect(labels()).toEqual(["Your try = best", "Game move"]);
  expect(pressed()).toBe("Your try = best");
  expect(text()).toBe(solved.branches[0].text);
  expect(el.querySelector(".explain__label")?.textContent).toBe("Next time");
  expect(plain(el.querySelector(".explain .vline__label"))).toBe("Best line");
});

it.each([
  { lang: "cs", solution: "Řešení", attempt: "Tvůj pokus", best: "Nejlepší tah", line: "Řešení úlohy" },
  { lang: "en", solution: "Solution", attempt: "Your try", best: "Best move", line: "Puzzle solution" },
] as const)("reserves best-move wording for verified lines ($lang)", async ({ lang, solution, attempt, best, line }) => {
  setLanguage(lang);
  const verified = { ...CS, lang, branches: CS.branches.slice(0, 2) };
  const unverified: DrillExplanation = {
    ...verified,
    kind: "reveal",
    headline: line,
    branches: verified.branches.map((b) => ({
      ...b, cls: null, outcome: null,
      line: { ...b.line, id: b.role === "best" ? "potd-solution" : "potd-attempt", label: b.role === "best" ? line : attempt },
    })),
  };
  await act(async () => root.render(<Harness explanation={unverified} first="best" />));
  expect(labels()).toEqual([solution, attempt]);
  expect(plain(el.querySelector(".vline__label"))).toBe(line);
  await act(async () => tabs()[1].click());
  expect(pressed()).toBe(attempt);
  expect(plain(el.querySelector(".vline__label"))).toBe(attempt);
  await act(async () => root.render(<Harness explanation={verified} first="best" />));
  expect(labels()).toEqual([best, attempt]);
});

it("a single compared move needs no tabs", async () => {
  const only: DrillExplanation = { ...CS, kind: "reveal", branches: [CS.branches[0]] };
  await act(async () => root.render(<Harness explanation={only} first="best" />));
  expect(tabs()).toHaveLength(0);
  expect(text()).toBe(CS.branches[0].text);
});

it("the board arrow and the tab share an ink per role", () => {
  expect(lineBrush(CS.branches[0])).toBe("best");
  expect(lineBrush(CS.branches[1])).toBe("blunder");
  expect(lineBrush({ ...CS.branches[1], cls: "good" })).toBe("line");
  expect(lineBrush(CS.branches[2])).toBe("mistake");
  expect(lineBrush({ ...CS.branches[1], role: "attempt", roles: ["attempt", "played"] })).toBe("blunder");
  // A try equal to the best move is found under either role.
  const merged = { ...CS, branches: [{ ...CS.branches[0], roles: ["best", "attempt"] as ExplainRole[] }, CS.branches[2]] };
  expect(explainBranch(merged, "attempt").uci).toBe("b2b4");
  expect(explainBranch(merged, "played").uci).toBe("g1f1");
});
