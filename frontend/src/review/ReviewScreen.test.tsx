import { act } from "react";
import { createRoot } from "react-dom/client";
import { INITIAL_FEN } from "chessops/fen";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, api } from "../api/client";
import type { Color, KeyMoment, Variant } from "../api/types";
import type { BoardProps } from "../game/Board";
import { setLanguage } from "../i18n";
import { play, sanOf } from "../lib/chess";
import { ReviewScreen } from "./ReviewScreen";
import { MAX_BRANCH_MOVES } from "./altGame";

const afterE4 = play(INITIAL_FEN, ["e2e4"]);
const moves = [
  { uci: "e2e4", san: "e4", by: "bot", cls: "good" },
  {
    uci: "e7e5", san: "e5", by: "human", cls: "mistake",
    better: { id: "1-better", label: "Sicilian", fen: afterE4, moves: ["c7c5", "g1f3"], san: ["c5", "Nf3"] },
  },
];
const fixture = {
  status: "done",
  game: {
    id: "g1", status: "finished", startFen: INITIAL_FEN, moves, humanColor: "black", createdAt: 0,
    opponent: { id: "maia-800", label: "Maia" },
  },
  analysis: {
    moves, positions: [], keyMoments: [] as KeyMoment[], coach: { status: "done" },
    accuracy: { white: null, black: null }, counts: { white: {}, black: {} },
  },
};
let data: typeof fixture;
let el: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const board = () => el.querySelector("[data-fen]")?.getAttribute("data-fen");
const click = (selector: string) => act(async () => el.querySelector<HTMLButtonElement>(selector)!.click());
const key = (key: string) => act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key })); });
const advance = (ms = 500) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const mount = () => act(async () => root.render(<ReviewScreen gameId="g1" />));

async function ask(text: string) {
  const input = el.querySelector("textarea")!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(input, text);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(".rv-ask__send");
}

function answer(ply: number, moves: string[], ...variants: Variant[]) {
  return { question: "?", ply, moves, checked: null, answer: { text: "Test.", variants } };
}

vi.mock("./useReview", () => ({ useReview: () => ({ data }) }));
vi.mock("../app/context", () => ({ useApp: () => ({ ensureReady: async () => true }) }));
vi.mock("../game/Board", () => ({
  Board: ({ fen, onMove, dests, movableColor, shapes }: BoardProps) => (
    <div data-fen={fen} data-color={movableColor} data-arrow={`${shapes?.[0]?.orig}${shapes?.[0]?.dest}`}>
      {Array.from(dests ?? []).flatMap(([from, targets]) => targets.map((to) => (
        <button key={from + to} id={from + to} onClick={() => onMove?.(from, to)}>{from + to}</button>
      )))}
    </div>
  ),
}));

beforeEach(() => {
  data = structuredClone(fixture);
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    disconnect() {}
  });
  vi.spyOn(api, "branchComment").mockImplementation(async (_, { moves, at }) => ({
    ply: at, uci: moves[at], san: "", cls: "good", text: "", tier: "fast",
  }));
  vi.spyOn(api, "evaluate").mockResolvedValue({
    fen: "", turn: "white", eval: { cp: 0, mate: null, wdl: [500, 0, 500] }, lines: [], gameOver: null,
  });
  vi.spyOn(api, "branchReply").mockResolvedValue({ uci: "g1f3", san: "Nf3", fen: play(afterE4, ["c7c5", "g1f3"]), gameOver: null });
});

