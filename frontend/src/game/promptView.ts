import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { LivePrompt, MoveRecord } from "../api/types";
import { t } from "../i18n";
import { isCheck, turnOf } from "../lib/chess";
import { samePosition } from "../review/branch";
import { latestHumanPly } from "./liveCoach";

/** Where a live prompt's position stands in the game. */
export interface PromptAt {
  /** Position index (moves played before it) of the prompt's position. */
  ply: number;
  /** True when it is the position right after the graded move, false when right before it. */
  after: boolean;
}

/**
 * A live prompt is about the position right before or right after the player's graded move, and the bot may have
 * replied since: find which, so the card can show that position instead of asking about pieces that moved on.
 * ``positions[i]`` is the position after ``i`` moves.
 */
export function promptPosition(fen: string | undefined, gradedPly: number, positions: readonly string[]): PromptAt | null {
  if (!fen) return null;
  if (samePosition(fen, positions[gradedPly + 1] ?? "")) return { ply: gradedPly + 1, after: true };
  if (samePosition(fen, positions[gradedPly] ?? "")) return { ply: gradedPly, after: false };
  return null;
}

/** Which position the board shows instead of the game's: right after the player's latest move, right before it, or older. */
export type Preview = "after" | "before" | "earlier";

export function previewOf(shownPly: number, moves: Pick<MoveRecord, "uci" | "by">[]): Preview {
  const ply = latestHumanPly(moves);
  if (ply >= 0 && shownPly === ply + 1) return "after";
  if (ply >= 0 && shownPly === ply) return "before";
  return "earlier";
}

/** Whether the side to move in ``fen`` is in check (false for a position that cannot be read). */
export function shownCheck(fen: string): boolean {
  try {
    return isCheck(fen);
  } catch {
    return false;
  }
}

/**
 * The status line while the board shows another position than the game's (a hint or solution, or the score sheet):
 * what the position is, whose move it is there and whether that side is in check, never the live game's turn.
 */
export function previewStatus(fen: string, preview: Preview): string {
  const side = t(turnOf(fen) === "white" ? "game.side.white" : "game.side.black");
  const check = shownCheck(fen);
  if (preview === "after") return t(check ? "game.preview.afterCheck" : "game.preview.after", { side });
  if (preview === "before") return t(check ? "game.preview.beforeCheck" : "game.preview.before");
  return t(check ? "game.preview.earlierCheck" : "game.preview.earlier", { side });
}

/**
 * A revealed hint marks the squares it names on the prompt's board, only while that board is shown; the arrow of
 * the first move comes only with the solution.
 */
export function hintShapes(prompt: LivePrompt | undefined, shownFen: string): DrawShape[] {
  const fen = prompt?.solution?.fen;
  if (!prompt?.hintSquares?.length || !fen || !samePosition(fen, shownFen)) return [];
  return prompt.hintSquares.map((square) => ({ orig: square as Key, brush: "hint" }));
}
