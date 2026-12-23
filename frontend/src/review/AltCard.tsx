import type { ReactNode } from "react";
import type { Color } from "../api/types";
import { IconBranch, IconLast, IconRetry, IconUndo } from "../app/icons";
import { CoachFeed, CoachSwitch, type CoachedGame, type PromptView } from "../game/CoachCard";
import type { LiveCoach } from "../game/useLiveCoach";
import { figurine } from "../lib/chess";
import { t, tCode } from "../i18n";
import { Dots } from "./SummaryCard";
import { numberedLine, type Branch } from "./branch";
import { evalWords, formatEval } from "./evalFormat";
import type { LiveEval } from "./useLiveEval";

/** What the alternative game is waiting for, in the card's head. */
export type AltStatus =
  | { kind: "turn" }
  | { kind: "side"; white: boolean }
  | { kind: "thinking" }
  | { kind: "waking" }
  | { kind: "failed" }
  | { kind: "over"; text: string }
  | { kind: "browsing" };

interface AltCardProps {
  /** The game's position the alternative game starts from, and its moves as the coach labels them. */
  game: CoachedGame;
  branch: Branch;
  /** "after 12. ♘f3", or the "what if" question when the line starts with an opponent's move. */
  from: string;
  opponent: string | null;
  status: AltStatus;
  /** The side to move at the end of the line. */
  side: Color;
  respond: boolean;
  coach: LiveCoach;
  view: PromptView | null;
  canTakeBack: boolean;
  /** The engine's view of the position shown; read only while the player moves both sides. */
  live: LiveEval | null;
  evaluating: boolean;
  evalError: string | null;
  fen: string;
  onSeek: (cursor: number) => void;
  onTakeBack: () => void;
  onRetry: () => void;
  onRespond: (on: boolean) => void;
}

function statusText(status: AltStatus): ReactNode {
  switch (status.kind) {
    case "turn":
      return t("game.yourTurn");
    case "side":
      return t(status.white ? "alt.whiteToMove" : "alt.blackToMove");
    case "thinking":
      return (
        <>
          {t("alt.thinking")}
          <Dots />
        </>
      );
    case "waking":
      return (
        <>
          {t("alt.waking")}
          <Dots />
        </>
      );
    case "failed":
      return t("alt.failed");
    case "over":
      return status.text;
    case "browsing":
      return t("alt.browsing");
  }
}

/**
 * An alternative game played from the review: what it waits for, the coach's grades of the player's moves, the line
 * so far and the switches. Its state belongs in the head, the coach's words get the room.
 */
export function AltCard(props: AltCardProps) {
  const { game, branch, status, respond, coach, live } = props;
  const line = numberedLine(game.startFen, branch.moves, branch.sans);
  const best = live?.lines[0];
  const bestLine = best ? numberedLine(props.fen, best.pv.slice(0, 8), best.pvSan.slice(0, 8)) : [];
  const busy = status.kind === "thinking" || status.kind === "waking";

  return (
    <section className={`card rv-card rv-move rv-alt rv-alt--${status.kind}`} aria-labelledby="rv-alt-title">
      <span className="card__tab rv-tab rv-alt__tab">
        <IconBranch />
        {t("alt.title")}
      </span>
      <div className="card__head rv-alt__head">
        <h2 id="rv-alt-title" className="card__title rv-alt__status" aria-live="polite">
          <span className="sr-only">{t("alt.title")}: </span>
          {status.kind !== "over" && status.kind !== "browsing" && <span className={`swatch swatch--${props.side}`} aria-hidden="true" />}
          {statusText(status)}
        </h2>
        <div className="rv-alt__acts">
          {status.kind === "failed" && (
            <button type="button" className="btn btn--quiet rv-alt__act" onClick={props.onRetry}>
              <IconRetry />
              {t("alt.retry")}
            </button>
          )}
          {status.kind === "browsing" && (
            <button type="button" className="btn btn--quiet rv-alt__act" onClick={() => props.onSeek(branch.moves.length)}>
              <IconLast />
              {t("alt.toTip")}
            </button>
          )}
          <button type="button" className="btn btn--quiet rv-alt__act" disabled={!props.canTakeBack || busy} onClick={props.onTakeBack}>
            <IconUndo />
            {t("game.takeback")}
          </button>
        </div>
      </div>
      <p className="rv-alt__from">
        <span className="rv-alt__where">{props.from}</span>
        {props.opponent && <span className="rv-alt__who">{t("alt.opponent", { name: props.opponent })}</span>}
      </p>

      <CoachFeed game={game} coach={coach} view={props.view} empty={t("alt.coachEmpty")} />

      {branch.moves.length > 0 && (
        <ol className="rv-line rv-alt__line" aria-label={t("alt.line")}>
          <li>
            <button type="button" className="rv-line__start" aria-current={branch.cursor === 0 ? "true" : undefined} onClick={() => props.onSeek(0)}>
              ⌂<span className="sr-only">{t("alt.branchPoint")}</span>
            </button>
          </li>
          {line.map((item, i) => (
            <li key={i}>
              {item.prefix && <span className="vline__no">{item.prefix}</span>}
              <button type="button" className="rv-line__move san" aria-current={branch.cursor === i + 1 ? "true" : undefined} onClick={() => props.onSeek(i + 1)}>
                {figurine(item.san)}
              </button>
            </li>
          ))}
        </ol>
      )}

      {!respond && (
        <div className="rv-engine rv-alt__engine" aria-live="polite">
          <div className="rv-engine__score">
            {live ? (
              <>
                <span className="rv-engine__words">{evalWords(live.eval)}</span>
                <span className="rv-engine__value">({formatEval(live.eval)})</span>
              </>
            ) : (
              <span className="rv-engine__value">–</span>
            )}
            {props.evaluating && (
              <span className="rv-engine__busy">
                <Dots />
                {t("review.evaluating")}
              </span>
            )}
          </div>
          {props.evalError && !props.evaluating ? (
            <p className="rv-move__error">{tCode("error", props.evalError, "error.generic")}</p>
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
      )}

      <div className="rv-alt__foot">
        <div className="rv-alt__switches">
          <label className="toggle">
            <input type="checkbox" checked={respond} onChange={(event) => props.onRespond(event.target.checked)} />
            <span>{t("alt.respond")}</span>
          </label>
          <CoachSwitch coach={coach} />
        </div>
        <p className="rv-alt__note">{t("alt.freePlay")}</p>
      </div>
    </section>
  );
}
