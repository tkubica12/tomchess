import { useEffect, useRef, useState } from "react";
import type { CoachText, GameState, LivePrompt } from "../api/types";
import { t } from "../i18n";
import { CoachProse } from "../review/CoachProse";
import { ClassGlyph } from "../review/ClassGlyph";
import { capitalize, classLabelKey } from "../review/classes";
import { Dots } from "../review/SummaryCard";
import { badgeTarget, moveLabel } from "./liveCoach";
import type { LiveCoach, Revealed, ShownComment } from "./useLiveCoach";

const prose = (text: string): CoachText => ({ text, variants: [] });

/** Where the prompt's position is: right after the player's move or right before it, and whether it is shown. */
export interface PromptView {
  after: boolean;
  shown: boolean;
  live: boolean;
  show: () => void;
  back: () => void;
}

/**
 * Training-game sidebar card: the grade of the player's latest move, large and at once, then with the
 * switch on the coach's short note and, for a miss, a question with a hint and the solution on demand.
 * Older moves (up to three in all) stay compact and dimmed below it.
 */
export function CoachCard({ state, coach, view = null }: { state: GameState; coach: LiveCoach; view?: PromptView | null }) {
  const { enabled, thinking, comments, error } = coach;
  const label = (ply: number) => {
    const san = state.moves[ply]?.san;
    return san ? moveLabel(state.startFen, ply, san) : "";
  };
  // Only the grade of the move on the board now is news; an older one waits in the compact list.
  const fresh = badgeTarget(state.moves, comments);

  return (
    <section className="card live" aria-labelledby="live-title">
      <div className="card__head live__head">
        <h2 className="card__title" id="live-title">
          {t("live.tab")}
        </h2>
        <label className="toggle live__switch">
          <input type="checkbox" checked={enabled} onChange={(event) => coach.setEnabled(event.target.checked)} />
          <span>{t("live.switch")}</span>
        </label>
      </div>

      <div className="live__body" aria-live="polite">
        {thinking && (
          <p className="live__thinking">
            <span className="live__move">{label(thinking.ply)}</span>
            <span>{t("live.thinking")}</span>
            <Dots />
          </p>
        )}
        {error && <p className="live__error">{error}</p>}
        {comments.length > 0 ? (
          <ol className="live__list" aria-label={t("live.list")}>
            {comments.map((item) =>
              item === fresh ? (
                <FreshItem key={`${item.ply}-${item.uci}`} item={item} label={label(item.ply)} coach={coach} view={view} />
              ) : (
                <li key={`${item.ply}-${item.uci}`} className={item.comment.tentative ? "live__item is-old live__item--tentative" : "live__item is-old"}>
                  <span className="live__move">
                    {item.comment.cls && <ClassGlyph cls={item.comment.cls} labelled />}
                    {label(item.ply)}
                  </span>
                  {enabled && item.comment.text && <CoachProse text={prose(item.comment.text)} />}
                </li>
              ),
            )}
          </ol>
        ) : (
          !thinking && !error && <p className="live__hint">{enabled ? t("live.empty") : t("live.off")}</p>
        )}
        {comments.length > 0 && !enabled && <p className="live__hint">{t("live.off")}</p>}
      </div>
    </section>
  );
}

/** The newest grade: a large glyph and the grade word first, then the note and the prompt. */
function FreshItem({ item, label, coach, view }: { item: ShownComment; label: string; coach: LiveCoach; view: PromptView | null }) {
  const { cls, tentative, text, prompt } = item.comment;
  const move = (
    <span className="live__move">
      {label}
      {cls && tentative && <span className="live__estimate">{t("live.estimate")}</span>}
    </span>
  );
  return (
    <li className="live__item live__item--fresh">
      {cls ? (
        <p className={tentative ? "live__grade live__grade--tentative" : `live__grade live__grade--${cls}`}>
          <span className="live__glyph">
            <ClassGlyph cls={cls} />
          </span>
          <span className="live__word">{capitalize(t(classLabelKey(cls)))}</span>
          {move}
        </p>
      ) : (
        move
      )}
      {coach.enabled && text && <CoachProse text={prose(text)} />}
      {coach.enabled && prompt && <Prompt prompt={prompt} revealed={coach.revealed} reveal={coach.reveal} view={view} />}
    </li>
  );
}

/**
 * A question first; the hint and then the solution only when the player asks for them. Opening either shows the
 * position the prompt is about (the bot may have replied since), with a one-click way back to the game.
 */
function Prompt({ prompt, revealed, reveal, view }: { prompt: LivePrompt; revealed: Revealed; reveal: LiveCoach["reveal"]; view: PromptView | null }) {
  const { hint, solution } = prompt;
  const hintRef = useRef<HTMLDivElement>(null);
  const solutionRef = useRef<HTMLDivElement>(null);
  // The pressed button disappears: keyboard focus moves to what it opened instead of falling to the page,
  // without scrolling the board away on a phone.
  const [focus, setFocus] = useState<keyof Revealed | null>(null);
  useEffect(() => {
    if (!focus) return;
    (focus === "hint" ? hintRef : solutionRef).current?.focus({ preventScroll: true });
    setFocus(null);
  }, [focus]);
  const open = (part: keyof Revealed) => {
    reveal(part);
    setFocus(part);
    if (view && !view.shown) view.show();
  };
  const canHint = Boolean(hint) && !revealed.hint && !revealed.solution;
  const canSolve = Boolean(solution) && !revealed.solution;
  const where = view && !view.shown ? (
    <button type="button" className="btn btn--quiet live__where" onClick={view.show}>
      {t(view.after ? "live.showAfter" : "live.showBefore")}
    </button>
  ) : view && !view.live ? (
    <button type="button" className="btn btn--quiet live__where" onClick={view.back}>
      {t("live.backToGame")}
    </button>
  ) : null;

  return (
    <div className="live__prompt">
      <div className="live__question">
        <CoachProse text={prose(prompt.question)} />
      </div>
      {hint && revealed.hint && (
        <div className="live__reveal" ref={hintRef} tabIndex={-1}>
          <p className="live__label">{t("live.hint")}</p>
          <CoachProse text={prose(hint)} />
        </div>
      )}
      {solution && revealed.solution && (
        <div className="live__reveal live__reveal--solution" ref={solutionRef} tabIndex={-1}>
          <p className="live__label">{t("live.solutionLabel")}</p>
          <CoachProse text={prose(solution.text)} />
        </div>
      )}
      {(canHint || canSolve || where) && (
        <div className="live__actions">
          {canHint && (
            <button type="button" className="btn btn--quiet" onClick={() => open("hint")}>
              {t("live.hint")}
            </button>
          )}
          {canSolve && (
            <button type="button" className="btn btn--quiet" onClick={() => open("solution")}>
              {t("live.solution")}
            </button>
          )}
          {where}
        </div>
      )}
    </div>
  );
}