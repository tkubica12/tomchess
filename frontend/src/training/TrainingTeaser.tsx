import type { TrainingState } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t, tPlural } from "../i18n";
import { planProgress } from "./model";

/** Home card: how far today's training is, the streak, and the way in. */
export function TrainingTeaser({ state }: { state: TrainingState }) {
  const { done, total } = planProgress(state.daily);
  const { streak } = state.progress;
  const complete = state.daily.complete && total > 0;
  const cta = complete ? t("home.train.done") : done > 0 ? t("home.train.go") : t("home.train.start");

  return (
    <a className="card card--plain teaser teaser--train" {...linkProps(paths.training())}>
      <span className="card__tab card__tab--train">{t("nav.training")}</span>
      <span className="teaser__figure">
        {total > 0 ? (
          <span className="teaser__number" aria-label={t("training.daily.countLabel", { done, total })}>
            {done}
            <span className="teaser__of">/{total}</span>
          </span>
        ) : (
          <span className="teaser__number teaser__number--xp">{t("training.level", { level: state.progress.level })}</span>
        )}
      </span>
      <span className="teaser__text">
        <span className="teaser__weak">{t("home.train.title")}</span>
        <span className="teaser__meta">
          {total > 0 ? (
            <span className="teaser__plan" aria-hidden="true">
              {Array.from({ length: total }, (_, i) => (
                <span key={i} className={i < done ? "teaser__dot is-done" : "teaser__dot"} />
              ))}
            </span>
          ) : (
            t("home.train.empty")
          )}
          {streak.current > 0 && <span>{t("home.train.streak", { days: tPlural("training.days", streak.current) })}</span>}
        </span>
      </span>
      <span className={complete ? "teaser__cta is-done" : "teaser__cta"}>{cta}</span>
    </a>
  );
}
