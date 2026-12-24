import { useState } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Hint } from "../api/types";
import { IconBulb, IconEye } from "../app/icons";
import { t } from "../i18n";
import { errorText } from "./common";

interface HintBoxProps {
  /** Hints taken so far for this move (kept by the parent, so they survive a re-render of the card). */
  hints: Hint[];
  onHint: (hint: Hint) => void;
  load: (level: number) => Promise<Hint>;
  /** The step after the last hint; left out where the card already has its own "show the solution". */
  onReveal?: () => void;
  /** No new requests while a move is being checked. */
  disabled?: boolean;
  /** What a hint costs, said once before the first one. */
  cost: string;
}

/**
 * "Stuck? Get a hint": the idea first, then the piece to look at (marked on the board), then the solution.
 * Hints only appear on request and never name the move itself.
 */
export function HintBox({ hints, onHint, load, onReveal, disabled, cost }: HintBoxProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const last = hints[hints.length - 1];
  const levels = last?.of ?? 2;
  const more = !last || last.level < levels;

  const ask = async () => {
    if (busy || disabled) return;
    setBusy(true);
    setError(null);
    try {
      onHint(await load((last?.level ?? 0) + 1));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="hint-box">
      {hints.length > 0 && (
        <ol className="hint-box__list" aria-live="polite">
          {hints.map((hint) => (
            <li key={hint.level} className="hint">
              <span className="hint__label">{t("hint.label", { i: hint.level, n: hint.of })}</span>
              <p className="hint__text">{hint.text}</p>
            </li>
          ))}
        </ol>
      )}
      {error && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}
      <div className="hint-box__actions">
        {more ? (
          <button type="button" className="btn btn--quiet hint-box__btn" disabled={busy || disabled} aria-busy={busy || undefined} onClick={() => void ask()}>
            <IconBulb />
            {hints.length === 0 ? t("hint.ask") : t("hint.more")}
          </button>
        ) : (
          onReveal && (
            <button type="button" className="btn btn--quiet hint-box__btn" disabled={disabled} onClick={onReveal}>
              <IconEye />
              {t("hint.reveal")}
            </button>
          )
        )}
        {hints.length === 0 && <span className="hint-box__cost">{cost}</span>}
      </div>
    </div>
  );
}

/** The circle round the piece the second hint names (its halo first, so the ring draws on top). */
export function hintShapes(hints: Hint[]): DrawShape[] {
  const square = hints[hints.length - 1]?.square;
  return square ? ringShapes([square]) : [];
}

export function ringShapes(squares: string[]): DrawShape[] {
  return squares.flatMap((square) => [
    { orig: square as Key, brush: "hintHalo" },
    { orig: square as Key, brush: "hint" },
  ]);
}
