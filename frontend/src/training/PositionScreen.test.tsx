import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { PositionLesson, PositionOfDay, PuzzleMoveResult, TrainingState } from "../api/types";
import type { BoardProps } from "../game/Board";
import { setLanguage } from "../i18n";
import { play } from "../lib/chess";
import { PositionScreen } from "./PositionScreen";
import { PositionCard } from "./TrainingScreen";

// A synthetic back-rank position: Black's king steps into the corner, the rook on a1 mates on a8.
const FEN = "6k1/5ppp/8/8/8/8/5PPP/R5K1 b - - 0 1";
const START = play(FEN, ["g8h8"]);

const POSITION: PositionOfDay = {
  day: "2026-05-04",
  puzzle: { id: "syn01", fen: FEN, setup: "g8h8", color: "white", plies: 1, mode: "daily", motif: null, rating: null, themes: null },
  prompt: { lead: "Soupeř právě táhl králem na h8.", ask: "Najdi nejlepší pokračování – první nápad nemusí být ten nejlepší." },
  done: false,
  result: null,
  attempt: null,
  prefix: [],
  category: null,
  weakness: null,
};

const material = { start: 0, end: 5, low: 0, high: 5, change: 5, temporary: false };
const LESSON = {
  v: 1,
  lang: "cs",
  kind: "best",
  headline: "Nejlepší je tah věží na a8, mat.",
  branches: [
    {
      role: "best", roles: ["best"], uci: "a1a8", san: "Ra8#", cls: "best", text: "Věž dá mat na osmé řadě.",
      line: { id: "potd-best", label: "", fen: START, moves: ["a1a8"], san: ["Ra8#"] },
      material, outcome: "mate", reason: "mate", settled: true, extended: 0,
    },
    {
      role: "attempt", roles: ["attempt", "tempting"], uci: "g1f1", san: "Kf1", cls: "mistake", text: "Po tahu králem mat zmizí.",
      line: { id: "potd-attempt", label: "", fen: START, moves: ["g1f1", "h8g8"], san: ["Kf1", "Kg8"] },
      material: { ...material, end: 0, change: 0 }, outcome: "equal", reason: "settled", settled: true, extended: 0,
    },
  ],
  alternatives: [],
  tip: "Když soupeřův král nemá kam uhnout, hledej šach na poslední řadě.",
  polished: false,
  category: "sacrifice",
  weakness: null,
  result: "failed",
  attempt: "g1f1",
  prefix: [],
  tempting: { uci: "g1f1", san: "Kf1" },
} as unknown as PositionLesson;

const MISS: PuzzleMoveResult = {
  correct: false,
  done: true,
  reply: null,
  solution: ["a1a8"],
  outcome: { solved: false, firstAttempt: true, ratingChange: -8, puzzleRating: null, xp: null, rating: 1250, themes: ["backRankMate"] },
};

let el: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
const text = () => el.textContent ?? "";
const board = () => el.querySelector("[data-fen]")?.getAttribute("data-fen");
const advance = (ms = 800) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const button = (label: string) => Array.from(el.querySelectorAll("button")).find((b) => b.textContent?.trim() === label)!;
const click = (target: Element) => act(async () => { (target as HTMLElement).click(); });

vi.mock("../app/context", () => ({ useApp: () => ({ ensureReady: async () => true }) }));
vi.mock("./common", async (load) => ({ ...(await load<typeof import("./common")>()), useTrainingHeartbeat: () => {} }));
vi.mock("../game/Board", () => ({
  Board: ({ fen, onMove, dests, lastMove }: BoardProps) => (
    <div data-fen={fen} data-last={lastMove?.join("")}>
      {Array.from(dests ?? []).flatMap(([from, targets]) => targets.map((to) => (
        <button key={from + to} id={`sq-${from}${to}`} onClick={() => onMove?.(from, to)}>{from + to}</button>
      )))}
    </div>
  ),
}));

beforeEach(() => {
  el = document.body.appendChild(document.createElement("div"));
  root = createRoot(el);
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    disconnect() {}
  });
  vi.spyOn(api, "positionExplain").mockResolvedValue(LESSON);
});

afterEach(() => {
  act(() => root.unmount());
  el.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
  setLanguage("cs");
});

