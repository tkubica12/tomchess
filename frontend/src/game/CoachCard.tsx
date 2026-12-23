import { type RefObject, useEffect, useRef, useState } from "react";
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

/** The moves a coach feed labels its grades with. */
export type CoachedGame = Pick<GameState, "moves" | "startFen">;

/**
 * Training-game sidebar card: the grade of the player's latest move, large and at once, then with the
 * switch on the coach's short note and, for a miss, a question with a hint and the solution on demand.
 * Older moves (up to three in all) stay compact and dimmed below it.
 */
export function CoachCard({ state, coach, view = null }: { state: CoachedGame; coach: LiveCoach; view?: PromptView | null }) {
  return (
    <section className="card live" aria-labelledby="live-title">
      <div className="card__head live__head">
        <h2 className="card__title" id="live-title">
          {t("live.tab")}
        </h2>
        <CoachSwitch coach={coach} />
      </div>
      <CoachFeed game={state} coach={coach} view={view} />
    </section>
  );
}

/** The switch of the coach's short notes; the grades come either way. */
export function CoachSwitch({ coach, label = t("live.switch") }: { coach: LiveCoach; label?: string }) {
  return (
    <label className="toggle live__switch">
      <input type="checkbox" checked={coach.enabled} onChange={(event) => coach.setEnabled(event.target.checked)} />
      <span>{label}</span>
    </label>
  );
}

/**
 * The coach's grades with their notes and prompt, and the prompt's buttons in a footer after them: the body of the
 * training game's card and of an alternative game's card in the review.
 */
export function CoachFeed({ game, coach, view = null, empty, playerLabel }: {
  game: CoachedGame; coach: LiveCoach; view?: PromptView | null; empty?: string; playerLabel?: string;
}) {
  const { enabled, thinking, comments, error } = coach;
  const label = (ply: number) => {
    const san = game.moves[ply]?.san;
    if (!san) return "";
    const move = moveLabel(game.startFen, ply, san);
    return playerLabel ? `${playerLabel}: ${move}` : move;
  };
  // Only the grade of the move on the board now is news; an older one waits in the compact list.
  const fresh = badgeTarget(game.moves, comments);
  const prompt = fresh && enabled && gradeLook(fresh.comment) !== "pending" ? fresh.comment.prompt ?? null : null;
  const reveal = usePromptReveal(coach, view);

  return (
    <>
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
                <FreshItem key={`${item.ply}-${item.uci}`} item={item} label={label(item.ply)} enabled={enabled} reveal={reveal} revealed={coach.revealed} />
              ) : (
                <OldItem key={`${item.ply}-${item.uci}`} item={item} label={label(item.ply)} enabled={enabled} />
              ),
            )}
          </ol>
        ) : (
          !thinking && !error && <p className="live__hint">{enabled ? empty ?? t("live.empty") : t("live.off")}</p>
        )}
        {comments.length > 0 && !enabled && <p className="live__hint">{t("live.off")}</p>}
      </div>
      {prompt && <PromptActions prompt={prompt} revealed={coach.revealed} reveal={reveal} view={view} />}
    </>
  );
}

interface PromptReveal {
  itemRef: RefObject<HTMLLIElement | null>;
  hintRef: RefObject<HTMLDivElement | null>;
  solutionRef: RefObject<HTMLDivElement | null>;
  open: (part: keyof Revealed) => void;
  show: () => void;
}

/** Where a phone pins the board above the card while a prompt's position is read (screens.css). */
export const PINNED_BOARD = "(max-width: 900px) and (min-height: 700px)";
/** Room kept between the pinned block or the screen's edge and what is brought into view, in pixels. */
const ROOM = 8;

/**
 * After a phone unpins the board (the prompt closed: back to the game or a move played), the page may still be
 * scrolled to where the card was read, leaving the board's top rows off screen just when it is the player's turn.
 * Scrolls back so the whole playing area, the opponent's strip included, starts in view.
 */
export function restoreBoardView(main: HTMLElement | null) {
  if (!main || typeof window.matchMedia !== "function" || !window.matchMedia(PINNED_BOARD).matches) return;
  const top = main.getBoundingClientRect().top;
  if (top < 0) window.scrollBy?.({ top: top - ROOM });
}

/** The bottom of the board and status line a phone pins at the top of the screen, or null where nothing is pinned. */
function pinnedBottom(): number | null {
  if (typeof window.matchMedia !== "function" || !window.matchMedia(PINNED_BOARD).matches) return null;
  const status = document.querySelector<HTMLElement>(".game--prompt .game__status");
  if (!status) return null;
  const top = Number.parseFloat(getComputedStyle(status).top);
  return Number.isFinite(top) ? top + status.offsetHeight : null;
}

/**
 * Brings the newest grade into view under the pinned board when the card fits there, its buttons too; the box just
 * opened always comes first, right under the board if the card is too long. Beside the board (no pin) the box only
 * scrolls into view within the card.
 */
function bringIntoView(item: HTMLElement, box: HTMLElement | null) {
  const pin = pinnedBottom();
  if (pin === null) {
    box?.scrollIntoView?.({ block: "nearest" });
    return;
  }
  const first = pin + ROOM;
  const last = window.innerHeight - ROOM;
  const foot = item.closest(".live")?.querySelector(".live__foot");
  let delta = item.getBoundingClientRect().top - first;
  if (foot) delta = Math.max(delta, foot.getBoundingClientRect().bottom - last);
  if (box) delta = Math.min(delta, box.getBoundingClientRect().top - first);
  if (Math.abs(delta) >= 1) window.scrollBy?.({ top: delta });
}

