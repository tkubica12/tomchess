import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Hint, PuzzleMoveResult, PuzzleOutcome, PuzzleView } from "../api/types";
import { setLanguage } from "../i18n";
import { HintBox, hintShapes } from "./HintBox";
import { puzzleReducer, startRun, type PuzzleRun } from "./model";
import { OutcomeFacts, PuzzleVerdict, usePuzzleHints } from "./PuzzleScreen";
import { usePuzzleRun } from "./usePuzzleRun";

const hint = (level: number, square: string | null = null): Hint => ({
  level,
  of: 2,
  motif: "attack_queen",
  text: level === 1 ? "Soupeřova dáma nestojí úplně bezpečně. Dokážeš ji napadnout?" : "Zamysli se nad svou věží na a1 – dokázala by ohrozit soupeřovu dámu?",
  square,
});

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

function Harness({ load, onReveal }: { load: (level: number) => Promise<Hint>; onReveal: () => void }) {
  const [hints, setHints] = useHints();
  return <HintBox hints={hints} onHint={(h) => setHints((list) => [...list, h])} load={load} onReveal={onReveal} cost="S nápovědou dostaneš méně XP." />;
}

const useHints = () => useState<Hint[]>([]);

const button = () => el.querySelector<HTMLButtonElement>(".hint-box__btn")!;

it("gives the idea first, then the piece, then offers the solution", async () => {
  const load = vi.fn(async (level: number) => hint(level, level === 2 ? "a1" : null));
  const onReveal = vi.fn();
  await act(async () => root.render(<Harness load={load} onReveal={onReveal} />));
  expect(el.querySelector(".hint")).toBeNull();
  expect(button().textContent).toBe("Nápověda");
  expect(el.textContent).toContain("S nápovědou dostaneš méně XP.");

  await act(async () => button().click());
  expect(load).toHaveBeenLastCalledWith(1);
  expect(el.querySelectorAll(".hint")).toHaveLength(1);
  expect(el.querySelector(".hint__label")!.textContent).toBe("Nápověda 1/2");
  expect(button().textContent).toBe("Další nápověda");
  expect(el.textContent).not.toContain("méně XP");

  await act(async () => button().click());
  expect(load).toHaveBeenLastCalledWith(2);
  expect(el.querySelectorAll(".hint")).toHaveLength(2);
  expect(button().textContent).toBe("Ukázat řešení");
  await act(async () => button().click());
  expect(onReveal).toHaveBeenCalledOnce();
  expect(load).toHaveBeenCalledTimes(2);
});

it("marks only the piece the second hint names", () => {
  expect(hintShapes([hint(1)])).toEqual([]);
  expect(hintShapes([hint(1), hint(2, "a1")])).toEqual([{ orig: "a1", brush: "hintHalo" }, { orig: "a1", brush: "hint" }]);
});

it("a failed request can be asked again", async () => {
  const load = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce(hint(1));
  await act(async () => root.render(<Harness load={load} onReveal={() => {}} />));
  await act(async () => button().click());
  expect(el.querySelector("[role=alert]")).not.toBeNull();
  await act(async () => button().click());
  expect(el.querySelector("[role=alert]")).toBeNull();
  expect(el.querySelectorAll(".hint")).toHaveLength(1);
});

const PUZZLE: PuzzleView = { id: "p", fen: "6k1/1p3ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", setup: "b7b6", color: "white", plies: 1, mode: "training", motif: null, rating: null, themes: null };
const SHOWN = { correct: false, done: true, reply: null, solution: ["d1d8"], outcome: null };

