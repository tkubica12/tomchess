import type { CoachText, Variant } from "../api/types";

/** Where a side line starts in the game: position ``ply`` plus ``prefix`` moves. */
export interface Anchor {
  ply: number;
  prefix: string[];
}

export type BranchKind = "mine" | "better" | "human" | "refutation";
export type Tone = BranchKind | "coach" | "try";

/** Board brush per side-line tone. */
export const TONE_BRUSH: Record<Tone, string> = {
  mine: "played",
  better: "best",
  human: "human",
  refutation: "blunder",
  coach: "line",
  try: "line",
};

export interface ShownVariant {
  variant: Variant;
  tone: Tone;
  anchor: Anchor | null;
  /** Move index whose card opened this line. */
  from: number | null;
}

export interface CoachEntry {
  short?: CoachText;
  more?: CoachText;
  loading?: "short" | "more";
  error?: string;
}