afterEach(() => {
  act(() => root.unmount());
  el.remove();
  window.localStorage.clear();
  setLanguage("cs");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each(["d2d4", "g1f3"])("playing %s after an opponent's suggested move returns to the point of divergence", async (uci) => {
  data.game.humanColor = "white";
  const alternative = play(afterE4, ["c7c5", uci, "e7e6"]);
  vi.mocked(api.branchReply).mockResolvedValue({ uci: "e7e6", san: "e6", fen: alternative, gameOver: null });
  await mount();
  expect(board()).toBe(play(afterE4, ["e7e5"]));
  await click(".rv-branch--better");
  expect(board()).toBe(play(afterE4, ["c7c5"]));
  await click(`#${uci}`);
  await advance();
  expect(board()).toBe(alternative);
  expect(api.branchReply).toHaveBeenCalledWith("g1", { ply: 1, moves: ["c7c5", uci] }, expect.any(AbortSignal));
  expect(el.querySelector(".review__altfrom")?.textContent).toMatch(/e4/);
  await click(".review__altback");
  expect(board()).toBe(afterE4);

  await click(".rmoves__cell:last-child");
  await click(".review__resume");
  expect(board()).toBe(alternative);
  key("Escape");
  expect(board()).toBe(afterE4);
});

it.each(["reply", "game_over_position", "evaluate"])("accepts an automatic draw from %s without losing takeback or return", async (source) => {
  const gameOver = "fivefold_repetition";
  if (source === "reply") {
    vi.mocked(api.branchReply).mockResolvedValue({ uci: "g1f3", san: "Nf3", fen: play(afterE4, ["c7c5", "g1f3"]), gameOver });
  } else if (source === "game_over_position") {
    vi.mocked(api.branchReply).mockRejectedValue(new ApiError(422, source, { gameOver }));
  } else {
    vi.mocked(api.evaluate).mockResolvedValue({
      fen: "", turn: "white", eval: { cp: 0, mate: null, wdl: [0, 1000, 0] }, lines: [], gameOver,
    });
  }
  await mount();
  key("ArrowLeft");
  await click("#c7c5");
  await advance(250);
  await advance();
  expect(el.querySelector(".rv-alt--over")?.textContent).toContain("Pětinásobné opakování");
  expect(el.querySelector("[data-color]")).toBeNull();
  expect(el.querySelector(".review__caption-think")).toBeNull();
  const end = board();
  key("ArrowLeft");
  expect(el.querySelector("[data-color]")).not.toBeNull();
  key("ArrowRight");
  expect(board()).toBe(end);
  await click(".review__altback");
  expect(board()).toBe(afterE4);
  await click(".review__resume");
  expect(el.querySelector(".rv-alt--over")).not.toBeNull();
  expect(api.branchReply).toHaveBeenCalledTimes(1);
  await click(".rv-alt__act");
  expect(board()).toBe(afterE4);
  expect(el.querySelector("#c7c5")).not.toBeNull();
});

it("offers recovery instead of waiting forever on not_bot_turn", async () => {
  vi.mocked(api.branchReply).mockRejectedValueOnce(new ApiError(409, "not_bot_turn"));
  await mount();
  key("ArrowLeft");
  await click("#c7c5");
  expect(el.querySelector(".rv-alt--failed")).not.toBeNull();
  expect(el.querySelector(".review__caption-think")).toBeNull();
  await click(".rv-alt__act");
  await advance();
  expect(board()).toBe(play(afterE4, ["c7c5", "g1f3"]));
  expect(el.querySelector(".rv-alt--turn")).not.toBeNull();
});

it("clears the previous outlook during a reply and on evaluation failure", async () => {
  await mount();
  key("ArrowLeft");
  await click("#c7c5");
  const outlook = () => el.querySelector(".position-facts summary span:nth-child(2) strong")?.textContent;
  await advance(250);
  expect(outlook()).toMatch(/50/);
  vi.mocked(api.evaluate).mockRejectedValueOnce(new ApiError(503, "engines_not_ready"));
  await advance(250);
  expect(outlook()).toBe("…");
  await advance();
  expect(outlook()).toBe("–");
  expect(el.querySelector(".live__grade .live__move")?.textContent).toContain("Tvůj tah:");
  expect(el.querySelector(".rv-summary")).toBeNull();
  expect(el.querySelector("#rv-list-title")?.textContent).toBe("Původní partie");
});

it("stops at the shared request ceiling, but still evaluates, grades, answers questions and takes back", async () => {
  // Different rook cycles (period 42) and a pawn pair every 35 moves keep the game live.
  data.game.startFen = "r6k/pppppppp/8/8/8/8/PPPPPPPP/R6K w - - 0 1";
  const moves: string[] = [];
  const files = "abcdefg";
  let r = 0;
  let p = 0;
  while (moves.length < MAX_BRANCH_MOVES) {
    if (moves.length % 70 === 68) {
      const file = files[p % 7];
      const rank = p < 7 ? 2 : 3;
      moves.push(`${file}${rank}${file}${rank + 1}`, `${file}${9 - rank}${file}${8 - rank}`);
      p++;
    } else {
      moves.push(`${files[r % 6]}1${files[(r + 1) % 6]}1`, `${files[r % 7]}8${files[(r + 1) % 7]}8`);
      r++;
    }
  }
  window.localStorage.setItem("tomchess.alt.g1", JSON.stringify({ v: 1, anchorPly: 0, moves, respond: true }));
  vi.spyOn(api, "ask").mockResolvedValue(answer(0, moves));
  await mount();
  await click(".review__resume");
  await advance();
  expect(el.querySelector(".rv-alt--over")?.textContent).toContain("Delší variantu");
  expect(el.querySelector("[data-color]")).toBeNull();
  expect(api.branchReply).not.toHaveBeenCalled();
  expect(api.branchComment).toHaveBeenCalledWith("g1", expect.objectContaining({ at: moves.length - 1, moves }), expect.any(AbortSignal));
  expect(api.evaluate).toHaveBeenCalledWith("g1", { ply: 0, moves }, expect.any(AbortSignal));
  await ask("Why?");
  expect(api.ask).toHaveBeenCalledWith("g1", { ply: 0, moves, question: "Why?" });
  await click(".rv-alt__act");
  expect(el.querySelector(".rv-alt--over")).toBeNull();
});

it.each(["black", "white"] as Color[])("lets %s play the recommended castle, with arrows only previewing it", async (side) => {
  const black = side === "black";
  const fen = `r3k2r/p7/8/8/8/8/P7/R3K2R ${black ? "b" : "w"} KQkq - 0 10`;
  const castle = black ? "e8g8" : "e1g1";
  const original = black ? "a7a6" : "a2a3";
  const reply = black ? "a2a3" : "a7a6";
  data.game.humanColor = side;
  data.game.startFen = fen;
  data.game.moves = data.analysis.moves = [{
    uci: original, san: sanOf(fen, original), cls: "mistake", by: "human",
    better: { id: "0-better", label: "Castle", fen, moves: [castle], san: ["O-O"] },
  }];
  const end = play(fen, [castle, reply]);
  vi.mocked(api.branchReply).mockResolvedValue({ uci: reply, san: black ? "a3" : "a6", fen: end, gameOver: null });
  await mount();
  await click(".rv-branch--better");
  expect(board()).toEqual(fen);
  expect(el.querySelector("[data-arrow]")?.getAttribute("data-arrow")).toBe(castle);
  expect(el.querySelector(".review__hint")?.textContent).toContain("O-O");
  expect(el.querySelector(".rv-move__title")?.textContent).toContain("Původní partie");
  expect(el.querySelector(".stamp")).toBeNull();
  key("ArrowRight");
  expect(board()).toBe(play(fen, [castle]));
  expect(api.branchReply).not.toHaveBeenCalled();
  key("ArrowLeft");
  await click(`#${castle}`);
  await advance();
  expect(board()).toBe(end);
  expect(api.branchReply).toHaveBeenCalledExactlyOnceWith("g1", { ply: 0, moves: [castle] }, expect.any(AbortSignal));
  await click(".review__altback");
  expect(board()).toBe(fen);
});

it.each(["ask-best", "ask-move"])("anchors each %s to its own prefix, not the question's tip or another answer", async (id) => {
  const line = ["c7c5", "g1f3"];
  const best = { id, label: "Best", fen: play(afterE4, ["c7c5"]), moves: ["d2d4"], san: ["d4"] };
  const longer = [...line, "d7d6"];
  const hypothetical = { ...best, fen: play(afterE4, longer) };
  const send = vi.spyOn(api, "ask")
    .mockResolvedValueOnce(answer(1, line, best))
    .mockResolvedValueOnce(answer(1, [...longer, "d2d4"], hypothetical))
    .mockResolvedValue(answer(1, []));
  await mount();
  await click(".rv-branch--better");
  await click("#c7c5");
  await advance();
  await ask("First?");
  await ask("Second?");
  await click(".rv-thread__item:first-child .prose__show");
  expect(board()).toBe(play(afterE4, ["c7c5", "d2d4"]));
  expect(el.querySelector("#d7d6")).not.toBeNull();
  await click(".rv-thread__item:nth-child(2) .prose__show");
  expect(board()).toBe(play(afterE4, [...longer, "d2d4"]));
  expect(el.querySelector(".rv-move, .rv-summary")).toBeNull();
  expect([...el.querySelectorAll(".rv-thread .prose__show")].map((b) => b.getAttribute("aria-pressed"))).toEqual(["false", "true"]);
  await ask("Follow-up?");
  expect(send).toHaveBeenLastCalledWith("g1", { ply: 1, moves: [...longer, "d2d4"], question: "Follow-up?" });
  await click(".rv-thread__item:first-child .prose__show");
  expect([...el.querySelectorAll(".rv-thread .prose__show")].map((b) => b.getAttribute("aria-pressed"))).toEqual(["true", "false"]);
  expect(board()).toBe(play(afterE4, ["c7c5", "d2d4"]));
  await click(".review__return");
  expect(board()).toBe(play(afterE4, line));
  await click(".rv-thread__item:first-child .prose__show");
  await click("#d7d6");
  expect(api.branchReply).toHaveBeenLastCalledWith("g1", { ply: 1, moves: ["c7c5", "d2d4", "d7d6"] }, expect.any(AbortSignal));
  await click(".review__altback");
  expect(board()).toBe(afterE4);
  await click(".rv-thread__at");
  expect(board()).toBe(play(afterE4, line));
});

it.each(["cs", "en"] as const)("shows the pin explanation just once in %s, never a line for the wrong side", async (lang) => {
  setLanguage(lang);
  const text = lang === "cs"
    ? "Černý pěšec d7 nesmí na d6 kvůli vazbě b5–e8."
    : "The black pawn on d7 cannot move to d6 because of the pin along b5–e8.";
  const wrong = { id: "ask-move", label: "d6", fen: afterE4, moves: ["d5d6"], san: ["d6"] };
  vi.spyOn(api, "ask").mockResolvedValue({
    ...answer(1, []), checked: { legal: false, text: "d6" }, answer: { text, variants: [wrong] },
  });
  await mount();
  await ask("d7–d6?");
  expect(el.querySelector(".rv-thread__a")?.textContent).toBe(text);
  expect(el.querySelector(".rv-thread .prose__show")).toBeNull();
});

it.each(["cs", "en"] as const)("keeps single-move practice inside the lines and reserves retry for a failed attempt in %s", async (lang) => {
  setLanguage(lang);
  const practice = lang === "cs" ? "Procvičit tah" : "Practise move";
  const retry = lang === "cs" ? "Zkusit znovu" : "Try again";
  vi.spyOn(api, "tryMove").mockResolvedValue({
    accepted: false, cls: "mistake", loss: 0.2, san: "e5", best: { uci: "c7c5", san: "c5" },
    line: { id: "try", label: "", fen: afterE4, moves: ["e7e5"], san: ["e5"] },
  });
  await mount();
  expect(el.querySelector(".rv-move button:not(.rv-branches *)")).toBeNull();
  expect(el.querySelector(".rv-branches")?.hasAttribute("open")).toBe(false);
  await click(".rv-branches summary");
  expect(el.querySelector(".rv-branches[open] .rv-branches__practice")?.textContent).toBe(practice);
  await click(".rv-branches__practice");
  expect(board()).toBe(afterE4);
  expect(el.querySelector("#rv-practice-title")?.textContent).toBe(practice);
  expect(el.querySelector(".hint-box__btn")).not.toBeNull();
  expect(el.querySelector(".rv-practice")?.textContent).not.toContain(retry);
  await click("#e7e5");
  expect(api.tryMove).toHaveBeenCalledWith("g1", { ply: 1, uci: "e7e5" });
  expect(el.querySelector(".rv-practice .btn--primary")?.textContent).toBe(retry);
  await click(".rv-practice .btn--primary");
  expect(board()).toBe(afterE4);
  expect(el.querySelector(".hint-box__btn")).not.toBeNull();
  await click(".rmoves__cell");
  expect(el.querySelector(".rv-branches__practice")).toBeNull();
});

it.each(["cs", "en"] as const)("offers the same practice action directly and after opening a key moment in %s", async (lang) => {
  setLanguage(lang);
  data.analysis.keyMoments = [{ ply: 1, kind: "practice", cls: "mistake" }];
  const practice = lang === "cs" ? "Procvičit tah" : "Practise move";
  await mount();
  expect(el.querySelector(".rv-moment__try")?.textContent).toBe(practice);
  await click(".rv-moment__open");
  expect(el.querySelector(".rv-practice .btn--primary")?.textContent).toBe(practice);
  await click(".rv-practice .btn--primary");
  expect(board()).toBe(afterE4);
  expect(el.querySelector(".hint-box__btn")).not.toBeNull();
  await click(".rv-practice__actions button");
  await click(".rv-moment__try");
  expect(board()).toBe(afterE4);
  expect(el.querySelector(".hint-box__btn")).not.toBeNull();
});

it("keeps the question pinned across practice and translates the coach's corrected lines", async () => {
  setLanguage("en");
  const v = { fen: afterE4, moves: ["c7c5"], san: ["c5"] };
  vi.spyOn(api, "ask").mockResolvedValue(answer(1, [],
    { ...v, id: "ask-line-1", label: "Ověřená varianta" },
    { ...v, id: "ask-take-2", label: "Kdyby soupeř bral" },
  ));
  await mount();
  await ask("Alternative?");
  await click(".rv-branches summary");
  await click(".rv-branches__practice");
  expect(el.querySelector(".rv-ask")).toBeNull();
  await click(".rv-practice__actions button:last-child");
  expect(el.querySelector(".rv-thread")?.textContent).toContain("Alternative?");
  expect([...el.querySelectorAll(".rv-thread .vline__label")].map((n) => n.textContent)).toEqual(["Verified line", "If your opponent captures"]);
  await click(".prose__show");
  expect(board()).toBe(afterE4);
  await click(".rv-thread__at");
  expect(board()).toBe(play(afterE4, ["e7e5"]));
});
