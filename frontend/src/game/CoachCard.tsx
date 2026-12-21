import type { GameState } from "../api/types";
import { t } from "../i18n";
import { CoachProse } from "../review/CoachProse";
import { ClassGlyph } from "../review/ClassGlyph";
import { Dots } from "../review/SummaryCard";
import { moveLabel } from "./liveCoach";
import type { LiveCoach } from "./useLiveCoach";

/** Training-game sidebar card: the comment switch and the last few short comments, newest first. */
export function CoachCard({ state, coach }: { state: GameState; coach: LiveCoach }) {
  const { enabled, thinking, comments, error } = coach;
  const label = (ply: number) => {
    const san = state.moves[ply]?.san;
    return san ? moveLabel(state.startFen, ply, san) : "";
  };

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
        {enabled && thinking && (
          <p className="live__thinking">
            <span className="live__move">{label(thinking.ply)}</span>
            <span>{t("live.thinking")}</span>
            <Dots />
          </p>
        )}
        {error && <p className="live__error">{error}</p>}
        {comments.length > 0 ? (
          <ol className="live__list" aria-label={t("live.list")}>
            {comments.map((item, i) => (
              <li key={`${item.ply}-${item.uci}`} className={i === 0 && enabled ? "live__item" : "live__item is-old"}>
                <span className="live__move">
                  {item.comment.cls && <ClassGlyph cls={item.comment.cls} labelled />}
                  {label(item.ply)}
                  {i === 0 && item.comment.cls && <span className="live__estimate">{t("live.estimate")}</span>}
                </span>
                <CoachProse text={{ text: item.comment.text, variants: [] }} />
              </li>
            ))}
          </ol>
        ) : (
          !thinking && !error && <p className="live__hint">{enabled ? t("live.empty") : t("live.off")}</p>
        )}
      </div>
    </section>
  );
}
