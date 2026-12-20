import type { Key } from "chessground/types";
import type { Color } from "../api/types";

const FILES = "abcdefgh";

export type Step = { col: number; row: number };

/** Arrow keys move the keyboard cursor as seen on screen, whichever side is at the bottom. */
export const ARROWS: Record<string, Step> = {
  ArrowUp: { col: 0, row: -1 },
  ArrowDown: { col: 0, row: 1 },
  ArrowLeft: { col: -1, row: 0 },
  ArrowRight: { col: 1, row: 0 },
};

/** Screen cell (0–7 from the left, 0–7 from the top) of a square. */
export function cellOf(key: Key, orientation: Color): Step {
  const file = FILES.indexOf(key[0]);
  const rank = Number(key[1]) - 1;
  return orientation === "white" ? { col: file, row: 7 - rank } : { col: 7 - file, row: rank };
}

export function squareAt(cell: Step, orientation: Color): Key {
  const col = Math.max(0, Math.min(7, cell.col));
  const row = Math.max(0, Math.min(7, cell.row));
  const file = orientation === "white" ? col : 7 - col;
  const rank = orientation === "white" ? 7 - row : row;
  return `${FILES[file]}${rank + 1}` as Key;
}

/** Where the cursor starts: the king's pawn of the side at the bottom (e2 for White, e7 for Black). */
export function startSquare(orientation: Color): Key {
  return orientation === "white" ? "e2" : "e7";
}

/** The next cursor square; the edge of the board stops it. */
export function stepCursor(from: Key, step: Step, orientation: Color): Key {
  const cell = cellOf(from, orientation);
  return squareAt({ col: cell.col + step.col, row: cell.row + step.row }, orientation);
}