/**
 * Opening the hint or the solution shows the prompt's position and brings the opened box into view: on a phone right
 * under the pinned board with the grade above it when there is room, beside the board within the card. The pressed
 * button disappears, so keyboard focus moves to what it opened instead of falling to the page. Showing the position
 * alone brings the grade under the pinned board in the same way.
 */
function usePromptReveal(coach: LiveCoach, view: PromptView | null): PromptReveal {
  const itemRef = useRef<HTMLLIElement>(null);
  const hintRef = useRef<HTMLDivElement>(null);
  const solutionRef = useRef<HTMLDivElement>(null);
  const [focus, setFocus] = useState<keyof Revealed | "item" | null>(null);
  useEffect(() => {
    if (!focus) return;
    const box = focus === "item" ? null : (focus === "hint" ? hintRef : solutionRef).current;
    setFocus(null);
    box?.focus({ preventScroll: true });
    if (itemRef.current) bringIntoView(itemRef.current, box);
  }, [focus]);
  const open = (part: keyof Revealed) => {
    coach.reveal(part);
    setFocus(part);
    if (view && !view.shown) view.show();
  };
  const show = () => {
    if (!view) return;
    view.show();
    setFocus("item");
  };
  return { itemRef, hintRef, solutionRef, open, show };
}

/** An older grade, compact and dimmed; an estimate says so as the newest does, and one too close to call stays "…". */
function OldItem({ item, label, enabled }: { item: ShownComment; label: string; enabled: boolean }) {
  const { cls, text } = item.comment;
  const look = gradeLook(item.comment);
  return (
    <li className="live__item is-old">
      <span className="live__move">
        {cls && look !== "pending" && <ClassGlyph cls={cls} labelled />}
        {cls && look === "pending" && <Checking />}
        {label}
        {cls && look === "preliminary" && <span className="live__estimate">{t("live.estimate")}</span>}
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
function FreshItem({ item, label, enabled, reveal, revealed }: { item: ShownComment; label: string; enabled: boolean; reveal: PromptReveal; revealed: Revealed }) {
  const { cls, text, prompt } = item.comment;
  const look = gradeLook(item.comment);
  const move = (
    <span className="live__move">
      {label}
      {cls && look === "preliminary" && <span className="live__estimate">{t("live.estimate")}</span>}
    </span>
  );
  const speaks = enabled && look !== "pending";
  return (
    <li className="live__item live__item--fresh" ref={reveal.itemRef}>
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
      {speaks && prompt && <PromptBody prompt={prompt} revealed={revealed} reveal={reveal} />}
    </li>
  );
}

/** A question first; the hint and then the solution only once the player asks for them in the card's footer. */
function PromptBody({ prompt, revealed, reveal }: { prompt: LivePrompt; revealed: Revealed; reveal: PromptReveal }) {
  const { hint, solution } = prompt;
  return (
    <div className="live__prompt">
      <div className="live__question">
        <CoachProse text={prose(prompt.question)} />
      </div>
      {hint && revealed.hint && (
        <div className="live__reveal" ref={reveal.hintRef} tabIndex={-1}>
          <p className="live__label">{t("live.hint")}</p>
          <CoachProse text={prose(hint)} />
        </div>
      )}
      {solution && revealed.solution && (
        <div className="live__reveal live__reveal--solution" ref={reveal.solutionRef} tabIndex={-1}>
          <p className="live__label">{t("live.solutionLabel")}</p>
          <CoachProse text={prose(solution.text)} />
          {solution.line && (
            <div className="live__line">
              <CoachProse text={prose(solution.line)} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * The prompt's buttons sit in the card's footer, outside the part that scrolls, so the next step and the way back to
 * the game never slip out of sight. Opening the hint or the solution shows the position the prompt is about (the bot
 * may have replied since).
 */
function PromptActions({ prompt, revealed, reveal, view }: { prompt: LivePrompt; revealed: Revealed; reveal: PromptReveal; view: PromptView | null }) {
  const canHint = Boolean(prompt.hint) && !revealed.hint && !revealed.solution;
  const canSolve = Boolean(prompt.solution) && !revealed.solution;
  const where = view && !view.shown ? (
    <button type="button" className="btn btn--quiet live__where" onClick={reveal.show}>
      {t(view.after ? "live.showAfter" : "live.showBefore")}
    </button>
  ) : view && !view.live ? (
    <button type="button" className="btn btn--quiet live__where" onClick={view.back}>
      {t("live.backToGame")}
    </button>
  ) : null;
  if (!canHint && !canSolve && !where) return null;
  return (
    <div className="live__foot live__actions">
      {canHint && (
        <button type="button" className="btn btn--quiet" onClick={() => reveal.open("hint")}>
          {t("live.hint")}
        </button>
      )}
      {canSolve && (
        <button type="button" className="btn btn--quiet" onClick={() => reveal.open("solution")}>
          {t("live.solution")}
        </button>
      )}
      {where}
    </div>
  );
}