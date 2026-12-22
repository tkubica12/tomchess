import type { MoveClass } from "../api/types";
import { getLocale, type MessageKey } from "../i18n";

export const CLASS_ORDER: MoveClass[] = ["brilliant", "great", "best", "excellent", "good", "book", "more", "inaccuracy", "mistake", "blunder", "miss"];

/** Classes worth a marker on the graph and an arrow label on the board. */
export const MARKED: ReadonlySet<MoveClass> = new Set<MoveClass>(["brilliant", "great", "more", "mistake", "blunder", "miss"]);
export const BAD: ReadonlySet<MoveClass> = new Set<MoveClass>(["inaccuracy", "mistake", "blunder", "miss"]);

/** Typographic mark; null means the glyph is drawn as a small icon (the miss cross too: "×" is not in the display face). */
export const CLASS_MARK: Record<MoveClass, string | null> = {
  brilliant: "!!",
  great: "!",
  best: null,
  excellent: null,
  good: null,
  book: null,
  more: null,
  inaccuracy: "?!",
  mistake: "?",
  blunder: "??",
  miss: null,
};

/** Icon path in a 24×24 box for each class without a mark: stroked unless ``solid``. */
export const CLASS_ICON: Partial<Record<MoveClass, { d: string; solid?: boolean; weight?: number }>> = {
  best: { d: "M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z", solid: true },
  excellent: { d: "M2.5 12.5l4 4 8-9M10.5 16.5l1.5 1 9-10" },
  good: { d: "M5 12.5l4.5 4.5L19 7" },
  book: { d: "M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zm0 0v13" },
  // Two chevrons up: there was still more to take.
  more: { d: "M6 10.5l6-6 6 6M6 19.5l6-6 6 6", weight: 3 },
  miss: { d: "M6.5 6.5l11 11M17.5 6.5l-11 11", weight: 3.2 },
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
