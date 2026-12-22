import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { GameState, MoveClass, MoveRecord } from "../api/types";
import { figurine } from "../lib/chess";
import { CLASS_ICON, CLASS_MARK } from "../review/classes";

/** A human move the coach was asked about: its index, what was played there and every move up to it (the position). */
export interface CoachedMove {
  ply: number;
  uci: string;
  line: string;
}

/** A move already asked about; ``full: false`` when comments were off, so only its grade came back. */
export interface Asked extends CoachedMove {
  full?: boolean;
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

/** The newest human move that still needs a grade, or null. Older ungraded moves are skipped on purpose.
 * With ``full`` (comments on), a move graded while comments were off is asked again for its text. */
export function commentTarget(moves: Moves, handled: readonly Asked[], full = false): CoachedMove | null {
  const ply = latestHumanPly(moves);
  if (ply < 0) return null;
  const target = coachedAt(moves, ply);
  return handled.some((h) => h.line === target.line && (h.full !== false || !full)) ? null : target;
}

/** Drop entries whose move no longer stands (after a takeback). Returns the same array when nothing changed. */
export function keepPlayed<T extends CoachedMove>(entries: T[], moves: Moves): T[] {
  const kept = entries.filter((entry) => stillPlayed(moves, entry));
  return kept.length === entries.length ? entries : kept;
}

/** Grades come in every active training game, whatever the comment switch says; never in a rated game. */
export function gradesWanted(state: Pick<GameState, "mode" | "status"> | null): boolean {
  return state?.mode === "training" && state.status === "active";
}

/** The graded move that keeps its badge on the board: the newest one, while it is still the player's latest move. */
export function badgeTarget<T extends CoachedMove>(moves: Moves, comments: readonly T[]): T | null {
  const top = comments[0];
  return top && top.ply === latestHumanPly(moves) && stillPlayed(moves, top) ? top : null;
}

/**
 * A chess.com-style grade badge at the top-right corner of ``square``, drawn by chessground over the pieces
 * (its custom layer ignores the pointer). The square spans 0–100; the inks come from CSS (board.css).
 * It stays in the corner, clear of the square's centre where an arrow ends, and the rank numbers sit at
 * the foot of the edge squares, so neither hides under it.
 */
export function gradeBadge(square: Key, cls: MoveClass, tentative = false): DrawShape {
  const [cx, cy, r] = [78, 22, 20.5];
  const mark = CLASS_MARK[cls];
  const icon = CLASS_ICON[cls];
  let ink = "";
  if (mark) {
    ink = `<text class="grade-badge__mark" x="${cx}" y="${cy}" dy="0.35em" text-anchor="middle" font-size="${mark.length > 1 ? 25 : 29}">${mark}</text>`;
  } else if (icon) {
    // A touch bolder than in the text glyph: the badge is small on a phone.
    const look = icon.solid ? `class="grade-badge__solid"` : `class="grade-badge__icon" stroke-width="${(icon.weight ?? 2.6) + 0.4}"`;
    ink = `<svg x="${cx - 12}" y="${cy - 12}" width="24" height="24" viewBox="0 0 24 24" overflow="visible"><path ${look} d="${icon.d}"/></svg>`;
  }
  const tone = tentative ? " grade-badge--tentative" : "";
  return {
    orig: square,
    customSvg: {
      html:
        `<g class="grade-badge grade-badge--${cls}${tone}">` +
        `<circle class="grade-badge__shadow" cx="${cx}" cy="${cy + 2.5}" r="${r}"/>` +
        `<circle class="grade-badge__disc" cx="${cx}" cy="${cy}" r="${r}"/>${ink}</g>`,
    },
  };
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
