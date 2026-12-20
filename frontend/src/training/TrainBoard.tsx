import { useState } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Color } from "../api/types";
import { Board } from "../game/Board";
import { PromotionPicker } from "../game/PromotionPicker";
import { isCheck, lastMoveKeys, legalDests, needsPromotion, toUci, turnOf, type Promotion } from "../lib/chess";

interface TrainBoardProps {
  fen: string;
  orientation: Color;
  /** The player may move now (their colour is to move). */
  movable: boolean;
  lastMove?: string | null;
  shapes?: DrawShape[];
  onMove?: (uci: string) => void;
  /** Bump to put a move the server refused back where it came from. */
  resetKey?: number;
  label: string;
}

/**
 * The solving board: click-click or drag, promotion picker included. The board stays
 * interactive for the player's colour the whole time and only gets destinations when it is
 * their turn, so chessground never has to rebuild between moves.
 */
export function TrainBoard({ fen, orientation, movable, lastMove, shapes, onMove, resetKey = 0, label }: TrainBoardProps) {
  const [promotion, setPromotion] = useState<{ orig: Key; dest: Key; fen: string } | null>(null);
  const [syncKey, setSyncKey] = useState(0);
  const turn = turnOf(fen);
  const canMove = movable && turn === orientation;

  const onBoardMove = (orig: Key, dest: Key) => {
    if (!canMove) {
      setSyncKey((k) => k + 1);
      return;
    }
    if (needsPromotion(fen, orig, dest)) {
      setPromotion({ orig, dest, fen });
      return;
    }
    onMove?.(toUci(fen, orig, dest));
  };

  const onPromote = (piece: Promotion) => {
    if (promotion) onMove?.(toUci(promotion.fen, promotion.orig, promotion.dest, piece));
    setPromotion(null);
  };

  const cancelPromotion = () => {
    setPromotion(null);
    setSyncKey((k) => k + 1);
  };

  return (
    <div className="solve__board">
      <Board
        fen={fen}
        orientation={orientation}
        turnColor={turn}
        movableColor={orientation}
        dests={canMove ? legalDests(fen) : new Map()}
        lastMove={lastMoveKeys(lastMove ?? undefined)}
        check={isCheck(fen)}
        onMove={onBoardMove}
        syncKey={syncKey + resetKey * 1000}
        shapes={shapes}
        label={label}
      />
      {promotion && <PromotionPicker color={turnOf(promotion.fen)} onPick={onPromote} onCancel={cancelPromotion} />}
    </div>
  );
}

export function BoardPlaceholder() {
  return (
    <div className="solve__board">
      <div className="board board--placeholder" />
    </div>
  );
}
