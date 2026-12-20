import type { MoveClass } from "../api/types";
import { getLocale, type MessageKey } from "../i18n";

export const CLASS_ORDER: MoveClass[] = ["brilliant", "great", "best", "excellent", "good", "book", "inaccuracy", "mistake", "blunder", "miss"];

/** Classes worth a marker on the graph and an arrow label on the board. */
export const MARKED: ReadonlySet<MoveClass> = new Set<MoveClass>(["brilliant", "great", "mistake", "blunder", "miss"]);
export const BAD: ReadonlySet<MoveClass> = new Set<MoveClass>(["inaccuracy", "mistake", "blunder", "miss"]);

/** Typographic mark; null means the glyph is drawn as a small icon (the miss cross too: "×" is not in the display face). */
export const CLASS_MARK: Record<MoveClass, string | null> = {
  brilliant: "!!",
  great: "!",
  best: null,
  excellent: null,
  good: null,
  book: null,
  inaccuracy: "?!",
  mistake: "?",
  blunder: "??",
  miss: null,
};

export const classLabelKey = (cls: MoveClass) => `cls.${cls}` as MessageKey;

const REASONS = new Set([
  "only_move",
  "sacrifice",
  "book",
  "forced",
  "hanging_piece",
  "allowed_mate",
  "missed_mate",
  "lost_material",
  "missed_win",
  "missed_material",
  "allowed_fork",
  "missed_fork",
  "check",
  "capture",
  "best_move",
]);

/** Catalogue key of a known reason code; unknown codes are hidden. */
export function reasonKey(code: string): MessageKey | null {
  return REASONS.has(code) ? (`why.${code}` as MessageKey) : null;
}

export function capitalize(text: string): string {
  return text ? text[0].toLocaleUpperCase(getLocale()) + text.slice(1) : text;
}
