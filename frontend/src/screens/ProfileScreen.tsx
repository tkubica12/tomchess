import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { ImportStatus, MotifStat, ProfileResponse, RatingState, Rate } from "../api/types";
import { figurine } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { formatDate, t, tPlural } from "../i18n";
import { formatAccuracy, percent } from "../review/evalFormat";
import { ImportCard } from "./ImportCard";
import { ShareBar, Spark } from "./ProfileCharts";
import { TIME_CLASS_ORDER, isEmptyProfile, primaryRating, rankMotifs, ratePercent } from "./profileModel";

type Load<T> = { kind: "loading" } | { kind: "error" } | { kind: "ready"; value: T };

const tabStyle = (color: string) => ({ "--tab-color": `var(--tab-${color})`, "--tab-color-ink": `var(--tab-${color}-ink)` }) as React.CSSProperties;

export function ProfileScreen() {
  const [profile, setProfile] = useState<Load<ProfileResponse>>({ kind: "loading" });
  const [imports, setImports] = useState<ImportStatus | null>(null);

  const load = useCallback(() => {
    let cancelled = false;
    api.profile().then(
      (value) => !cancelled && setProfile({ kind: "ready", value }),
      () => !cancelled && setProfile((p) => (p.kind === "ready" ? p : { kind: "error" })),
    );
    api.imports().then(
      (res) => !cancelled && setImports(res.chesscom),
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => load(), [load]);

  const onImported = (status: ImportStatus) => {
    setImports(status);
    load();
  };

  const data = profile.kind === "ready" ? profile.value : null;
  const empty = data ? isEmptyProfile(data) : false;

  return (
    <main className="page profile">
      <div className="page__head">
        <h1 className="page__title">{t("profile.title")}</h1>
        <p className="page__lead">{data && !empty ? sampleLine(data) : t("profile.lead")}</p>
      </div>

      {profile.kind === "loading" && <div className="rows rows--loading" aria-busy="true" aria-label={t("profile.loading")} />}
      {profile.kind === "error" && (
        <p className="notice notice--error" role="alert">
          {t("error.generic")}
        </p>
      )}

      {data && empty && (
        <div className="profile__grid profile__grid--empty">
          <section className="card profile__card pf-empty" aria-labelledby="pf-empty-title">
            <span className="card__tab" style={tabStyle("profile")}>
              {t("profile.rating.tab")}
            </span>
            <div className="card__head">
              <h2 className="card__title" id="pf-empty-title">
                {t("profile.empty.title")}
              </h2>
            </div>
            <div className="card__body pf-empty__body">
              <p>{t("profile.empty.text")}</p>
              <a className="btn btn--primary" {...linkProps(paths.setup("rated"))}>
                {t("profile.empty.play")}
              </a>
            </div>
          </section>
          <ImportCard status={imports} onImported={onImported} />
        </div>
      )}

      {data && !empty && (
        <div className="profile__grid">
          <div className="profile__col profile__col--a">
            <RatingCard profile={data} />
            <TrendCard profile={data} />
            <ImportCard status={imports} onImported={onImported} />
          </div>
          <div className="profile__col profile__col--b">
            <WeaknessCard motifs={data.motifs} />
            <PhasesCard profile={data} />
            <OpeningsCard openings={data.openings} />
          </div>
        </div>
      )}
    </main>
  );
}

function sampleLine(data: ProfileResponse): string {
  const { games, analysed, since } = data.sample;
  const count =
    analysed === games
      ? tPlural("profile.sample.all", games)
      : t("profile.sample.some", { games: tPlural("profile.sample.games", games), analysed: tPlural("profile.sample.analysed", analysed) });
  return since ? t("profile.sample", { count, since: formatDate(since) }) : t("profile.sampleNoDate", { count });
}

// ------------------------------------------------------------------------------------------------ rating

function RatingCard({ profile }: { profile: ProfileResponse }) {
  const main = primaryRating(profile.ratings);
  const others = TIME_CLASS_ORDER.map((tc) => profile.ratings.find((r) => r.timeClass === tc)).filter(
    (r): r is RatingState => Boolean(r) && r !== main,
  );
  const external = profile.external
    ? TIME_CLASS_ORDER.filter((tc) => profile.external?.ratings[tc] !== undefined)
        .map((tc) => `${t(`tc.${tc}`)} ${profile.external?.ratings[tc]}`)
        .join(" · ")
    : "";

  return (
    <section className="card profile__card pf-rating" aria-labelledby="pf-rating-title">
      <span className="card__tab" style={tabStyle("profile")}>
        {t("profile.rating.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-rating-title">
          {t("profile.rating.title")}
        </h2>
        {main && <span className="pf-rating__tc">{t(`tc.${main.timeClass}`)}</span>}
      </div>
      <div className="card__body pf-rating__body">
        {main ? (
          <>
            <div className="pf-rating__figure">
              <span className="pf-rating__number">{main.rating}</span>
              {/* A provisional estimate says so in words; the ± uncertainty is shown once it has settled. */}
              {main.provisional ? (
                <span className="stamp stamp--void pf-rating__stamp">{t("profile.rating.provisional")}</span>
              ) : (
                <span className="pf-rating__rd" aria-label={t("profile.rating.rdLabel", { rd: main.rd })}>
                  {t("profile.rating.rd", { rd: main.rd })}
                </span>
              )}
            </div>
            <p className="pf-rating__games">{tPlural("profile.rating.games", main.games)}</p>
            {main.history.length > 1 && (
              <Spark
                className="pf-rating__spark"
                values={main.history.map((p) => p.rating)}
                marks={main.history.map((p) => `is-${p.result}`)}
                label={t("profile.rating.history", {
                  from: main.history[0].rating,
                  to: main.history[main.history.length - 1].rating,
                  n: main.history.length,
                })}
              />
            )}
          </>
        ) : (
          <p className="pf-rating__games">{t("profile.rating.none")}</p>
        )}
        <p className="pf-note">{t("profile.rating.explain")}</p>
        {(others.length > 0 || external) && (
          <dl className="pf-rating__more">
            {others.map((r) => (
              <div key={r.timeClass}>
                <dt>{t(`tc.${r.timeClass}`)}</dt>
                <dd>
                  {r.rating}
                  <span className="pf-rating__more-rd">
                    {r.provisional ? ` · ${t("profile.rating.provisional").toLowerCase()}` : ` ± ${r.rd}`}
                  </span>
                </dd>
              </div>
            ))}
            {external && (
              <div className="pf-rating__ext">
                <dt>chess.com</dt>
                <dd>{external}</dd>
              </div>
            )}
          </dl>
        )}
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ weaknesses

function rateText(motif: MotifStat): string {
  const { count, of } = motif.rate;
  if (motif.kind === "allowed") return t(of === 1 ? "profile.weak.allowedOne" : "profile.weak.allowed", { count, of });
  return t(of === 1 ? "profile.weak.missedOne" : "profile.weak.missed", { count, of });
}

function WeaknessCard({ motifs }: { motifs: MotifStat[] }) {
  const ranked = rankMotifs(motifs);
  const max = Math.max(0.0001, ...ranked.map((m) => (m.rate.enough ? m.rate.rate ?? 0 : 0)));
  return (
    <section className="card profile__card pf-weak" aria-labelledby="pf-weak-title">
      <span className="card__tab" style={tabStyle("profile")}>
        {t("profile.weak.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-weak-title">
          {t("profile.weak.title")}
        </h2>
      </div>
      {ranked.length === 0 ? (
        <p className="card__body pf-note">{t("profile.weak.empty")}</p>
      ) : (
        <ol className="pf-weak__list">
          {ranked.map((motif) => {
            const pct = ratePercent(motif.rate);
            return (
              <li key={motif.code} className={motif.rate.enough ? "pf-weak__item" : "pf-weak__item is-thin"}>
                <div className="pf-weak__top">
                  <span className="pf-weak__label">{t(`motif.${motif.code}`)}</span>
                  <span className="pf-weak__pct">{pct === null ? t("profile.notEnough") : percent(motif.rate.rate ?? 0)}</span>
                </div>
                <ShareBar value={motif.rate.enough ? motif.rate.rate : null} max={max} tone="bad" />
                <div className="pf-weak__foot">
                  <span className="pf-weak__count">{rateText(motif)}</span>
                  {motif.examples.length > 0 && (
                    <span className="pf-weak__examples">
                      <span className="pf-weak__examples-label">{t("profile.weak.examples")}</span>
                      {motif.examples.slice(0, 3).map((ex, i) => (
                        <a
                          key={`${ex.gameId}-${ex.ply}`}
                          className="pf-chip"
                          aria-label={t("profile.weak.exampleLabel", { n: i + 1 })}
                          {...linkProps(paths.review(ex.gameId, ex.ply))}
                        >
                          {ex.san ? figurine(ex.san) : i + 1}
                        </a>
                      ))}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ phases + time

function RateStat({ label, rate, max }: { label: string; rate: Rate; max: number }) {
  return (
    <div className={rate.enough ? "pf-stat" : "pf-stat is-thin"}>
      <dt>{label}</dt>
      <dd>
        {rate.enough && rate.rate !== null ? (
          <span className="pf-stat__pct">{percent(rate.rate)}</span>
        ) : (
          // One note under the card says why; each row only shows a dash instead of repeating it.
          <span className="pf-stat__pct">
            <span aria-hidden="true">–</span>
            <span className="sr-only">{t("profile.notEnough")}</span>
          </span>
        )}
        <ShareBar value={rate.enough ? rate.rate : null} max={max} tone="bad" />
        <span className="pf-stat__count">{t("profile.phases.counts", { count: rate.count, of: rate.of })}</span>
      </dd>
    </div>
  );
}

function PhasesCard({ profile }: { profile: ProfileResponse }) {
  const order = ["opening", "middlegame", "endgame"] as const;
  const phases = order.map((p) => profile.phases.find((x) => x.phase === p)).filter((x) => x !== undefined);
  const time = profile.timeTrouble;
  const rates = [...phases.map((p) => p.mistakes), ...(time ? [time.inTrouble, time.normal] : [])];
  const max = Math.max(0.0001, ...rates.map((r) => (r.enough ? r.rate ?? 0 : 0)));
  if (phases.length === 0 && !time) return null;
  const thin = rates.some((r) => !r.enough || r.rate === null);
  const verdict =
    time && time.inTrouble.enough && time.normal.enough && time.inTrouble.rate !== null && time.normal.rate !== null
      ? time.inTrouble.rate > time.normal.rate * 1.25
        ? t("profile.time.worse")
        : t("profile.time.same")
      : null;
  return (
    <section className="card profile__card pf-phases" aria-labelledby="pf-phases-title">
      <span className="card__tab" style={tabStyle("games")}>
        {t("profile.phases.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-phases-title">
          {t("profile.phases.title")}
        </h2>
      </div>
      <div className="card__body pf-phases__body">
        {phases.length > 0 && (
          <div>
            <h3 className="pf-caption">{t("profile.phases.caption")}</h3>
            <dl className="pf-stats">
              {phases.map((p) => (
                <RateStat key={p.phase} label={t(`phase.${p.phase}`)} rate={p.mistakes} max={max} />
              ))}
            </dl>
          </div>
        )}
        {time && (
          <div>
            <h3 className="pf-caption">{t("profile.time.caption")}</h3>
            <dl className="pf-stats">
              <RateStat label={t("profile.time.inTrouble")} rate={time.inTrouble} max={max} />
              <RateStat label={t("profile.time.normal")} rate={time.normal} max={max} />
            </dl>
            {verdict && <p className="pf-note">{verdict}</p>}
          </div>
        )}
        {thin && <p className="pf-note">{t("profile.notEnoughNote")}</p>}
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ trend

function TrendCard({ profile }: { profile: ProfileResponse }) {
  const { recent, previous, trend } = profile.accuracy;
  const delta = recent !== null && previous !== null ? recent - previous : null;
  const mistakes = profile.topMistakes.filter((m) => m.recent > 0 || m.previous > 0);
  const hasCom = trend.some((p) => p.source === "chesscom");
  if (recent === null && trend.length === 0 && mistakes.length === 0) return null;
  return (
    <section className="card profile__card pf-trend" aria-labelledby="pf-trend-title">
      <span className="card__tab" style={tabStyle("train")}>
        {t("profile.trend.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-trend-title">
          {t("profile.trend.title")}
        </h2>
      </div>
      <div className="card__body pf-trend__body">
        <div>
          <h3 className="pf-caption">{t("profile.trend.accuracy")}</h3>
          <dl className="pf-acc">
            <div className="pf-acc__now">
              <dt>{t("profile.trend.recent")}</dt>
              <dd>
                {formatAccuracy(recent)}
                {delta !== null && Math.abs(delta) >= 0.5 && (
                  <span className={delta > 0 ? "pf-delta is-up" : "pf-delta is-down"}>
                    {delta > 0 ? "▲" : "▼"} {formatAccuracy(Math.abs(delta))}
                  </span>
                )}
              </dd>
            </div>
            <div className="pf-acc__before">
              <dt>{t("profile.trend.previous")}</dt>
              <dd>{formatAccuracy(previous)}</dd>
            </div>
          </dl>
          {trend.length > 1 && (
            <>
              <Spark
                className="pf-trend__spark"
                values={trend.map((p) => p.value)}
                marks={trend.map((p) => (p.source === "chesscom" ? "is-com" : "is-tom"))}
                range={[Math.max(0, Math.min(...trend.map((p) => p.value)) - 5), Math.min(100, Math.max(...trend.map((p) => p.value)) + 5)]}
                label={t("profile.trend.chart", { n: trend.length })}
              />
              {hasCom && (
                <p className="pf-legend" aria-hidden="true">
                  <span className="pf-legend__item is-tom">{t("profile.trend.legendTom")}</span>
                  <span className="pf-legend__item is-com">{t("profile.trend.legendCom")}</span>
                </p>
              )}
            </>
          )}
        </div>
        {mistakes.length > 0 && (
          <div>
            <h3 className="pf-caption">{t("profile.trend.mistakes")}</h3>
            <ul className="pf-moves">
              {mistakes.map((m) => {
                const dir = m.recent < m.previous ? "fewer" : m.recent > m.previous ? "more" : "same";
                return (
                  <li key={m.code} className={`pf-moves__item is-${dir}`}>
                    <span className="pf-moves__label">{t(`motif.${m.code}`)}</span>
                    <span className="pf-moves__value">
                      <span className="pf-moves__arrow" aria-hidden="true">
                        {dir === "fewer" ? "↓" : dir === "more" ? "↑" : "="}
                      </span>
                      <span className="sr-only">{t(`profile.trend.${dir}`)}: </span>
                      {t("profile.trend.change", { recent: m.recent, previous: m.previous })}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="pf-note">{t("profile.trend.mistakesHint")}</p>
          </div>
        )}
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ openings

function OpeningsCard({ openings }: { openings: ProfileResponse["openings"] }) {
  if (openings.length === 0) return null;
  return (
    <section className="card card--plain profile__card pf-open" aria-labelledby="pf-open-title">
      <span className="card__tab" style={tabStyle("play")}>
        {t("profile.openings.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-open-title">
          {t("profile.openings.title")}
        </h2>
      </div>
      <table className="pf-table">
        <thead>
          <tr>
            <th scope="col">{t("profile.openings.name")}</th>
            <th scope="col" className="num">
              {t("profile.openings.games")}
            </th>
            <th scope="col" className="num">
              {t("profile.openings.score")}
            </th>
            <th scope="col" className="num">
              {t("profile.openings.accuracy")}
            </th>
          </tr>
        </thead>
        <tbody>
          {openings.map((o) => (
            <tr key={`${o.eco}-${o.name}-${o.color}`}>
              <th scope="row">
                <span className="pf-table__name">{o.name}</span>
                <span className="pf-table__sub">
                  <span className={`pf-piece pf-piece--${o.color}`} aria-hidden="true" />
                  {t(o.color === "white" ? "profile.openings.as.white" : "profile.openings.as.black")} · {o.eco}
                </span>
              </th>
              <td className="num">{o.games}</td>
              <td className="num">{percent(o.score)}</td>
              <td className="num">{formatAccuracy(o.accuracy)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
