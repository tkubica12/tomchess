import { samePosition } from "../review/branch";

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
