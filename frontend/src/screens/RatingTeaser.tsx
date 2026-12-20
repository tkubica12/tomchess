import type { ProfileResponse } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { t, tPlural } from "../i18n";
import { Spark } from "./ProfileCharts";
import { primaryRating, rankMotifs } from "./profileModel";

/** Home card: the current TomChess rating and the top weakness, leading to the profile. */
export function RatingTeaser({ profile }: { profile: ProfileResponse }) {
  const main = primaryRating(profile.ratings);
  if (!main) return null;
  const weak = rankMotifs(profile.motifs).find((m) => m.rate.enough);
  return (
    <a className="card card--plain teaser" {...linkProps(paths.profile())}>
      <span className="card__tab card__tab--profile">{t("profile.rating.tab")}</span>
      <span className="teaser__figure">
        <span className="teaser__number">{main.rating}</span>
        {!main.provisional && <span className="teaser__rd">± {main.rd}</span>}
      </span>
      <span className="teaser__text">
        <span className="teaser__meta">
          {t(`tc.${main.timeClass}`)} · {tPlural("profile.rating.games", main.games)}
          {main.provisional && <span className="stamp stamp--void teaser__stamp">{t("profile.rating.provisional")}</span>}
        </span>
        {weak && (
          <span className="teaser__weak">
            <span className="teaser__weak-label">{t("profile.rating.teaser")}:</span> {t(`motif.${weak.code}`)}
          </span>
        )}
      </span>
      {main.history.length > 1 && (
        <Spark
          className="teaser__spark"
          width={120}
          height={40}
          values={main.history.map((p) => p.rating)}
          label={t("profile.rating.history", {
            from: main.history[0].rating,
            to: main.history[main.history.length - 1].rating,
            n: main.history.length,
          })}
        />
      )}
    </a>
  );
}
