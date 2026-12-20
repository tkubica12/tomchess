import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { AnalysisStatus, GameState } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { OUTCOME_KEY, STAMP_CLASS, outcomeOf, reasonText } from "./result";

interface GameOverCardProps {
  state: GameState;
  onRematch: () => void;
  /** Set when a new game was refused because another one is still in progress. */
  activeGameId?: string | null;
}

/** The finished game's card slides up out of the drawer with its result stamped on it. */
export function GameOverCard({ state, onRematch, activeGameId }: GameOverCardProps) {
  const outcome = outcomeOf(state) ?? "aborted";
  const analysis = useAnalysisStatus(state);
  const analysisQueued = analysis === "queued" || analysis === "running";
  const analysisDone = analysis === "done";
  const resume = useRef<HTMLAnchorElement>(null);
  // The "New game" button the player pressed is gone; hand focus to the way back into the running game.
  useEffect(() => {
    if (activeGameId) resume.current?.focus();
  }, [activeGameId]);
  return (
    <section className={`card result result--${outcome}`} aria-labelledby="result-title">
      <span className="card__tab" style={{ "--tab-color": "var(--tab-games)", "--tab-color-ink": "var(--tab-games-ink)" } as React.CSSProperties}>
        {state.result?.score && state.result.score !== "*" ? state.result.score : "–"}
      </span>
      <div className="card__head result__head">
        <span id="result-title" className={`stamp stamp--big ${STAMP_CLASS[outcome]}`}>
          {t(OUTCOME_KEY[outcome])}
        </span>
        <p className="result__reason">{reasonText(state.result?.reason)}</p>
      </div>
      <div className="result__body">
        {analysisQueued && (
          <a className="result__analysis result__analysis--link" {...linkProps(paths.review(state.id))}>
            <span className="dots" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <span>
              <span className="result__analysis-label">{t("game.analysisQueued")}</span> {t("game.analysisLater")}
            </span>
          </a>
        )}
        {activeGameId && (
          <p className="result__conflict" role="alert">
            {t("game.activeElsewhere")}
          </p>
        )}
      </div>
      <div className="result__actions">
        {activeGameId && (
          <a ref={resume} className="btn btn--primary" {...linkProps(paths.game(activeGameId))}>
            {t("home.continue")}
          </a>
        )}
        {analysisDone && (
          <a className={`btn ${activeGameId ? "btn--quiet" : "btn--primary"}`} {...linkProps(paths.review(state.id))}>
            {t("review.open")}
          </a>
        )}
        {state.mode !== "imported" && !activeGameId && (
          <button type="button" className={`btn ${analysisDone ? "btn--quiet" : "btn--primary"}`} onClick={onRematch}>
            {t("game.newGame")}
          </button>
        )}
        <a className="btn btn--quiet" {...linkProps(paths.setup())}>
          {t("home.custom")}
        </a>
      </div>
    </section>
  );
}

const POLL_MS = 5000;

/** Analysis status of a finished game, polled (while the page is visible) until the review is ready. */
function useAnalysisStatus(state: GameState): AnalysisStatus["status"] | null {
  const [polled, setPolled] = useState<AnalysisStatus["status"] | null>(null);
  const [tick, setTick] = useState(0);
  const status = polled ?? state.analysis?.status ?? null;
  const waiting = state.status !== "active" && (status === "queued" || status === "running");

  useEffect(() => {
    if (!waiting) return;
    let stopped = false;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      if (document.visibilityState === "visible") {
        try {
          const res = await api.analysis(state.id, controller.signal);
          if (!stopped && res.status) setPolled(res.status);
        } catch {
          // Not ready yet or offline: ask again on the next tick.
        }
      }
      if (!stopped) setTick((n) => n + 1);
    }, POLL_MS);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [waiting, state.id, tick]);

  return status;
}
