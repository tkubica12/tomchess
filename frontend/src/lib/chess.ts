import { Chess, normalizeMove } from "chessops/chess";
import { chessgroundDests } from "chessops/compat";
import { makeFen, parseFen } from "chessops/fen";
import { makeSan } from "chessops/san";
import { parseSquare, parseUci, squareFile, squareRank } from "chessops/util";
import type { Key } from "chessground/types";
import type { SquareName } from "chessops/types";

export type Promotion = "q" | "r" | "b" | "n";

export function position(fen: string): Chess {
  return Chess.fromSetup(parseFen(fen).unwrap()).unwrap();
}

export function legalDests(fen: string): Map<Key, Key[]> {
  return chessgroundDests(position(fen)) as Map<Key, Key[]>;
}

/** Board after a list of standard UCI moves; throws on an illegal move. */
export function play(fen: string, ucis: string[]): string {
  const pos = position(fen);
  for (const uci of ucis) {
    const move = parseUci(uci);
    if (!move) throw new Error(`invalid uci ${uci}`);
    const normalized = normalizeMove(pos, move);
    if (!pos.isLegal(normalized)) throw new Error(`illegal ${uci}`);
    pos.play(normalized);
  }
  return makeFen(pos.toSetup());
}

/**
 * Convert a chessground drag into standard UCI. chessground lets the king be dropped
 * onto its own rook for castling; the server expects e1g1 / e1c1.
 */
export function toUci(fen: string, orig: Key, dest: Key, promotion?: Promotion): string {
  const pos = position(fen);
  const from = parseSquare(orig as SquareName);
  const to = parseSquare(dest as SquareName);
  const piece = pos.board.get(from);
  let target = dest as string;
  if (piece?.role === "king") {
    const rook = pos.board.get(to);
    if (rook && rook.role === "rook" && rook.color === piece.color) {
      const file = squareFile(to) > squareFile(from) ? "g" : "c";
      target = `${file}${dest[1]}`;
    }
  }
  return `${orig}${target}${promotion ?? ""}`;
}

/** Whether moving orig → dest is a pawn reaching the last rank. */
export function needsPromotion(fen: string, orig: Key, dest: Key): boolean {
  const pos = position(fen);
  const piece = pos.board.get(parseSquare(orig as SquareName));
  if (!piece || piece.role !== "pawn") return false;
  const rank = squareRank(parseSquare(dest as SquareName));
  return rank === 0 || rank === 7;
}

/** SAN of a standard UCI move in a position (used for optimistic moves). */
export function sanOf(fen: string, uci: string): string {
  const pos = position(fen);
  const move = parseUci(uci);
  if (!move) return uci;
  return makeSan(pos, normalizeMove(pos, move));
}

export function lastMoveKeys(uci: string | undefined): [Key, Key] | undefined {
  if (!uci) return undefined;
  return [uci.slice(0, 2) as Key, uci.slice(2, 4) as Key];
}

export function turnOf(fen: string): "white" | "black" {
  return fen.split(" ")[1] === "b" ? "black" : "white";
}

export function isCheck(fen: string): boolean {
  return position(fen).isCheck();
}

/** Positions after each ply, starting with the initial position. */
export function positionsAfter(startFen: string, ucis: string[]): string[] {
  const pos = position(startFen);
  const out = [makeFen(pos.toSetup())];
  for (const uci of ucis) {
    const move = parseUci(uci);
    if (!move) break;
    pos.play(normalizeMove(pos, move));
    out.push(makeFen(pos.toSetup()));
  }
  return out;
}

const FIGURINES: Record<string, string> = { K: "♔\uFE0E", Q: "♕\uFE0E", R: "♖\uFE0E", B: "♗\uFE0E", N: "♘\uFE0E" };

/** Figurine algebraic notation: language independent piece symbols. */
export function figurine(san: string): string {
  return san.replace(/[KQRBN]/g, (letter, offset: number) =>
    // A promotion suffix (=Q) also becomes a figurine.
    offset === 0 || san[offset - 1] === "=" ? FIGURINES[letter] : letter,
  );
}
