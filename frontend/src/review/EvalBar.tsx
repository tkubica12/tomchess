import type { Color, Eval } from "../api/types";
import { t } from "../i18n";
import { expectedPoints, formatEval, wdlPercents } from "./evalFormat";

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

/** "Výhra bílého 61 % · Remíza 30 % · Výhra černého 9 %", always from White's view. */
export function WdlLine({ ev }: { ev: Eval | null }) {
  if (!ev) return <p className="wdl wdl--empty">{t("eval.none")}</p>;
  const [w, d, l] = wdlPercents(ev.wdl);
  const pc = (n: number) => `${n}\u00a0%`;
  return (
    <p className="wdl" aria-label={`${t("wdl.label")}: ${t("wdl.white", { p: pc(w) })}, ${t("wdl.draw", { p: pc(d) })}, ${t("wdl.black", { p: pc(l) })}`}>
      <span className="wdl__item">
        <i className="wdl__key wdl__key--white" aria-hidden="true" />
        {t("wdl.white", { p: pc(w) })}
      </span>
      <span className="wdl__item">
        <i className="wdl__key wdl__key--draw" aria-hidden="true" />
        {t("wdl.draw", { p: pc(d) })}
      </span>
      <span className="wdl__item">
        <i className="wdl__key wdl__key--black" aria-hidden="true" />
        {t("wdl.black", { p: pc(l) })}
      </span>
    </p>
  );
}
