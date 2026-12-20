import type { MoveRecord } from "../api/types";
import { figurine } from "../lib/chess";

/** A human move the coach was asked about: its index, what was played there and every move up to it (the position). */
export interface CoachedMove {
  ply: number;
  uci: string;
  line: string;
}

type Moves = Pick<MoveRecord, "uci" | "by">[];

/** Index of the newest move by the player, -1 when there is none. */
export function latestHumanPly(moves: Moves): number {
  for (let i = moves.length - 1; i >= 0; i--) if (moves[i].by === "human") return i;
  return -1;
}

/** The moves up to and including ``ply``: the same move after a different history is a different comment. */
export function lineThrough(moves: Moves, ply: number): string {
  return moves
    .slice(0, ply + 1)
    .map((m) => m.uci)
    .join(" ");
}

/** The move at ``ply`` as a comment key. */
export function coachedAt(moves: Moves, ply: number): CoachedMove {
  return { ply, uci: moves[ply].uci, line: lineThrough(moves, ply) };
}

/** Whether ``move`` still stands in the game (not taken back or replaced, and reached the same way). */
export function stillPlayed(moves: Moves, move: CoachedMove): boolean {
  const record = moves[move.ply];
  return Boolean(record && record.by === "human" && record.uci === move.uci && lineThrough(moves, move.ply) === move.line);
}

/** The newest human move that still needs a comment, or null. Older uncommented moves are skipped on purpose. */
export function commentTarget(moves: Moves, handled: readonly CoachedMove[]): CoachedMove | null {
  const ply = latestHumanPly(moves);
  if (ply < 0) return null;
  const target = coachedAt(moves, ply);
  return handled.some((h) => h.line === target.line) ? null : target;
}

/** Drop entries whose move no longer stands (after a takeback). Returns the same array when nothing changed. */
export function keepPlayed<T extends CoachedMove>(entries: T[], moves: Moves): T[] {
  const kept = entries.filter((entry) => stillPlayed(moves, entry));
  return kept.length === entries.length ? entries : kept;
}

/** A finished request is shown only while comments are on and its move still stands. */
export function acceptComment(moves: Moves, move: CoachedMove, enabled: boolean): boolean {
  return enabled && stillPlayed(moves, move);
}

/** "12. ♘f3" or "12… ♘f6": move number from the start position's counters plus the move's index. */
export function moveLabel(startFen: string, ply: number, san: string): string {
  const parts = startFen.split(" ");
  const blackFirst = parts[1] === "b";
  const fullmove = Number(parts[5]) || 1;
  const absolute = (fullmove - 1) * 2 + (blackFirst ? 1 : 0) + ply;
  const number = Math.floor(absolute / 2) + 1;
  return `${number}${absolute % 2 === 0 ? "." : "…"}\u00a0${figurine(san)}`;
}
