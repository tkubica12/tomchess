import type { GameState } from "../api/types";
import { tCode } from "../i18n";

export type Outcome = "win" | "loss" | "draw" | "aborted";

export function outcomeOf(game: Pick<GameState, "status" | "result" | "humanColor">): Outcome | null {
  if (game.status === "aborted") return "aborted";
  if (!game.result) return null;
  if (game.result.winner === null) return "draw";
  return game.result.winner === game.humanColor ? "win" : "loss";
}

export function reasonText(reason: string | undefined): string {
  return tCode("reason", reason, "error.generic");
}

export const STAMP_CLASS: Record<Outcome, string> = {
  win: "stamp--win",
  loss: "stamp--loss",
  draw: "stamp--draw",
  aborted: "stamp--void",
};

export const OUTCOME_KEY = {
  win: "result.win",
  loss: "result.loss",
  draw: "result.draw",
  aborted: "result.aborted",
} as const;
