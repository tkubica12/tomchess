import type { Analysis, CoachReview, GameState, Variant } from "../api/types";
import { IconDownload, IconRetry } from "../app/icons";
import { OUTCOME_KEY, STAMP_CLASS, outcomeOf, reasonText } from "../game/result";
import { t } from "../i18n";
import { ClassGlyph } from "./ClassGlyph";
import { CoachProse } from "./CoachProse";
import { CLASS_ORDER, classLabelKey, capitalize } from "./classes";
import { formatAccuracy } from "./evalFormat";

interface SummaryCardProps {
  game: GameState;
  analysis: Analysis;
  retrying: boolean;
  onRetryCoach: () => void;
  onShowVariant: (variant: Variant) => void;
  activeVariant: string | null;
  onDownload: () => void;
  /** Takes the review to a move the summary points at. */
  onShowMove: (ply: number) => void;
  /** The game move the board shows (0-based); null in a side line, an analysis or a practice. */
  activeMove: number | null;
}

export function Dots() {
  return (
    <span className="dots" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}

/** The review's front card: stamped result, opening, the coach's summary, then accuracy and verdict counts. */
export function SummaryCard({ game, analysis, retrying, onRetryCoach, onShowVariant, activeVariant, onDownload, onShowMove, activeMove }: SummaryCardProps) {
  const outcome = outcomeOf(game) ?? "aborted";
  const you = game.humanColor;
  const them = you === "white" ? "black" : "white";
  const score = game.result?.score && game.result.score !== "*" ? game.result.score : "–";
  return (
    <section className="card rv-card rv-summary" aria-labelledby="rv-summary-title">
      <span className="card__tab rv-tab">{score}</span>
      <div className="card__head rv-summary__head">
        <h2 id="rv-summary-title" className={activeVariant ? "card__title" : "sr-only"}>
          {t(activeVariant ? "review.original" : "review.summary")}
        </h2>
        {!activeVariant && (
          <>
            <span className={`stamp stamp--big ${STAMP_CLASS[outcome]}`}>{t(OUTCOME_KEY[outcome])}</span>
            <span className="rv-summary__reason">{reasonText(game.result?.reason)}</span>
          </>
        )}
      </div>
      <div className="rv-summary__body">
        {analysis.opening && (
          <p className="rv-opening">
            <span className="rv-opening__eco">{analysis.opening.eco}</span>
            <span className="rv-opening__name">{analysis.opening.name}</span>
          </p>
        )}

        {/* The coach's word first: for a beginner it matters more than any number below it. */}
        <CoachSummary
          coach={analysis.coach}
          retrying={retrying}
          onRetry={onRetryCoach}
          onShowVariant={onShowVariant}
          activeVariant={activeVariant}
          onShowMove={onShowMove}
          activeMove={activeMove}
        />

        <div className="rv-acc">
          <p className="rv-acc__caption" id="rv-acc-caption">
            {t("review.accuracy")}
          </p>
          <dl className="rv-acc__list" aria-labelledby="rv-acc-caption">
            <div className="rv-acc__side rv-acc__side--you">
              <dt>
                <i className={`rv-acc__piece rv-acc__piece--${you}`} aria-hidden="true" />
                {t("review.you")}
              </dt>
              <dd>{formatAccuracy(analysis.accuracy[you])}</dd>
            </div>
            <div className="rv-acc__side">
              <dt>
                <i className={`rv-acc__piece rv-acc__piece--${them}`} aria-hidden="true" />
                {t("review.opponent")}
              </dt>
              <dd>{formatAccuracy(analysis.accuracy[them])}</dd>
            </div>
          </dl>
        </div>

        <table className="rv-counts">
          <caption className="sr-only">{t("review.counts")}</caption>
          <thead>
            <tr>
              <th scope="col">
                <span className="sr-only">{t("review.counts")}</span>
              </th>
              <th scope="col">{t("review.you")}</th>
              <th scope="col">{t("review.opponent")}</th>
            </tr>
          </thead>
          <tbody>
            {/* Verdicts nobody earned are left out: ten rows of zeros say nothing. */}
            {CLASS_ORDER.filter((cls) => (analysis.counts[you]?.[cls] ?? 0) + (analysis.counts[them]?.[cls] ?? 0) > 0).map((cls) => {
              const mine = analysis.counts[you]?.[cls] ?? 0;
              const theirs = analysis.counts[them]?.[cls] ?? 0;
              return (
                <tr key={cls} className={`rv-counts__row rv-counts__row--${cls}`}>
                  <th scope="row">
                    <ClassGlyph cls={cls} />
                    {capitalize(t(classLabelKey(cls)))}
                  </th>
                  <td className={mine ? "" : "is-zero"}>{mine}</td>
                  <td className={theirs ? "" : "is-zero"}>{theirs}</td>
                </tr>
              );
            })}
          </tbody>
        </table>

        <button type="button" className="btn btn--quiet rv-summary__pgn" onClick={onDownload}>
          <IconDownload />
          {t("game.pgnLong")}
        </button>
      </div>
    </section>
  );
}

function CoachSummary({
  coach,
  retrying,
  onRetry,
  onShowVariant,
  activeVariant,
  onShowMove,
  activeMove,
}: {
  coach: CoachReview;
  retrying: boolean;
  onRetry: () => void;
  onShowVariant: (variant: Variant) => void;
  activeVariant: string | null;
  onShowMove: (ply: number) => void;
  activeMove: number | null;
}) {
  if (coach.status === "disabled" && !coach.summary) return null;
  return (
    <div className="rv-coach" aria-live="polite">
      <h3 className="rv-coach__title">{t("review.coach")}</h3>
      {coach.summary && <CoachProse text={coach.summary} onShow={onShowVariant} activeId={activeVariant} onShowMove={onShowMove} activePly={activeMove} />}
      {coach.status === "missing" ? (
        <p className="rv-coach__wait">
          <Dots />
          {t("review.coachLanguage")}
        </p>
      ) : (coach.status === "pending" || retrying) && !coach.summary ? (
        <p className="rv-coach__wait">
          <Dots />
          {t("review.coachPending")}
        </p>
      ) : coach.status === "error" || !coach.summary ? (
        <div className="rv-coach__error">
          <p>{t("review.coachError")}</p>
          <button type="button" className="btn btn--quiet" onClick={onRetry}>
            <IconRetry />
            {t("review.coachRetry")}
          </button>
        </div>
      ) : null}
    </div>
  );
}
