import { describe, expect, it } from "vitest";
import type { PuzzleMoveResult, PuzzleView, TrainingState } from "../api/types";
import { daysUntil, nextDailyItem, planProgress, puzzleReducer, rushClock, rushRemaining, runFen, runLastMove, startRun, type PuzzleRun } from "./model";

const daily = (patch: Partial<TrainingState["daily"]> = {}): TrainingState["daily"] => ({
  drills: ["drill:a", "drill:b"],
  puzzles: ["p1", "p2"],
  motif: "missed_fork",
  done: [],
  complete: false,
  dailyPuzzle: null,
  dailyPuzzleDone: false,
  ...patch,
});

describe("daily plan", () => {
  it("offers drills before puzzles and skips finished items", () => {
    expect(nextDailyItem(daily())).toEqual({ kind: "drill", id: "drill:a" });
    expect(nextDailyItem(daily({ done: ["drill:a", "drill:b"] }))).toEqual({ kind: "puzzle", id: "p1" });
    expect(planProgress(daily({ done: ["drill:a", "p2", "elsewhere"] }))).toEqual({ done: 2, total: 4 });
  });

  it("skips the item just finished even when the server has not counted it yet", () => {
    expect(nextDailyItem(daily({ done: ["drill:a"] }), "drill:b")).toEqual({ kind: "puzzle", id: "p1" });
    expect(nextDailyItem(daily({ done: ["drill:a", "drill:b", "p1"] }), "p2")).toBeNull();
  });

  it("counts whole days to the next repetition", () => {
    const now = Date.UTC(2025, 0, 1, 12);
    expect(daysUntil(now + 3 * 86_400_000, now)).toBe(3);
    expect(daysUntil(now - 1000, now)).toBe(0);
  });
});

describe("rush clock", () => {
  it("follows the server clock, not the device clock", () => {
    // The device clock runs 5 s ahead of the server; 60 s remain on the server.
    const clock = rushClock({ serverNow: 100_000, endsAt: 160_000 }, 105_000);
    expect(rushRemaining(clock, 105_000)).toBe(60_000);
    expect(rushRemaining(clock, 135_000)).toBe(30_000);
    expect(rushRemaining(clock, 200_000)).toBe(0);
  });
});

const PUZZLE: PuzzleView = {
  id: "abc12",
  fen: "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
  setup: "e7e5",
  color: "white",
  plies: 2,
  mode: "training",
  motif: null,
  rating: null,
  themes: null,
};

const result = (patch: Partial<PuzzleMoveResult>): PuzzleMoveResult => ({
  correct: true,
  done: false,
  reply: null,
  solution: null,
  outcome: null,
  ...patch,
});

describe("puzzle run", () => {
  const ready = (): PuzzleRun => puzzleReducer(startRun(PUZZLE), { type: "setupDone" });

  it("plays the setup, then the player's moves and the replies", () => {
    let run = startRun(PUZZLE);
    expect(runFen(run)).toBe(PUZZLE.fen);
    run = puzzleReducer(run, { type: "setupDone" });
    expect(runLastMove(run)).toBe("e7e5");
    run = puzzleReducer(run, { type: "send", uci: "g1f3" });
    expect(run.phase).toBe("checking");
    expect(runLastMove(run)).toBe("g1f3");
    run = puzzleReducer(run, { type: "result", result: result({ reply: "b8c6" }) });
    expect(run.phase).toBe("reply");
    expect(run.moves).toEqual(["g1f3"]);
    run = puzzleReducer(run, { type: "replyDone" });
    expect(run.line).toEqual(["g1f3", "b8c6"]);
    expect(run.moves).toEqual(["g1f3"]);
    run = puzzleReducer(run, { type: "send", uci: "f1b5" });
    run = puzzleReducer(run, { type: "result", result: result({ done: true }) });
    expect(run.phase).toBe("solved");
    expect(runFen(run)).toBe("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3");
  });

  it("keeps the position before a wrong move and the solution from there", () => {
    let run = puzzleReducer(ready(), { type: "send", uci: "d2d4" });
    run = puzzleReducer(run, { type: "result", result: result({ correct: false, done: true, solution: ["g1f3", "b8c6", "f1b5"] }) });
    expect(run.phase).toBe("failed");
    expect(run.wrong).toBe("d2d4");
    expect(run.line).toEqual([]);
    expect(run.solution).toEqual(["g1f3", "b8c6", "f1b5"]);
  });

  it("takes a rejected move back and ignores moves while the server is asked", () => {
    let run = puzzleReducer(ready(), { type: "send", uci: "g1f3" });
    expect(puzzleReducer(run, { type: "send", uci: "d2d4" })).toBe(run);
    run = puzzleReducer(run, { type: "rejected" });
    expect(run.phase).toBe("await");
    expect(run.pending).toBeNull();
    expect(runFen(run)).toBe("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2");
  });
});
