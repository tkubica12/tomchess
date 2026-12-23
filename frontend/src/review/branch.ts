import { positionsAfter } from "../lib/chess";
import type { Anchor } from "./model";

/** A client-side line on the analysis board; ``cursor`` is how many of its moves are shown. */
export interface Branch {
  moves: string[];
  sans: string[];
  cursor: number;
  /** Server verdict for the tip, kept when browsing but not when rewriting the line. */
  gameOver?: string;
}

export const emptyBranch: Branch = { moves: [], sans: [], cursor: 0 };

/** Play a move at the cursor: follow the existing line when it matches, otherwise cut it there. */
export function branchPlay(branch: Branch, uci: string, san: string): Branch {
  if (branch.moves[branch.cursor] === uci) return { ...branch, cursor: branch.cursor + 1 };
  return {
    moves: [...branch.moves.slice(0, branch.cursor), uci],
    sans: [...branch.sans.slice(0, branch.cursor), san],
    cursor: branch.cursor + 1,
  };
}

export function branchSeek(branch: Branch, cursor: number): Branch {
  const next = Math.min(branch.moves.length, Math.max(0, cursor));
  return next === branch.cursor ? branch : { ...branch, cursor: next };
}

/** FEN identity without the move counters (positions repeat with different clocks). */
export function samePosition(a: string, b: string): boolean {
  return a.split(" ").slice(0, 4).join(" ") === b.split(" ").slice(0, 4).join(" ");
}

/** Index of a game position equal to ``fen``, preferring the one nearest to ``near``; -1 when absent. */
export function plyOfFen(fens: string[], fen: string, near = 0): number {
  let best = -1;
  for (let i = 0; i < fens.length; i++) {
    if (samePosition(fens[i], fen) && (best < 0 || Math.abs(i - near) < Math.abs(best - near))) best = i;
  }
  return best;
}

/** An answer may start before the last move, or after extra moves specified in the question. */
export function lineAnchor(fens: string[], fen: string, { ply, moves }: { ply: number; moves: string[] }): Anchor | null {
  if (!fens[ply]) return null;
  const line = positionsAfter(fens[ply], moves);
  const exact = line.lastIndexOf(fen);
  const at = exact >= 0 ? exact : plyOfFen(line, fen, moves.length);
  return at < 0 ? null : { ply, prefix: moves.slice(0, at) };
}

/** Move number prefix from the FEN before the move: "12." for White, "12…" for Black. */
export function movePrefix(fenBefore: string): string {
  const parts = fenBefore.split(" ");
  const number = Number(parts[5]) || 1;
  return parts[1] === "b" ? `${number}…` : `${number}.`;
}

/** Numbered SAN line from a start FEN: ["12. ♘f3", "12… e5", …] (prefix only on White moves and the first). */
export function numberedLine(fen: string, ucis: string[], sans: string[]): { prefix: string; san: string }[] {
  let fens: string[];
  try {
    fens = positionsAfter(fen, ucis);
  } catch {
    fens = [fen];
  }
  return sans.map((san, i) => {
    const before = fens[i] ?? fen;
    const white = before.split(" ")[1] !== "b";
    return { prefix: i === 0 || white ? movePrefix(before) : "", san };
  });
}