it("asks without revealing the theme, then teaches the solution against the tempting move", async () => {
  vi.spyOn(api, "position").mockResolvedValue(POSITION);
  const move = vi.spyOn(api, "puzzleMove").mockResolvedValue(MISS);
  await act(async () => root.render(<PositionScreen />));
  expect(text()).toContain("Soupeř právě táhl králem na h8.");
  expect(text()).not.toContain("Téma");
  expect(api.positionExplain).not.toHaveBeenCalled();

  await advance();
  expect(board()).toBe(START);
  await click(el.querySelector("#sq-g1f1")!);
  await advance();
  expect(move).toHaveBeenCalledWith("syn01", { moves: [], uci: "g1f1", mode: "daily" });
  expect(api.positionExplain).toHaveBeenCalledTimes(1);
  expect(text()).toContain("Téma: oběť");
  expect(text()).toContain("Nejlepší je tah věží na a8, mat.");
  expect(text()).toContain("Lákavý první nápad:");
  expect(text()).not.toContain("%");
  expect(text()).toContain("Když soupeřův král nemá kam uhnout");
  expect(button("Zkusit jinak")).toBeTruthy();
  expect(button("Zeptat se trenéra")).toBeTruthy();
});

// Two player moves: the rook to the seventh rank is right, the king move after Black's reply is the miss.
const LATE_PREFIX = ["a1a7", "h7h6"];
const LATE_FEN = play(START, LATE_PREFIX);
const LATE_REST = ["a7a8", "h8h7", "a8a1"];
const LATE_LESSON = {
  ...LESSON,
  headline: "První tah máš správně. Pak je nejlepší šach věží na a8.",
  branches: [
    { ...LESSON.branches[0], uci: "a7a8", san: "Ra8+", line: { id: "potd-best", label: "", fen: LATE_FEN, moves: LATE_REST, san: ["Ra8+", "Kh7", "Ra1"] } },
    { ...LESSON.branches[1], roles: ["attempt"], line: { id: "potd-attempt", label: "", fen: LATE_FEN, moves: ["g1f1", "h8g8"], san: ["Kf1", "Kg8"] } },
  ],
  prefix: LATE_PREFIX,
  tempting: null,
} as PositionLesson;
const last = () => el.querySelector("[data-fen]")?.getAttribute("data-last");

it("keeps the stepped solution after a good start when the lesson arrives later", async () => {
  vi.spyOn(api, "position").mockResolvedValue({ ...POSITION, puzzle: { ...POSITION.puzzle, plies: 2 } });
  vi.spyOn(api, "puzzleMove")
    .mockResolvedValueOnce({ correct: true, done: false, reply: "h7h6", solution: null, outcome: null })
    .mockResolvedValueOnce({ ...MISS, solution: LATE_REST });
  let deliver: (lesson: PositionLesson) => void = () => {};
  vi.mocked(api.positionExplain).mockReturnValue(new Promise((resolve) => (deliver = resolve)));
  await act(async () => root.render(<PositionScreen />));
  await advance();
  await click(el.querySelector("#sq-a1a7")!);
  await advance(1500);
  expect(board()).toBe(LATE_FEN);
  await click(el.querySelector("#sq-g1f1")!);
  await advance();

  // The lesson is still on its way: the solution starts where the miss was, after Black's reply.
  expect(board()).toBe(LATE_FEN);
  expect(last()).toBe("h7h6");
  await click(el.querySelector('[aria-label="Tah dopředu"]')!);
  await click(el.querySelector('[aria-label="Tah dopředu"]')!);
  const stepped = play(LATE_FEN, LATE_REST.slice(0, 2));
  expect(board()).toBe(stepped);

  await act(async () => deliver(LATE_LESSON));
  expect(text()).toContain("První tah máš správně.");
  expect(board()).toBe(stepped);
  expect(last()).toBe("h8h7");
  await click(el.querySelector('[aria-label="Na začátek"]')!);
  expect(board()).toBe(LATE_FEN);
  expect(last()).toBe("h7h6");
});

