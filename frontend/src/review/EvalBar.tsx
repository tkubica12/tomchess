import type { Color, Eval, GameResult } from "../api/types";
import { reasonText } from "../game/result";
import { formatPercent, t } from "../i18n";
import { expectedPoints, formatEval, materialBalance, playerOdds } from "./evalFormat";

/**
 * White's share of the game as a bar: one column of the graph. Vertical beside the board on
 * wide screens (White at the bottom when White is at the bottom), horizontal above it on phones.
 */
export function EvalBar({ ev, orientation, busy }: { ev: Eval | null; orientation: Color; busy?: boolean }) {
  const share = ev ? expectedPoints(ev) : 0.5;
  const text = ev ? formatEval(ev) : "";
  const whiteAhead = share >= 0.5;
  return (
    <div
      className={`evalbar evalbar--${orientation}${ev ? "" : " evalbar--empty"}${busy ? " evalbar--busy" : ""}`}
      style={{ "--share": share } as React.CSSProperties}
      role="img"
      aria-label={ev ? `${t("eval.bar")}: ${text}` : t("eval.none")}
    >
      <span className="evalbar__white" />
      {ev && (
        <span className={`evalbar__label evalbar__label--${whiteAhead ? "white" : "black"}`} aria-hidden="true">
          {text}
        </span>
      )}
    </div>
  );
}

/** A flag fall or resignation does not change the engine's assessment of the last board. */
export function PositionFacts({ fen, ev, player, result }: {
  fen: string;
  ev: Eval | null;
  player: Color;
  result: GameResult | null;
}) {
  const balance = materialBalance(fen, player);
  const odds = ev ? playerOdds(ev, player) : null;
  return (
    <details className="position-facts">
      <summary>
        <span>{t("eval.material")} <strong>{balance > 0 ? `+${balance}` : String(balance).replace("-", "−")}</strong></span>
        <span>{t("eval.yourWin")} <strong>{odds ? formatPercent(odds.win) : "–"}</strong></span>
        <span className="position-facts__help" aria-hidden="true">?</span>
        <span className="sr-only">{t("eval.explain")}</span>
      </summary>
      <div className="position-facts__body">
        {result && <p><strong>{result.score}</strong> · {reasonText(result.reason)}. {t("eval.final")}</p>}
        <p>{odds ? t("eval.breakdown", {
          win: formatPercent(odds.win), draw: formatPercent(odds.draw), loss: formatPercent(odds.loss),
        }) : t("eval.none")}</p>
        <p>{t("eval.materialHelp")}</p>
        <p>{t("eval.graphHelp")}</p>
      </div>
    </details>
  );
}
