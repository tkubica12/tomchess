import type { Hint, KeyMoment, TryResult } from "../api/types";
import { IconBoard, IconBranch, IconEye, IconRetry } from "../app/icons";
import { figurine, turnOf } from "../lib/chess";
import { t } from "../i18n";
import { HintBox } from "../training/HintBox";
import { ClassGlyph } from "./ClassGlyph";
import { tMove } from "./CoachProse";
import { Dots } from "./SummaryCard";
import { classLabelKey } from "./classes";
import { movePrefix } from "./branch";

export type PracticePhase = "hidden" | "await" | "checking" | "verdict";

interface PracticeCardProps {
  fen: string;
  kind: KeyMoment["kind"] | null;
  phase: PracticePhase;
  result: TryResult | null;
  error: string | null;
  onTry: () => void;
  onReveal: () => void;
  onShowSolution: () => void;
  onShowWhy: (() => void) | null;
  onCancel: () => void;
  /** Play an alternative game on from the move just tried. */
  onPlayOn?: (() => void) | null;
  /** On-click hints while trying (the card's own "Ukázat" is the step after them). */
  hints?: Hint[];
  onHint?: (hint: Hint) => void;
  loadHint?: (level: number) => Promise<Hint>;
}

/** "Find the move": the decision with its answer covered, then the verdict on your attempt. */
export function PracticeCard({ fen, kind, phase, result, error, onTry, onReveal, onShowSolution, onShowWhy, onCancel, onPlayOn, hints = [], onHint, loadHint }: PracticeCardProps) {
  const color = t(turnOf(fen) === "white" ? "review.toMove.white" : "review.toMove.black");
  const number = movePrefix(fen).replace(/\.$/, "");
  return (
    <section className="card rv-card rv-move rv-practice" aria-labelledby="rv-practice-title" aria-live="polite">
      <span className="card__tab rv-tab">{t("review.moveTab", { n: number })}</span>
      <div className="card__head">
        <h2 id="rv-practice-title" className="card__title">
          {kind ? t(`moment.${kind}`) : t("review.practiceMove")}
        </h2>
      </div>
      <div className="rv-practice__body">
        {phase === "hidden" && (
          <>
            <p className="rv-practice__q">{kind ? t(`moment.hint.${kind}`) : t("moment.hint.practice")}</p>
            <p className="rv-practice__sub">{t("review.findMove", { color })}</p>
            <div className="rv-practice__actions">
              <button type="button" className="btn btn--primary" onClick={onTry}>
                <IconBoard />
                {t("review.practiceMove")}
              </button>
              <button type="button" className="btn btn--quiet" onClick={onReveal}>
                <IconEye />
                {t("review.reveal")}
              </button>
            </div>
          </>
        )}

        {phase === "await" && (
          <>
            <p className="rv-practice__q">{t("review.findMove", { color })}</p>
            <p className="rv-practice__sub">{t("review.tryPrompt")}</p>
            {error && (
              <p className="rv-move__error" role="alert">
                {error}
              </p>
            )}
            {onHint && loadHint && <HintBox key={fen} hints={hints} onHint={onHint} load={loadHint} onReveal={onShowSolution} cost={t("hint.cost.xp")} />}
            <div className="rv-practice__actions">
              {!(onHint && loadHint) && (
                <button type="button" className="btn btn--quiet" onClick={onShowSolution}>
                  <IconEye />
                  {t("review.reveal")}
                </button>
              )}
              <button type="button" className="btn btn--quiet" onClick={onCancel}>
                {t("review.cancel")}
              </button>
            </div>
          </>
        )}

        {phase === "checking" && (
          <p className="rv-wait" role="status">
            <Dots />
            {t("review.tryChecking")}
          </p>
        )}

        {phase === "verdict" && result && (
          <>
            <div className={`rv-verdict rv-verdict--${result.accepted ? "yes" : "no"}`}>
              <span className="rv-verdict__glyph" aria-hidden="true">
                <ClassGlyph cls={result.cls} />
              </span>
              <p className="rv-verdict__text">
                {result.accepted ? t("review.tryGood") : t("review.tryNotYet", { cls: t(classLabelKey(result.cls)) })}
                {result.hinted && <span className="hint-chip">{t("hint.used")}</span>}
              </p>
              <span className="rv-verdict__move">
                <span className="san san--chip">{figurine(result.san)}</span>
              </span>
            </div>
            {result.accepted && result.best && result.best.uci && result.best.san !== result.san && (
              <p className="rv-practice__sub">{tMove("review.tryBest", figurine(result.best.san))}</p>
            )}
            <div className="rv-practice__actions">
              {result.accepted ? (
                <button type="button" className="btn btn--primary" onClick={onCancel}>
                  {t("review.backToGame")}
                </button>
              ) : (
                <>
                  <button type="button" className="btn btn--primary" onClick={onTry}>
                    <IconRetry />
                    {t("review.tryAgain")}
                  </button>
                  <button type="button" className="btn btn--quiet" onClick={onShowSolution}>
                    <IconEye />
                    {t("review.reveal")}
                  </button>
                  {onShowWhy && (
                    <button type="button" className="btn btn--quiet" onClick={onShowWhy}>
                      {t("review.showWhy")}
                    </button>
                  )}
                </>
              )}
              {onPlayOn && (
                <button type="button" className="btn btn--quiet" onClick={onPlayOn}>
                  <IconBranch />
                  {t("alt.playOn")}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
