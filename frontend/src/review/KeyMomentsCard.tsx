import type { Analysis } from "../api/types";
import { IconBoard } from "../app/icons";
import { t } from "../i18n";
import { ClassGlyph } from "./ClassGlyph";
import { movePrefix } from "./branch";

interface KeyMomentsCardProps {
  analysis: Analysis;
  /** Index of the moment's decision currently on the board, if any. */
  activePly: number | null;
  onOpen: (ply: number) => void;
  onTry: (ply: number) => void;
}

/** Up to three decisions worth another look; the answer stays hidden until asked for. */
export function KeyMomentsCard({ analysis, activePly, onOpen, onTry }: KeyMomentsCardProps) {
  return (
    <section className="card rv-card rv-moments" aria-labelledby="rv-moments-title">
      <div className="card__head">
        <h2 id="rv-moments-title" className="card__title">
          {t("review.moments")}
        </h2>
      </div>
      {analysis.keyMoments.length === 0 ? (
        <p className="rv-moments__empty">{t("review.momentsEmpty")}</p>
      ) : (
        <ol className="rv-moments__list">
          {analysis.keyMoments.map((moment) => {
            const position = analysis.positions[moment.ply];
            const number = position ? movePrefix(position.fen).replace(/\.$/, "") : "";
            return (
              <li key={`${moment.ply}-${moment.kind}`} className={`rv-moment rv-moment--${moment.kind}`}>
                <button
                  type="button"
                  className="rv-moment__open"
                  aria-current={activePly === moment.ply ? "true" : undefined}
                  onClick={() => onOpen(moment.ply)}
                >
                  <span className="rv-moment__mark" aria-hidden="true">
                    <ClassGlyph cls={moment.cls} />
                  </span>
                  <span className="rv-moment__text">
                    <span className="rv-moment__kind">{t(`moment.${moment.kind}`)}</span>
                    <span className="rv-moment__where">{t("review.moveTab", { n: number })}</span>
                  </span>
                </button>
                <button type="button" className="btn btn--quiet rv-moment__try" onClick={() => onTry(moment.ply)}>
                  <IconBoard />
                  {t("review.practiceMove")}
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
