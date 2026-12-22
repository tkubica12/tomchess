import { figurine } from "./chess";

/** A piece of coach prose: plain text, or a chess move to render as a figurine chip. */
export type CoachSegment = { kind: "text"; text: string } | { kind: "move"; raw: string; san: string };

// Czech piece letters (K král, D dáma, V věž, S střelec, J jezdec) mapped to English SAN.
const CZECH_TO_ENGLISH: Record<string, string> = { K: "K", D: "Q", V: "R", S: "B", J: "N", Q: "Q", R: "R", B: "B", N: "N" };

const PIECE = "[KDVSJQRBN]";
const PROMO = `(?:=${PIECE.replace("K", "")})`;
const MOVE = [
  // castling, also written with zeros
  "(?:O-O(?:-O)?|0-0(?:-0)?)",
  // piece move with optional disambiguation and capture
  `${PIECE}[a-h]?[1-8]?x?[a-h][1-8]`,
  // pawn capture or push, optionally promoting
  `[a-h]x[a-h][1-8]${PROMO}?`,
  `[a-h][1-8]${PROMO}?`,
].join("|");
const TOKEN = new RegExp(`(?<![\\p{L}\\p{N}_-])(?:${MOVE})[+#]?(?![\\p{L}\\p{N}_])`, "gu");

/** Turn a SAN written with Czech (or English) piece letters into figurine notation. */
export function czechSanToFigurine(san: string): string {
  const castle = /^0-0(-0)?/.exec(san);
  if (castle) return san.replace(/0/g, "O");
  let english = san.replace(/^[KDVSJQRBN]/, (letter) => CZECH_TO_ENGLISH[letter]);
  english = english.replace(/=([DVSJQRBN])/, (_, letter: string) => `=${CZECH_TO_ENGLISH[letter]}`);
  return figurine(english);
}

const BARE_SQUARE = /^[a-h][1-8]$/;
const NUMBERED = /\d+\s*(?:\.{1,3}|…)\s*$/u;
const MOVE_NUMBER = /(?<![\p{L}\p{N}])\d+\s*(?:\.{1,3}|…)\s*$/u;

/**
 * Split the move number off the end of the text before a move ("Pak přišlo 19. " → "Pak přišlo ", "19. "),
 * so the number can be set together with its move and never wraps onto a line of its own.
 */
export function splitMoveNumber(text: string): [text: string, number: string] {
  const match = MOVE_NUMBER.exec(text);
  return match ? [text.slice(0, match.index), match[0]] : [text, ""];
}

/**
 * Split coach prose into text and move tokens so moves render like the rest of the UI.
 * A bare square ("g5") reads as a pawn move only after a move number or another move;
 * elsewhere ("jezdec z g5", "diagonála h5–f7") it is just a square.
 */
export function parseCoachText(text: string): CoachSegment[] {
  const out: CoachSegment[] = [];
  let last = 0;
  let previousMoveEnd = -1;
  for (const match of text.matchAll(TOKEN)) {
    const at = match.index ?? 0;
    const between = text.slice(last, at);
    if (BARE_SQUARE.test(match[0])) {
      const continuesLine = previousMoveEnd === last && between.trim() === "";
      if (!continuesLine && !NUMBERED.test(text.slice(0, at))) continue;
    }
    if (between) out.push({ kind: "text", text: between });
    out.push({ kind: "move", raw: match[0], san: czechSanToFigurine(match[0]) });
    last = at + match[0].length;
    previousMoveEnd = last;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}
