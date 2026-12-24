import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Hint, PuzzleView } from "../api/types";
import { setLanguage } from "../i18n";
import { HintBox, hintShapes } from "./HintBox";
import { puzzleReducer, startRun } from "./model";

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
  expect(hintShapes([hint(1), hint(2, "a1")])).toEqual([{ orig: "a1", brush: "hint" }]);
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

it("giving up on a puzzle ends it with the solution from the current move", () => {
  const puzzle: PuzzleView = { id: "p", fen: "6k1/1p3ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", setup: "b7b6", color: "white", plies: 1, mode: "training", motif: null, rating: null, themes: null };
  const waiting = puzzleReducer(startRun(puzzle), { type: "setupDone" });
  const shown = puzzleReducer(waiting, { type: "revealed", result: { correct: false, done: true, reply: null, solution: ["d1d8"], outcome: null } });
  expect(shown).toMatchObject({ phase: "failed", revealed: true, wrong: null, solution: ["d1d8"] });
  // Only while the player is to move: a move being checked is not interrupted.
  const checking = puzzleReducer(waiting, { type: "send", uci: "d1d8" });
  expect(puzzleReducer(checking, { type: "revealed", result: { correct: false, done: true, reply: null, solution: ["d1d8"], outcome: null } })).toBe(checking);
});
