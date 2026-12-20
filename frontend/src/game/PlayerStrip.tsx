import type { Color } from "../api/types";
import { formatClock } from "../lib/clock";
import { t } from "../i18n";

interface PlayerStripProps {
  name: string;
  detail: string;
  color: Color;
  ms: number | null;
  running: boolean;
  low: boolean;
  thinking?: boolean;
  isYou?: boolean;
}

/**
 * A player's slot in the drawer. The clock is a small card: recessed while waiting, pulled
 * up and lit when its side is to move, red-ruled when time runs low.
 */
export function PlayerStrip({ name, detail, color, ms, running, low, thinking, isYou }: PlayerStripProps) {
  return (
    <div className={`player${isYou ? " player--you" : ""}`}>
      <span
        className={`player__piece player__piece--${color}`}
        aria-hidden="true"
        dangerouslySetInnerHTML={{ __html: `<span class="cg-wrap"><piece class="king ${color}"></piece></span>` }}
      />
      <div className="player__who">
        <span className="player__name">{name}</span>
        <span className="player__detail">
          {thinking ? (
            <span className="player__thinking">
              {t("game.thinking")}
              <span className="dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
            </span>
          ) : (
            detail
          )}
        </span>
      </div>
      {ms !== null && <ClockCard name={name} ms={ms} running={running} low={low} />}
    </div>
  );
}

interface ClockCardProps {
  name: string;
  ms: number;
  running: boolean;
  low: boolean;
  className?: string;
}

/** The clock card on its own, used beside the score sheet on wide screens. */
export function ClockCard({ name, ms, running, low, className }: ClockCardProps) {
  return (
    <div
      className={`clock${running ? " clock--running" : ""}${low ? " clock--low" : ""}${className ? ` ${className}` : ""}`}
      role="timer"
      aria-live="off"
      aria-label={`${name}: ${formatClock(ms)}${low ? `, ${t("game.lowTime")}` : ""}`}
    >
      {formatClock(ms)}
    </div>
  );
}
