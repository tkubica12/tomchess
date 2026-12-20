import type { GameState } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { OUTCOME_KEY, STAMP_CLASS, outcomeOf, reasonText } from "./result";

interface GameOverCardProps {
  state: GameState;
  onRematch: () => void;
}

/** The finished game's card slides up out of the drawer with its result stamped on it. */
export function GameOverCard({ state, onRematch }: GameOverCardProps) {
  const outcome = outcomeOf(state) ?? "aborted";
  const analysisQueued =
    state.status === "finished" && (state.analysis?.status === "queued" || state.analysis?.status === "running");
  return (
    <section className={`card result result--${outcome}`} aria-labelledby="result-title">
      <span className="card__tab" style={{ "--tab-color": "var(--tab-games)", "--tab-color-ink": "var(--tab-games-ink)" } as React.CSSProperties}>
        {state.result?.score && state.result.score !== "*" ? state.result.score : "–"}
      </span>
      <div className="card__head result__head">
        <span id="result-title" className={`stamp stamp--big ${STAMP_CLASS[outcome]}`}>
          {t(OUTCOME_KEY[outcome])}
        </span>
      </div>
      <div className="result__body">
        <p className="result__reason">{reasonText(state.result?.reason)}</p>
        {analysisQueued && (
          <p className="result__analysis">
            <span className="dots" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            {t("game.analysisQueued")} {t("game.analysisLater")}
          </p>
        )}
      </div>
      <div className="result__actions">
        <button type="button" className="btn btn--primary" onClick={onRematch}>
          {t("game.newGame")}
        </button>
        <a className="btn btn--quiet" {...linkProps(paths.setup())}>
          {t("home.custom")}
        </a>
      </div>
    </section>
  );
}
