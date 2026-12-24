import type { PuzzleMoveResult, PuzzleOutcome, PuzzleView, RushState, TrainingState } from "../api/types";
import { play } from "../lib/chess";

// ------------------------------------------------------------------------------------------------ daily plan

export type PlanItem = { kind: "drill"; id: string } | { kind: "puzzle"; id: string };

type Daily = TrainingState["daily"];

/** The daily plan in order: repetition of own mistakes first, then puzzles on the new motif. */
export function planItems(daily: Daily): PlanItem[] {
  return [
    ...daily.drills.map((id): PlanItem => ({ kind: "drill", id })),
    ...daily.puzzles.map((id): PlanItem => ({ kind: "puzzle", id })),
  ];
}

export function planProgress(daily: Daily): { done: number; total: number } {
  const items = planItems(daily);
  const done = new Set(daily.done);
  return { done: items.filter((item) => done.has(item.id)).length, total: items.length };
}

/** First unfinished item of the plan; `skip` is the item just finished (its state may lag behind). */
export function nextDailyItem(daily: Daily, skip?: string): PlanItem | null {
  const done = new Set(daily.done);
  return planItems(daily).find((item) => !done.has(item.id) && item.id !== skip) ?? null;
}

export function inPlan(daily: Daily, id: string): boolean {
  return daily.drills.includes(id) || daily.puzzles.includes(id);
}

/** Whole days from `now` until `due` (a drill due later today counts as 0). */
export function daysUntil(due: number, now: number): number {
  return Math.max(0, Math.round((due - now) / 86_400_000));
}

export function xpShare(xp: number, levelXp: number, nextLevelXp: number): number {
  const span = nextLevelXp - levelXp;
  if (span <= 0) return 1;
  return Math.min(1, Math.max(0, (xp - levelXp) / span));
}

// ------------------------------------------------------------------------------------------------ rush clock

/** The server's clock as seen from this device: `offset` is added to the local clock. */
export interface RushClock {
  endsAt: number;
  offset: number;
}

export function rushClock(state: Pick<RushState, "endsAt" | "serverNow">, receivedAt: number): RushClock {
  return { endsAt: state.endsAt, offset: state.serverNow - receivedAt };
}

export function rushRemaining(clock: RushClock, now: number): number {
  return Math.max(0, clock.endsAt - (now + clock.offset));
}

// ------------------------------------------------------------------------------------------------ puzzle run

export type PuzzlePhase = "setup" | "await" | "checking" | "reply" | "solved" | "failed";

/**
 * One attempt at a puzzle. `line` holds every move played after the opponent's setup move
 * (the player's correct moves and the replies), which the server checks against the solution
 * together with the next move; `moves` only the player's correct moves.
 */
export interface PuzzleRun {
  puzzle: PuzzleView;
  phase: PuzzlePhase;
  line: string[];
  moves: string[];
  pending: string | null;
  reply: string | null;
  wrong: string | null;
  solution: string[];
  outcome: PuzzleOutcome | null;
  /** The player gave up and asked for the solution. */
  revealed: boolean;
}

export type PuzzleAction =
  | { type: "setupDone" }
  | { type: "send"; uci: string }
  | { type: "rejected" }
  | { type: "result"; result: PuzzleMoveResult }
  | { type: "replyDone" }
  | { type: "revealed"; result: PuzzleMoveResult }
  // Asking for the solution holds the position like a move being checked, so nothing else can start meanwhile.
  | { type: "revealing" }
  | { type: "revealFailed" };

export function startRun(puzzle: PuzzleView): PuzzleRun {
  return { puzzle, phase: "setup", line: [], moves: [], pending: null, reply: null, wrong: null, solution: [], outcome: null, revealed: false };
}

/** The run is waiting for the solution it asked for (``checking`` without a move of its own). */
export const isRevealing = (run: PuzzleRun): boolean => run.phase === "checking" && run.pending === null;

export function puzzleReducer(run: PuzzleRun, action: PuzzleAction): PuzzleRun {
  switch (action.type) {
    case "setupDone":
      return run.phase === "setup" ? { ...run, phase: "await" } : run;
    case "send":
      return run.phase === "await" ? { ...run, phase: "checking", pending: action.uci } : run;
    case "rejected":
      return run.phase === "checking" && run.pending ? { ...run, phase: "await", pending: null } : run;
    case "replyDone":
      return run.phase === "reply" && run.reply ? { ...run, phase: "await", line: [...run.line, run.reply], reply: null } : run;
    case "revealing":
      return run.phase === "await" ? { ...run, phase: "checking", pending: null } : run;
    case "revealFailed":
      return isRevealing(run) ? { ...run, phase: "await" } : run;
    case "revealed":
      return isRevealing(run)
        ? { ...run, phase: "failed", wrong: null, solution: action.result.solution ?? [], outcome: action.result.outcome, revealed: true }
        : run;
    case "result": {
      if (run.phase !== "checking" || !run.pending) return run;
      const { result } = action;
      const uci = run.pending;
      if (!result.correct) {
        return { ...run, phase: "failed", pending: null, wrong: uci, solution: result.solution ?? [], outcome: result.outcome };
      }
      const played = { ...run, pending: null, line: [...run.line, uci], moves: [...run.moves, uci] };
      if (result.done) return { ...played, phase: "solved", outcome: result.outcome };
      if (result.reply) return { ...played, phase: "reply", reply: result.reply };
      return { ...played, phase: "await" };
    }
  }
}

/** The position after the setup move: where the player starts solving. */
export function puzzleStart(puzzle: PuzzleView): string {
  return play(puzzle.fen, [puzzle.setup]);
}

/** The position the board shows during the run. A pending move is shown until the server answers. */
export function runFen(run: PuzzleRun): string {
  if (run.phase === "setup") return run.puzzle.fen;
  const extra = run.phase === "checking" && run.pending ? [run.pending] : [];
  return play(puzzleStart(run.puzzle), [...run.line, ...extra]);
}

export function runLastMove(run: PuzzleRun): string | undefined {
  if (run.phase === "setup") return undefined;
  if (run.phase === "checking" && run.pending) return run.pending;
  return run.line[run.line.length - 1] ?? run.puzzle.setup;
}

/** Which of the player's moves is being solved now, for "move 2 of 3". */
export function runStep(run: PuzzleRun): number {
  return Math.min(run.puzzle.plies, run.moves.length + 1);
}

export function isOver(run: PuzzleRun): boolean {
  return run.phase === "solved" || run.phase === "failed";
}
