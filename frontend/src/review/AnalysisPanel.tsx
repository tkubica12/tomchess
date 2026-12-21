import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { Color } from "../api/types";
import { useApp } from "../app/context";
import { IconNext, IconPlay, IconPrev } from "../app/icons";
import { figurine } from "../lib/chess";
import { linkProps, navigate, paths } from "../lib/router";
import { t, tCode } from "../i18n";
import { Dots } from "./SummaryCard";
import { numberedLine, type Branch } from "./branch";
import { evalWords, formatEval } from "./evalFormat";
import type { LiveEval } from "./useLiveEval";

interface AnalysisPanelProps {
  tab: string;
  gameId: string;
  anchorPly: number;
  /** "1. ♘f3": the game move the branch starts after; none from the starting position. */
  anchorMove?: string;
  /** Position the branch starts from and the one shown now. */
  startFen: string;
  fen: string;
  branch: Branch;
  live: LiveEval | null;
  loading: boolean;
  error: string | null;
  onSeek: (cursor: number) => void;
  onBack: () => void;
}

const other = (color: Color): Color => (color === "white" ? "black" : "white");

/** Free analysis: both sides move, the engine follows, and any position can become a new game. */
export function AnalysisPanel({ tab, gameId, anchorPly, anchorMove, startFen, fen, branch, live, loading, error, onSeek, onBack }: AnalysisPanelProps) {
  const app = useApp();
  const line = numberedLine(startFen, branch.moves, branch.sans);
  const toMove: Color = fen.split(" ")[1] === "b" ? "black" : "white";
  const [chooser, setChooser] = useState(false);
  const [color, setColor] = useState<Color>(toMove);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ text: string; gameId?: string } | null>(null);
  const best = live?.lines[0];
  const bestLine = best ? numberedLine(fen, best.pv.slice(0, 8), best.pvSan.slice(0, 8)) : [];

  const openChooser = () => {
    setColor(toMove);
    setFailure(null);
    setChooser(true);
  };

  const start = async () => {
    setBusy(true);
    setFailure(null);
    try {
      if (!(await app.ensureReady())) return;
      const created = await api.continueFrom(gameId, { ply: anchorPly, moves: branch.moves.slice(0, branch.cursor), color });
      navigate(paths.game(created.id));
    } catch (err) {
      if (err instanceof ApiError && err.code === "active_game_exists" && typeof err.body.gameId === "string") {
        setFailure({ text: t("error.active_game_exists"), gameId: err.body.gameId });
      } else {
        setFailure({ text: tCode("error", err instanceof ApiError ? err.code : null, "error.generic") });
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card rv-card rv-move rv-analysis" aria-labelledby="rv-analysis-title">
      <span className="card__tab rv-tab">{tab}</span>
      <div className="card__head">
        <h2 id="rv-analysis-title" className="card__title">
          {t("review.analysis")}
        </h2>
        <div className="rv-analysis__nav">
          <button
            type="button"
            className="btn btn--quiet btn--icon"
            aria-label={t("branch.prev")}
            disabled={branch.cursor === 0}
            onClick={() => onSeek(branch.cursor - 1)}
          >
            <IconPrev />
          </button>
          <button
            type="button"
            className="btn btn--quiet btn--icon"
            aria-label={t("branch.next")}
            disabled={branch.cursor >= branch.moves.length}
            onClick={() => onSeek(branch.cursor + 1)}
          >
            <IconNext />
          </button>
        </div>
      </div>
      <div className="rv-analysis__body">
        {branch.moves.length === 0 ? (
          <p className="rv-practice__sub">
            {anchorMove ? t("review.analysisFrom", { move: anchorMove }) : t("review.analysisFromStart")}{" "}
            {t(toMove === "white" ? "review.sideToMove.white" : "review.sideToMove.black")}
          </p>
        ) : (
          <ol className="rv-line" aria-label={t("review.analysis")}>
            <li>
              <button type="button" className="rv-line__start" aria-current={branch.cursor === 0 ? "true" : undefined} onClick={() => onSeek(0)}>
                ⌂<span className="sr-only">{t("review.start")}</span>
              </button>
            </li>
            {line.map((item, i) => (
              <li key={i}>
                {item.prefix && <span className="vline__no">{item.prefix}</span>}
                <button type="button" className="rv-line__move san" aria-current={branch.cursor === i + 1 ? "true" : undefined} onClick={() => onSeek(i + 1)}>
                  {figurine(item.san)}
                </button>
              </li>
            ))}
          </ol>
        )}
        <p className="rv-practice__sub rv-analysis__hint">{t("review.analysisHint")}</p>

        <div className="rv-engine" aria-live="polite">
          <div className="rv-engine__score">
            {live ? (
              <>
                <span className="rv-engine__words">{evalWords(live.eval)}</span>
                <span className="rv-engine__value">({formatEval(live.eval)})</span>
              </>
            ) : (
              <span className="rv-engine__value">–</span>
            )}
            {loading && (
              <span className="rv-engine__busy">
                <Dots />
                {t("review.evaluating")}
              </span>
            )}
          </div>
          {error && !loading ? (
            <p className="rv-move__error">{tCode("error", error, "error.generic")}</p>
          ) : live?.gameOver ? (
            <p className="rv-practice__sub">{t("review.positionOver")}</p>
          ) : bestLine.length > 0 ? (
            <details className="rv-engine__line">
              <summary className="rv-engine__label">{t("review.bestLine")}</summary>
              <span className="vline__moves">
                {bestLine.map((item, i) => (
                  <span key={i} className="vline__move">
                    {item.prefix && <span className="vline__no">{item.prefix}</span>}
                    <span className="san">{figurine(item.san)}</span>
                  </span>
                ))}
              </span>
            </details>
          ) : null}
        </div>

        {chooser ? (
          <div className="rv-continue" role="group" aria-labelledby="rv-continue-title">
            <p id="rv-continue-title" className="rv-continue__title">
              {t("review.continueTitle")}
            </p>
            <fieldset className="choice rv-continue__colors">
              <legend className="rv-continue__legend">{t("review.continueAs")}</legend>
              {[toMove, other(toMove)].map((c) => (
                <label key={c} className="choice__item">
                  <input type="radio" name="rv-continue-color" checked={color === c} onChange={() => setColor(c)} />
                  <span className="choice__face choice__face--color">
                    <span className={`swatch swatch--${c}`} aria-hidden="true" />
                    <span className="choice__title">{t(c === "white" ? "setup.color.white" : "setup.color.black")}</span>
                    {c === toMove && <span className="choice__hint rv-continue__hint">{t("review.continueToMove")}</span>}
                  </span>
                </label>
              ))}
            </fieldset>
            {failure && (
              <p className="rv-move__error" role="alert">
                {failure.text}{" "}
                {failure.gameId && (
                  <a className="rv-link" {...linkProps(paths.game(failure.gameId))}>
                    {t("error.open_active")}
                  </a>
                )}
              </p>
            )}
            <div className="rv-practice__actions">
              <button type="button" className="btn btn--primary" disabled={busy} onClick={start}>
                <IconPlay />
                {busy ? t("review.continueStarting") : t("review.continueStart")}
              </button>
              <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => setChooser(false)}>
                {t("review.cancel")}
              </button>
            </div>
          </div>
        ) : (
          <div className="rv-practice__actions">
            <button type="button" className="btn btn--primary" disabled={Boolean(live?.gameOver)} onClick={openChooser}>
              <IconPlay />
              {t("review.continue")}
            </button>
            <button type="button" className="btn btn--quiet" onClick={onBack}>
              {t("review.backToGame")}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
