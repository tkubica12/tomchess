import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { BadgeCode, DrillCard, MotifTraining, PuzzleRating, TrainingState } from "../api/types";
import { ClassGlyph } from "../review/ClassGlyph";
import { classLabelKey } from "../review/classes";
import { percent } from "../review/evalFormat";
import { figurine } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { formatDate, t, tMaybe, tPlural } from "../i18n";
import { LessonsCard } from "../lessons/LessonsCard";
import { ShareBar, Spark } from "../screens/ProfileCharts";
import { badgeName, errorText, motifName, planPath, tabStyle } from "./common";
import { nextDailyItem, planProgress, xpShare } from "./model";

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; value: TrainingState };

export const BADGES: BadgeCode[] = ["first_review", "first_puzzle", "first_mate", "drills_10", "puzzles_50", "streak_7", "daily_10", "rush_10", "first_lesson", "opening_mastered"];

const DUE_SHOWN = 6;

export function TrainingScreen() {
  const [load, setLoad] = useState<Load>({ kind: "loading" });

  const fetch = useCallback(() => {
    let cancelled = false;
    api.training().then(
      (value) => !cancelled && setLoad({ kind: "ready", value }),
      (error) => !cancelled && setLoad((l) => (l.kind === "ready" ? l : { kind: "error", message: errorText(error) })),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => fetch(), [fetch]);

  const data = load.kind === "ready" ? load.value : null;

  return (
    <main className="page training">
      <div className="page__head">
        <h1 className="page__title">{t("training.title")}</h1>
        <p className="page__lead">{t("training.lead")}</p>
      </div>

      {load.kind === "loading" && <div className="rows rows--loading" aria-busy="true" aria-label={t("training.loading")} />}
      {load.kind === "error" && (
        <div className="training__error">
          <p className="notice notice--error" role="alert">
            {t("training.loadError")} {load.message}
          </p>
          <button
            type="button"
            className="btn btn--quiet"
            onClick={() => {
              setLoad({ kind: "loading" });
              fetch();
            }}
          >
            {t("training.retry")}
          </button>
        </div>
      )}

      {data && (
        <>
          <ProgressCard data={data} />
          <div className="training__grid">
            <div className="training__col training__col--a">
              <DailyCard data={data} />
              <LessonsCard />
              <DailyPuzzleCard data={data} />
              <RushCard rush={data.rush} />
          <RatingCard rating={data.puzzleRating} />
            </div>
            <div className="training__col training__col--b">
              <DrillsCard data={data} />
              <MotifsCard motifs={data.motifs} />
              <BadgesCard earned={data.progress.badges} />
            </div>
          </div>
        </>
      )}
    </main>
  );
}

// ------------------------------------------------------------------------------------------------ progress

function ProgressCard({ data }: { data: TrainingState }) {
  const { progress } = data;
  const share = xpShare(progress.xp, progress.levelXp, progress.nextLevelXp);
  const left = Math.max(0, progress.nextLevelXp - progress.xp);
  return (
    <section className="card card--plain tr-progress" aria-labelledby="tr-progress-title">
      <span className="card__tab" style={tabStyle("train")}>
        {t("training.progress.tab")}
      </span>
      <h2 className="sr-only" id="tr-progress-title">
        {t("training.progress.tab")}
      </h2>
      <div className="tr-progress__level">
        <span className="tr-progress__number">{t("training.level", { level: progress.level })}</span>
        <div className="tr-progress__bar">
          <span
            className="tr-xp"
            role="meter"
            aria-valuemin={progress.levelXp}
            aria-valuemax={progress.nextLevelXp}
            aria-valuenow={progress.xp}
            aria-label={t("training.xpLeft", { n: left })}
          >
            <span className="tr-xp__fill" style={{ transform: `scaleX(${share})` }} />
          </span>
          <span className="tr-progress__xp">
            {t("training.xp", { xp: progress.xp, next: progress.nextLevelXp })}
            <span className="tr-progress__left"> · {t("training.xpLeft", { n: left })}</span>
          </span>
        </div>
      </div>
      <dl className="tr-progress__facts">
        <div>
          <dt>{t("training.streak")}</dt>
          <dd>
            <span className="tr-progress__streak">{tPlural("training.days", progress.streak.current)}</span>
            <span className={`tr-today${progress.streak.today ? " is-done" : ""}`}>
              {progress.streak.today ? t("training.streakToday") : t("training.streakTodo")}
            </span>
            {progress.streak.best > 0 && (
              <span className="tr-progress__best">{t("training.streakBest", { days: tPlural("training.days", progress.streak.best) })}</span>
            )}
          </dd>
        </div>
        <div>
          <dt>{t("badges.title")}</dt>
          <dd>
            <a className="tr-progress__badges" href="#tr-badges-title">
              {t("training.badgeCount", { n: progress.badges.length, of: BADGES.length })}
            </a>
          </dd>
        </div>
      </dl>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ daily plan

function DailyCard({ data }: { data: TrainingState }) {
  const { daily } = data;
  const { done, total } = planProgress(daily);
  const next = nextDailyItem(daily);
  const doneSet = new Set(daily.done);
  const drillsDone = daily.drills.filter((id) => doneSet.has(id)).length;
  const puzzlesDone = daily.puzzles.filter((id) => doneSet.has(id)).length;

  return (
    <section className={`card tr-card tr-daily${daily.complete ? " is-complete" : ""}`} aria-labelledby="tr-daily-title">
      <span className="card__tab" style={tabStyle("play")}>
        {t("training.daily.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-daily-title">
          {t("training.daily.title")}
        </h2>
        {total > 0 && (
          <span className="tr-daily__count" aria-label={t("training.daily.countLabel", { done, total })}>
            {t("training.daily.count", { done, total })}
          </span>
        )}
      </div>
      <div className="card__body tr-daily__body">
        {total === 0 ? (
          <p className="pf-note">{t("training.daily.empty")}</p>
        ) : (
          <>
            <ol className="tr-plan" aria-label={t("training.daily.countLabel", { done, total })}>
              {daily.drills.map((id) => (
                <li key={id} className={`tr-plan__dot tr-plan__dot--drill${doneSet.has(id) ? " is-done" : ""}${next?.id === id ? " is-next" : ""}`} />
              ))}
              {daily.puzzles.map((id) => (
                <li key={id} className={`tr-plan__dot tr-plan__dot--puzzle${doneSet.has(id) ? " is-done" : ""}${next?.id === id ? " is-next" : ""}`} />
              ))}
            </ol>
            <ul className="tr-daily__parts">
              {daily.drills.length > 0 && (
                <li>
                  <span className="tr-key tr-key--drill" aria-hidden="true" />
                  <span className="tr-daily__part">{t("training.daily.drills")}</span>
                  <span className="tr-daily__partcount">{t("training.daily.count", { done: drillsDone, total: daily.drills.length })}</span>
                </li>
              )}
              {daily.puzzles.length > 0 && (
                <li>
                  <span className="tr-key tr-key--puzzle" aria-hidden="true" />
                  <span className="tr-daily__part">
                    {daily.motif ? t("training.daily.puzzlesMotif", { motif: motifName(daily.motif) }) : t("training.daily.puzzles")}
                  </span>
                  <span className="tr-daily__partcount">{t("training.daily.count", { done: puzzlesDone, total: daily.puzzles.length })}</span>
                </li>
              )}
            </ul>
            {daily.complete || !next ? (
              <div className="tr-daily__done">
                <span className="stamp stamp--win stamp--big">{t("training.daily.complete")}</span>
                <p className="pf-note">{t("training.daily.completeText")}</p>
              </div>
            ) : (
              <a className="btn btn--primary btn--wide tr-daily__go" {...linkProps(planPath(next))}>
                {done === 0 ? t("training.daily.start") : t("training.daily.continue")}
              </a>
            )}
          </>
        )}
      </div>
    </section>
  );
}

function DailyPuzzleCard({ data }: { data: TrainingState }) {
  const { dailyPuzzle, dailyPuzzleDone } = data.daily;
  return (
    <section className="card tr-card tr-dp" aria-labelledby="tr-dp-title">
      <span className="card__tab" style={tabStyle("train")}>
        {t("training.dailyPuzzle.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-dp-title">
          {t("training.dailyPuzzle.title")}
        </h2>
        {dailyPuzzleDone && <span className="stamp stamp--win tr-dp__stamp">{t("training.dailyPuzzle.done")}</span>}
      </div>
      <div className="card__body tr-row">
        <p className="pf-note">{dailyPuzzle ? t("training.dailyPuzzle.text") : t("training.dailyPuzzle.none")}</p>
        {dailyPuzzle && (
          <a className={dailyPuzzleDone ? "btn btn--quiet" : "btn btn--primary"} {...linkProps(paths.puzzle(dailyPuzzle, "daily"))}>
            {dailyPuzzleDone ? t("training.dailyPuzzle.again") : t("training.dailyPuzzle.solve")}
          </a>
        )}
      </div>
    </section>
  );
}

function RushCard({ rush }: { rush: TrainingState["rush"] }) {
  const options: { minutes: 3 | 5; label: string; best: number | null }[] = [
    { minutes: 3, label: t("training.rush.min3"), best: rush.best3 },
    { minutes: 5, label: t("training.rush.min5"), best: rush.best5 },
  ];
  return (
    <section className="card tr-card tr-rush" aria-labelledby="tr-rush-title">
      <span className="card__tab" style={tabStyle("games")}>
        {t("training.rush.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-rush-title">
          {t("training.rush.title")}
        </h2>
      </div>
      <div className="card__body tr-rush__body">
        <p className="pf-note">{t("training.rush.text")}</p>
        <div className="rush-choices">
          {options.map((o) => (
            <a key={o.minutes} className="rush-choice" {...linkProps(paths.rush(o.minutes))}>
              <span className="rush-choice__time">{o.label}</span>
              <span className="rush-choice__best">{o.best !== null ? t("training.rush.best", { n: o.best }) : t("training.rush.noBest")}</span>
            </a>
          ))}
        </div>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ drills

function DrillsCard({ data }: { data: TrainingState }) {
  const { drillCounts, dueDrills } = data;
  const shown = dueDrills.slice(0, DUE_SHOWN);
  return (
    <section className="card tr-card tr-drills" aria-labelledby="tr-drills-title">
      <span className="card__tab" style={tabStyle("profile")}>
        {t("training.drills.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-drills-title">
          {t("training.drills.title")}
        </h2>
      </div>
      <dl className="tr-counts">
        <div className={drillCounts.due > 0 ? "is-due" : undefined}>
          <dt>{t("training.drills.due")}</dt>
          <dd>{drillCounts.due}</dd>
        </div>
        <div>
          <dt>{t("training.drills.learning")}</dt>
          <dd>{drillCounts.learning}</dd>
        </div>
        <div>
          <dt>{t("training.drills.mastered")}</dt>
          <dd>{drillCounts.mastered}</dd>
        </div>
      </dl>
      {shown.length === 0 ? (
        <p className="card__body pf-note">{drillCounts.learning + drillCounts.mastered > 0 ? t("training.drills.empty") : t("training.drills.text")}</p>
      ) : (
        <>
          <ul className="tr-due">
            {shown.map((card) => (
              <DueRow key={card.id} card={card} />
            ))}
          </ul>
          {dueDrills.length > DUE_SHOWN && <p className="tr-due__more">{t("training.drills.more", { n: dueDrills.length - DUE_SHOWN })}</p>}
          <p className="card__body pf-note tr-due__note">{t("training.drills.text")}</p>
        </>
      )}
    </section>
  );
}

function DueRow({ card }: { card: DrillCard }) {
  return (
    <li>
      <a className="tr-due__row" aria-label={t("training.drills.open", { date: formatDate(card.gameAt) })} {...linkProps(paths.drill(card.id))}>
        <span className="tr-due__move">
          <ClassGlyph cls={card.cls} />
          <span className="san">{figurine(card.played.san)}</span>
        </span>
        <span className="tr-due__text">
          <span className="tr-due__cls">{t(classLabelKey(card.cls))}</span>
          <span className="tr-due__meta">
            {formatDate(card.gameAt)}
            <span className={card.source === "chesscom" ? "row__source" : "tr-source"}>{t(`training.source.${card.source}`)}</span>
          </span>
        </span>
        <span className="tr-due__go" aria-hidden="true">
          ›
        </span>
      </a>
    </li>
  );
}

// ------------------------------------------------------------------------------------------------ motifs

function rateLabel(rate: MotifTraining["recent"]): string {
  return rate.enough && rate.rate !== null ? percent(rate.rate) : t("profile.notEnough");
}

function MotifsCard({ motifs }: { motifs: MotifTraining[] }) {
  return (
    <section className="card tr-card tr-motifs" aria-labelledby="tr-motifs-title">
      <span className="card__tab" style={tabStyle("profile")}>
        {t("training.motifs.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-motifs-title">
          {t("training.motifs.title")}
        </h2>
      </div>
      {motifs.length === 0 ? (
        <p className="card__body pf-note">{t("training.motifs.empty")}</p>
      ) : (
        <>
          <p className="tr-motifs__text">{t("training.motifs.text")}</p>
          <ul className="tr-motifs__list">
            {motifs.map((m) => (
              <li key={m.code} className={m.recent.enough ? "tr-motif" : "tr-motif is-thin"}>
                <span className="tr-motif__label">{motifName(m.code)}</span>
                <span className="tr-motif__rates">
                  <span className="tr-motif__now">
                    <span className="tr-motif__k">{t("training.motifs.recent")}</span> {rateLabel(m.recent)}
                  </span>
                  {m.previous.enough && m.previous.rate !== null && (
                    <span className="tr-motif__before">
                      <span className="tr-motif__k">{t("training.motifs.previous")}</span> {percent(m.previous.rate)}
                    </span>
                  )}
                </span>
                <span className="tr-motif__bar">
                  <ShareBar value={m.recent.enough ? m.recent.rate : null} tone="calm" />
                </span>
                <a className="btn btn--quiet tr-motif__go" aria-label={t("training.motifs.trainLabel", { motif: motifName(m.code) })} {...linkProps(paths.practice(m.code))}>
                  {t("training.motifs.train")}
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="card__body tr-motifs__any">
        <a className="btn btn--quiet" {...linkProps(paths.practice())}>
          {t("training.motifs.any")}
        </a>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ rating + badges

function RatingCard({ rating }: { rating: PuzzleRating | null }) {
  return (
    <section className="card tr-card tr-rating" aria-labelledby="tr-rating-title">
      <span className="card__tab" style={tabStyle("profile")}>
        {t("training.rating.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-rating-title">
          {t("training.rating.title")}
        </h2>
      </div>
      <div className="card__body pf-rating__body">
        {rating ? (
          <>
            <div className="pf-rating__figure">
              <span className="pf-rating__number">{rating.rating}</span>
              <span className="pf-rating__rd">± {rating.rd}</span>
              {rating.provisional && <span className="stamp stamp--void pf-rating__stamp">{t("profile.rating.provisional")}</span>}
            </div>
            <p className="pf-rating__games">{tPlural("training.rating.games", rating.games)}</p>
            {rating.history.length > 1 && (
              <Spark
                className="pf-rating__spark"
                height={44}
                values={rating.history.map((p) => p.rating)}
                label={t("training.rating.history", { from: rating.history[0].rating, to: rating.history[rating.history.length - 1].rating })}
              />
            )}
          </>
        ) : (
          <p className="pf-rating__games">{t("training.rating.none")}</p>
        )}
        <p className="pf-note">{t("training.rating.explain")}</p>
      </div>
    </section>
  );
}

function BadgesCard({ earned }: { earned: { code: BadgeCode; at: number }[] }) {
  const at = new Map(earned.map((b) => [b.code, b.at]));
  return (
    <section className="card tr-card tr-badges" aria-labelledby="tr-badges-title">
      <span className="card__tab" style={tabStyle("play")}>
        {t("badges.title")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="tr-badges-title">
          {t("badges.title")}
        </h2>
        <span className="tr-badges__count">{t("training.daily.count", { done: earned.length, total: BADGES.length })}</span>
      </div>
      <ul className="tr-badges__list">
        {BADGES.map((code) => {
          const when = at.get(code);
          return (
            <li key={code} className={when ? "tr-badge is-earned" : "tr-badge"}>
              <span className="tr-badge__seal" aria-hidden="true">
                {when ? "★" : "☆"}
              </span>
              <span className="tr-badge__text">
                <span className="tr-badge__name">{badgeName(code)}</span>
                <span className="tr-badge__desc">{tMaybe(`badge.${code}.desc`, "")}</span>
                <span className="tr-badge__when">{when ? t("badges.earned", { date: formatDate(when) }) : t("badges.locked")}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