it("reopens a position missed after a good start where the miss was, in English", async () => {
  setLanguage("en");
  vi.spyOn(api, "position").mockResolvedValue({ ...POSITION, done: true, result: "failed", attempt: "g1f1", prefix: LATE_PREFIX });
  let deliver: (lesson: PositionLesson) => void = () => {};
  vi.mocked(api.positionExplain).mockReturnValue(new Promise((resolve) => (deliver = resolve)));
  await act(async () => root.render(<PositionScreen />));
  await advance();
  expect(board()).toBe(LATE_FEN);
  expect(last()).toBe("h7h6");
  await act(async () => deliver({ ...LATE_LESSON, lang: "en", headline: "Your first move was right. Then the best move is a check with the rook on a8." }));
  expect(text()).toContain("Your first move was right.");
  expect(board()).toBe(LATE_FEN);
  expect(last()).toBe("h7h6");
});

it("opens a finished position on its lesson and plays it differently against the opponent, in English", async () => {
  setLanguage("en");
  vi.spyOn(api, "position").mockResolvedValue({ ...POSITION, done: true, result: "solved", category: "sacrifice" });
  const move = vi.spyOn(api, "puzzleMove");
  const reply = vi.spyOn(api, "positionReply").mockResolvedValue({ uci: "h8g8", san: "Kg8", fen: play(START, ["g1f1", "h8g8"]), gameOver: null });
  await act(async () => root.render(<PositionScreen />));
  await advance();
  expect(move).not.toHaveBeenCalled();
  expect(text()).toContain("Solved");
  expect(text()).toContain("Theme: sacrifice");

  await click(button("Try differently"));
  expect(board()).toBe(START);
  await click(el.querySelector("#sq-g1f1")!);
  await advance(1000);
  expect(reply).toHaveBeenCalledWith(["g1f1"], expect.anything());
  expect(board()).toBe(play(START, ["g1f1", "h8g8"]));
  expect(text()).toContain("doesn't count towards your rating");

  await click(button("Take back"));
  expect(board()).toBe(START);
  expect(button("Back to the lesson")).toBeUndefined();
  await click(button("Lesson"));
  expect(text()).toContain("Nejlepší je tah věží na a8, mat.");
});

it("asks the coach about the position of the day", async () => {
  vi.spyOn(api, "position").mockResolvedValue({ ...POSITION, done: true, result: "failed", attempt: "g1f1", category: "sacrifice" });
  const ask = vi.spyOn(api, "positionAsk").mockResolvedValue({
    question: "?", ply: 0, moves: [], checked: null, answer: { text: "Věž na a8 dává mat.", variants: [] },
  } as never);
  await act(async () => root.render(<PositionScreen />));
  await advance();
  await click(button("Zeptat se trenéra"));
  const input = el.querySelector("textarea")!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(input, "Proč ne král?");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(el.querySelector(".rv-ask__send")!);
  expect(ask).toHaveBeenCalledWith([], "Proč ne král?");
  expect(text()).toContain("Věž na a8 dává mat.");
  // The next question is about the same position: no second label above the input, and the way out follows the coach.
  expect(el.querySelector(".rv-ask__at")).toBeNull();
  const back = [...el.querySelectorAll("a")].find((a) => a.textContent === "Zpět na trénink")!;
  expect(el.querySelector(".rv-ask")!.compareDocumentPosition(back) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

function training(daily: Partial<TrainingState["daily"]>): TrainingState {
  return {
    daily: { day: "2026-05-04", drills: [], puzzles: [], motif: null, done: [], complete: false, dailyPuzzle: "syn01", dailyPuzzleDone: false, position: null, ...daily },
  } as unknown as TrainingState;
}

it("shows the position card before and after it is played", async () => {
  await act(async () => root.render(<PositionCard data={training({})} />));
  expect(text()).toContain("Pozice dne");
  expect(text()).toContain("2–5 minut");
  expect(el.querySelector("a")?.getAttribute("href")).toBe("/trenink/pozice");

  setLanguage("en");
  await act(async () => root.render(<PositionCard data={training({ dailyPuzzleDone: true, position: { category: "quiet", weakness: null, result: "solved" } })} />));
  expect(text()).toContain("Position of the day");
  expect(text()).toContain("Today's theme: quiet move");
  expect(text()).toContain("See the lesson");
});