it("giving up on a puzzle holds the position until the solution arrives", () => {
  const waiting = puzzleReducer(startRun(PUZZLE), { type: "setupDone" });
  const asking = puzzleReducer(waiting, { type: "revealing" });
  // While the solution is on its way no move can start, and a failed request just hands the move back.
  expect(puzzleReducer(asking, { type: "send", uci: "d1d8" })).toBe(asking);
  expect(puzzleReducer(asking, { type: "revealFailed" })).toMatchObject({ phase: "await", pending: null });
  expect(puzzleReducer(asking, { type: "revealed", result: SHOWN })).toMatchObject({ phase: "failed", revealed: true, wrong: null, solution: ["d1d8"] });
  // A move being checked is not interrupted, and an answer nobody asked for is ignored.
  const checking = puzzleReducer(waiting, { type: "send", uci: "d1d8" });
  expect(puzzleReducer(checking, { type: "revealing" })).toBe(checking);
  expect(puzzleReducer(checking, { type: "revealed", result: SHOWN })).toBe(checking);
  expect(puzzleReducer(waiting, { type: "revealed", result: SHOWN })).toBe(waiting);
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

type Run = ReturnType<typeof usePuzzleRun>;

function RunHarness({ expose, send, onResult }: { expose: (run: Run) => void; send: () => Promise<PuzzleMoveResult>; onResult: () => void }) {
  expose(usePuzzleRun(PUZZLE, { setupMs: 0, replyMs: 0, send, onResult }));
  return null;
}

it("one request per position: a move waits while the solution is on its way, a failure hands the move back", async () => {
  let hook!: Run;
  const send = vi.fn(async () => SHOWN);
  const onResult = vi.fn();
  await act(async () => root.render(<RunHarness expose={(h) => (hook = h)} send={send} onResult={onResult} />));
  await act(async () => new Promise((r) => setTimeout(r, 5)));
  expect(hook.run?.phase).toBe("await");

  const first = deferred<PuzzleMoveResult>();
  const ask = vi.fn(() => first.promise);
  await act(async () => {
    void hook.reveal(ask);
    void hook.reveal(ask);
    void hook.move("d1d8");
  });
  expect(ask).toHaveBeenCalledOnce();
  expect(send).not.toHaveBeenCalled();
  await act(async () => first.reject(new Error("down")));
  expect(hook.run?.phase).toBe("await");
  expect(hook.error).not.toBeNull();
  expect(onResult).not.toHaveBeenCalled();

  await act(async () => void hook.reveal(async () => SHOWN));
  expect(hook.run).toMatchObject({ phase: "failed", revealed: true });
  expect(onResult).toHaveBeenCalledOnce();
});

function HintsHarness({ run, expose }: { run: PuzzleRun; expose: (h: ReturnType<typeof usePuzzleHints>) => void }) {
  expose(usePuzzleHints(run));
  return null;
}

it("a late hint stays with the move it was asked for", async () => {
  let hints!: ReturnType<typeof usePuzzleHints>;
  const expose = (h: ReturnType<typeof usePuzzleHints>) => (hints = h);
  const before = puzzleReducer(startRun(PUZZLE), { type: "setupDone" });
  await act(async () => root.render(<HintsHarness run={before} expose={expose} />));
  const lateSetter = hints[1];
  const after: PuzzleRun = { ...before, moves: ["d1d8"], line: ["d1d8"] };
  await act(async () => root.render(<HintsHarness run={after} expose={expose} />));
  await act(async () => hints[1]((list) => [...list, hint(1)]));
  await act(async () => lateSetter((list) => [...list, hint(2, "a1")]));
  expect(hints[0]).toEqual([hint(1)]);
  await act(async () => root.render(<HintsHarness run={before} expose={expose} />));
  expect(hints[0]).toEqual([hint(2, "a1")]);
});

it.each([
  ["cs", "Vyřešeno!", "Úlohu jsi už zkoušel, hodnocení se nemění."],
  ["en", "Solved!", "You've tried this puzzle before, so your rating doesn't change."],
] as const)("a repeat solved alone reads as plainly solved with one note about the rating (%s)", (lang, title, note) => {
  setLanguage(lang);
  const outcome = { solved: true, hinted: false, firstAttempt: false, ratingChange: null, puzzleRating: null, xp: null, rating: 1500, themes: [] } as unknown as PuzzleOutcome;
  const run = { ...startRun(PUZZLE), phase: "solved", outcome } as PuzzleRun;
  act(() => root.render(<><PuzzleVerdict run={run} solution={null} /><OutcomeFacts outcome={outcome} /></>));
  expect(el.querySelector(".rv-verdict__text")?.textContent).toBe(title);
  expect(el.querySelector(".rv-verdict__sub")).toBeNull();
  expect(el.textContent).not.toMatch(/nápověd|hint/i);
  expect(el.querySelectorAll(".solve__note")).toHaveLength(1);
  expect(el.querySelector(".solve__note")?.textContent).toBe(note);
});
