import type { Color, MoveRecord } from "../api/types";
import { play, position, sanOf, turnOf } from "../lib/chess";
import { samePosition, type Branch } from "./branch";

/** Shared request ceiling for replies, evaluations, grades and questions (review.py). */
export const MAX_BRANCH_MOVES = 1000;

/**
 * An alternative game played from the review: the game's position after ``anchorPly`` moves, then ``branch``.
 * The player keeps their colour; the bot answers for the other side while ``respond`` is on, otherwise the player
 * moves both sides. It lives on the client only (and in localStorage), never in the game or its statistics.
 */
export interface AltGame {
  anchorPly: number;
  branch: Branch;
  respond: boolean;
  /** Identity of this alternative game: the coach's grades belong to one. */
  serial: number;
}

/**
 * Where a line played from game position ``ply`` leaves the game: the moves that are still the game's own are skipped.
 * An empty ``moves`` means the line never leaves it (the player only replayed the game).
 */
export function leaveGame(gameUcis: readonly string[], ply: number, moves: readonly string[]): { ply: number; moves: string[] } {
  let k = 0;
  while (k < moves.length && gameUcis[ply + k] === moves[k]) k++;
  return { ply: ply + k, moves: moves.slice(k) };
}

/** The side that plays move ``index`` of a line starting in ``startFen``. */
export function moverAt(startFen: string, index: number): Color {
  const first = turnOf(startFen);
  return index % 2 === 0 ? first : first === "white" ? "black" : "white";
}

/**
 * The branch as the live coach reads a game: the player's colour is the player's, the other side's moves the bot's,
 * including a "what if the opponent played this" move the player made for it.
 */
export function branchRecords(startFen: string, branch: Pick<Branch, "moves" | "sans">, human: Color): MoveRecord[] {
  return branch.moves.map((uci, i) => ({
    uci,
    san: branch.sans[i] ?? uci,
    by: moverAt(startFen, i) === human ? "human" : "bot",
    clockMs: null,
    spentMs: null,
  }));
}

/**
 * Take back the player's last move and the bot's answers after it, as in a training game. Without the bot both sides
 * are the player's: one move. The board then shows the new end of the line.
 */
export function takeBack(branch: Branch, startFen: string, human: Color, respond: boolean): Branch {
  let n = branch.moves.length;
  if (n === 0) return branch;
  if (!respond) {
    n -= 1;
  } else {
    while (n > 0 && moverAt(startFen, n - 1) !== human) n--;
    if (n > 0) n--;
  }
  return { moves: branch.moves.slice(0, n), sans: branch.sans.slice(0, n), cursor: n };
}

export type AltOutcome = { kind: "mate"; winner: Color } | { kind: "stalemate" } | { kind: "material" } | { kind: "draw"; reason: string };

/** How the position ends the game, or null while it goes on. */
export function outcomeOf(fen: string, previous: string[] = [], gameOver?: string): AltOutcome | null {
  try {
    const pos = position(fen);
    if (pos.isCheckmate()) return { kind: "mate", winner: pos.turn === "white" ? "black" : "white" };
    if (pos.isStalemate()) return { kind: "stalemate" };
    if (pos.isInsufficientMaterial()) return { kind: "material" };
    if (pos.halfmoves >= 150) return { kind: "draw", reason: "seventyfive_moves" };
    // The server sees setup moves that may predate the first position in the review.
    if (gameOver) return { kind: "draw", reason: gameOver };
    if (pos.halfmoves >= 16 && previous.slice(-pos.halfmoves).filter((p) => samePosition(p, fen)).length >= 4) {
      return { kind: "draw", reason: "fivefold_repetition" };
    }
  } catch {
    // An unreadable position simply has no result.
  }
  return null;
}

/** SANs of a legal line from ``fen``; null when a move is not legal there. */
export function sansOf(fen: string, ucis: readonly string[]): string[] | null {
  const sans: string[] = [];
  let current = fen;
  try {
    for (const uci of ucis) {
      sans.push(sanOf(current, uci));
      current = play(current, [uci]);
    }
  } catch {
    return null;
  }
  return sans;
}

const storageKey = (gameId: string) => `tomchess.alt.${gameId}`;

interface Stored {
  v: 1;
  anchorPly: number;
  moves: string[];
  cursor: number;
  gameOver?: string;
  respond: boolean;
  serial: number;
}

/** The last alternative game of this game, so it can be continued until a new one starts. */
export function saveAlt(gameId: string, alt: AltGame | null): void {
  try {
    if (!alt || alt.branch.moves.length === 0) {
      window.localStorage.removeItem(storageKey(gameId));
      return;
    }
    const stored: Stored = {
      v: 1,
      anchorPly: alt.anchorPly,
      moves: alt.branch.moves,
      cursor: alt.branch.cursor,
      gameOver: alt.branch.gameOver,
      respond: alt.respond,
      serial: alt.serial,
    };
    window.localStorage.setItem(storageKey(gameId), JSON.stringify(stored));
  } catch {
    // Private mode or a full storage: the game simply isn't kept.
  }
}

/** The saved alternative game when it still fits this game's positions (``fens[i]`` after ``i`` moves). */
export function loadAlt(gameId: string, fens: readonly string[]): AltGame | null {
  let raw: unknown;
  try {
    raw = JSON.parse(window.localStorage.getItem(storageKey(gameId)) ?? "null");
  } catch {
    return null;
  }
  const s = raw as Partial<Stored> | null;
  if (!s || s.v !== 1 || !Number.isInteger(s.anchorPly) || !Array.isArray(s.moves) || s.moves.length === 0) return null;
  const anchorPly = s.anchorPly as number;
  const start = fens[anchorPly];
  if (!start || s.moves.length > MAX_BRANCH_MOVES || !s.moves.every((m) => typeof m === "string")) return null;
  const sans = sansOf(start, s.moves);
  if (!sans) return null;
  const cursor = Number.isInteger(s.cursor) ? Math.max(0, Math.min(s.moves.length, s.cursor as number)) : s.moves.length;
  return {
    anchorPly,
    branch: { moves: s.moves, sans, cursor, gameOver: typeof s.gameOver === "string" ? s.gameOver : undefined },
    respond: s.respond !== false,
    serial: typeof s.serial === "number" ? s.serial : 0,
  };
}

const COACH_KEY = "tomchess.altCoach";
const SEEN_KEY = "tomchess.altSeen";

/** Whether the player has played an alternative game before: until then the review says how to start one. */
export function altSeen(): boolean {
  try {
    return window.localStorage.getItem(SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

export function markAltSeen(): void {
  try {
    window.localStorage.setItem(SEEN_KEY, "1");
  } catch {
    // The hint simply shows again next time.
  }
}

/** The coach's comments switch for alternative games (grades always come); on unless switched off. */
export function loadCoachComments(): boolean {
  try {
    return window.localStorage.getItem(COACH_KEY) !== "0";
  } catch {
    return true;
  }
}

export function saveCoachComments(on: boolean): void {
  try {
    window.localStorage.setItem(COACH_KEY, on ? "1" : "0");
  } catch {
    // Kept for this visit only.
  }
}
