import { useEffect, useRef, useState } from "react";
import type { CoachText, GameState, LivePrompt } from "../api/types";
import { t } from "../i18n";
import { CoachProse } from "../review/CoachProse";
import { ClassGlyph } from "../review/ClassGlyph";
import { capitalize, classLabelKey } from "../review/classes";
import { Dots } from "../review/SummaryCard";
import { badgeTarget, gradeLook, moveLabel } from "./liveCoach";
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
                <OldItem key={`${item.ply}-${item.uci}`} item={item} label={label(item.ply)} enabled={enabled} />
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

/** An older grade, compact and dimmed; still "…" while its confirmation has not come. */
function OldItem({ item, label, enabled }: { item: ShownComment; label: string; enabled: boolean }) {
  const { cls, text } = item.comment;
  const look = gradeLook(item.comment);
  return (
    <li className={look === "final" ? "live__item is-old" : "live__item is-old live__item--estimate"}>
      <span className="live__move">
        {cls && look !== "pending" && <ClassGlyph cls={cls} labelled />}
        {cls && look === "pending" && <Checking />}
        {label}
      </span>
      {enabled && look !== "pending" && text && <CoachProse text={prose(text)} />}
    </li>
  );
}

/** A grade being checked: "…" with a spoken label, no word and no colour. */
function Checking() {
  return (
    <span className="live__checking">
      <span aria-hidden="true">…</span>
      <span className="sr-only">{t("live.checking")}</span>
    </span>
  );
}

/**
 * The newest grade: a large glyph and the grade word first, then the note and the prompt. An estimate whose sign is
 * clear says so ("preliminary"); one too close to call shows only "…" until the confirmation comes.
 */
function FreshItem({ item, label, coach, view }: { item: ShownComment; label: string; coach: LiveCoach; view: PromptView | null }) {
  const { cls, text, prompt } = item.comment;
  const look = gradeLook(item.comment);
  const move = (
    <span className="live__move">
      {label}
      {cls && look === "preliminary" && <span className="live__estimate">{t("live.estimate")}</span>}
    </span>
  );
  const speaks = coach.enabled && look !== "pending";
  return (
    <li className="live__item live__item--fresh">
      {cls && look === "pending" ? (
        <p className="live__grade live__grade--pending">
          <span className="live__glyph" aria-hidden="true">
            …
          </span>
          <span className="live__word">{t("live.checking")}</span>
          {move}
        </p>
      ) : cls ? (
        <p className={`live__grade live__grade--${cls}${look === "preliminary" ? " live__grade--preliminary" : ""}`}>
          <span className="live__glyph">
            <ClassGlyph cls={cls} />
          </span>
          <span className="live__word">{capitalize(t(classLabelKey(cls)))}</span>
          {move}
        </p>
      ) : (
        move
      )}
      {speaks && text && <CoachProse text={prose(text)} />}
      {speaks && prompt && <Prompt prompt={prompt} revealed={coach.revealed} reveal={coach.reveal} view={view} />}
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
          {solution.line && (
            <div className="live__line">
              <CoachProse text={prose(solution.line)} />
            </div>
          )}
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