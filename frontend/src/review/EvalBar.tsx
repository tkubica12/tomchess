import { useEffect, useRef } from "react";
import type { Color, Eval, GameResult } from "../api/types";
import { reasonText } from "../game/result";
import { t } from "../i18n";
import { evalWords, expectedPoints, materialBalance, outlook, percent } from "./evalFormat";

/**
 * White's share of the game as a bar: one column of the graph. Vertical beside the board on
 * wide screens (White at the bottom when White is at the bottom), horizontal above it on phones.
 */
export function EvalBar({ ev, orientation, busy }: { ev: Eval | null; orientation: Color; busy?: boolean }) {
  const share = ev ? expectedPoints(ev) : 0.5;
  return (
    <div
      className={`evalbar evalbar--${orientation}${ev ? "" : " evalbar--empty"}${busy ? " evalbar--busy" : ""}`}
      style={{ "--share": share } as React.CSSProperties}
      role="img"
      aria-label={ev ? `${t("eval.bar")}: ${evalWords(ev)}` : t("eval.none")}
    >
      <span className="evalbar__white" />
    </div>
  );
}

/** A flag fall or resignation does not change the engine's assessment of the last board. */
export function PositionFacts({ fen, ev, player, result, busy }: {
  fen: string;
  ev: Eval | null;
  player: Color;
  result: GameResult | null;
  busy?: boolean;
}) {
  const balance = materialBalance(fen, player);
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const el = menu.current;
    if (!el) return;
    const dismiss = (event: Event) => {
      if (el.open && !el.contains(event.target as Node)) el.open = false;
    };
    const escape = (event: KeyboardEvent) => {
      if (!el.open || event.key !== "Escape") return;
      event.preventDefault();
      el.open = false;
      el.querySelector("summary")?.focus();
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  return (
    <details className="position-facts" ref={menu}>
      <summary>
        <span>{t("eval.material")} <strong>{balance > 0 ? `+${balance}` : String(balance).replace("-", "−")}</strong></span>
        <span aria-busy={busy}>{t("eval.outlook")} <strong>{busy ? "…" : ev ? percent(outlook(ev, player)) : "–"}</strong></span>
        <span className="position-facts__help" aria-hidden="true">?</span>
        <span className="sr-only">{t("eval.explain")}</span>
      </summary>
      <div className="position-facts__body">
        <p><strong>{t("eval.outlook")}</strong> · {t("eval.position")}</p>
        <p>{t("eval.graphHelp")}</p>
        <p>{t("eval.materialHelp")}</p>
        {result && <p><strong>{result.score}</strong> · {reasonText(result.reason)}. {t("eval.final")}</p>}
        <p className="position-facts__key">
          <span>{t("eval.played")}</span><span>{t("eval.better")}</span><span>{t("eval.reply")}</span>
        </p>
      </div>
    </details>
  );
}
