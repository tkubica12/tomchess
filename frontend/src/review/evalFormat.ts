import type { Color, Eval } from "../api/types";
import { position } from "../lib/chess";
import { formatDecimal, formatPercent, t } from "../i18n";

const MINUS = "\u2212";

const VALUES = { pawn: 1, knight: 3, bishop: 3, rook: 5, queen: 9, king: 0 };

/** Count the actual pieces, not captures: custom starts, promotions and variations all work the same way. */
export function materialBalance(fen: string, player: Color): number {
  let points = 0;
  for (const [, piece] of position(fen).board) {
    points += VALUES[piece.role] * (piece.color === player ? 1 : -1);
  }
  return points;
}

export function outlook(ev: Eval, player: Color): number {
  const white = expectedPoints(ev);
  return player === "white" ? white : 1 - white;
}

/** A fixed number of decimals in the notation of the UI language. */
export function decimal(value: number, digits = 1): string {
  return formatDecimal(value, digits);
}

const WIN_K = 0.00368208;

/**
 * White's expected points (0–1) on the Lichess win% curve from centipawns, the same scale the server grades
 * moves with. Mates count as 0 or 1; a finished game uses its result.
 */
export function expectedPoints(ev: Eval): number {
  if (ev.mate !== null) {
    if (ev.mate !== 0) return ev.mate > 0 ? 1 : 0;
    const [w, d] = ev.wdl;
    return Math.min(1, Math.max(0, (w + d / 2) / 1000));
  }
  const cp = Math.max(-1000, Math.min(1000, ev.cp ?? 0));
  return 1 / (1 + Math.exp(-WIN_K * cp));
}

/** Engine score from White's view: "+1,2", "−0,3", "0,0", "M3", "−M2"; a finished mate shows the result. */
export function formatEval(ev: Eval): string {
  if (ev.mate !== null) {
    if (ev.mate === 0) return ev.wdl[0] >= ev.wdl[2] ? "1–0" : "0–1";
    return ev.mate > 0 ? `M${ev.mate}` : `${MINUS}M${-ev.mate}`;
  }
  const cp = ev.cp ?? 0;
  const text = decimal(Math.abs(cp) / 100);
  if (Math.round(Math.abs(cp) / 10) === 0) return text;
  return `${cp > 0 ? "+" : MINUS}${text}`;
}

const WORDS = {
  slight: { white: "eval.slight.white", black: "eval.slight.black" },
  better: { white: "eval.better.white", black: "eval.better.black" },
  winning: { white: "eval.winning.white", black: "eval.winning.black" },
} as const;

/** The engine score in words for a beginner: "Mírně lépe stojí černý" for −0,7. */
export function evalWords(ev: Eval): string {
  if (ev.mate !== null) {
    if (ev.mate === 0) return t("eval.checkmate");
    return t(ev.mate > 0 ? "eval.mate.white" : "eval.mate.black");
  }
  const cp = ev.cp ?? 0;
  const size = Math.abs(cp);
  if (size <= 30) return t("eval.equal");
  const level = size <= 100 ? "slight" : size <= 300 ? "better" : "winning";
  return t(WORDS[level][cp > 0 ? "white" : "black"]);
}

/** "62 %" in Czech (non-breaking space before the sign), "62%" in English. */
export function percent(share: number): string {
  return formatPercent(Math.round(Math.min(1, Math.max(0, share)) * 100));
}

/** Move accuracy 0–100 with one decimal: "87,4". */
export function formatAccuracy(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : decimal(value);
}
