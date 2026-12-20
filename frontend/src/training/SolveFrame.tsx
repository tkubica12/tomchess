import type { ReactNode } from "react";
import { IconBack } from "../app/icons";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";

interface SolveFrameProps {
  pill: string;
  meta?: ReactNode;
  /** Above the board (the rush clock). */
  strip?: ReactNode;
  board: ReactNode;
  /** One sentence under the board, shown only on a phone where the card falls below the fold. */
  caption?: ReactNode;
  side: ReactNode;
  className?: string;
  busy?: boolean;
  /** Where the back arrow leads (the training page by default). */
  back?: string;
  backLabel?: string;
}

/** Board on the left, one card beside it; on a phone the card follows the board. */
export function SolveFrame({ pill, meta, strip, board, caption, side, className = "", busy, back = paths.training(), backLabel = t("training.back") }: SolveFrameProps) {
  return (
    <div className={`solve ${className}`} aria-busy={busy || undefined}>
      <header className="solve__bar">
        <a className="btn btn--quiet btn--icon" aria-label={backLabel} {...linkProps(back)}>
          <IconBack />
        </a>
        <div className="solve__title">
          <h1 className="solve__pill">{pill}</h1>
          {meta && <span className="solve__meta">{meta}</span>}
        </div>
      </header>
      <div className="solve__stage">
        {strip}
        {board}
        {caption && (
          <p className="solve__caption" aria-live="polite">
            {caption}
          </p>
        )}
      </div>
      <div className="solve__side">{side}</div>
    </div>
  );
}
