import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import type { GameState, GameSummary, ProfileResponse, SetupChoice, TrainingState } from "../api/types";
import { useApp } from "../app/context";
import { Tempo, tempoText } from "../app/Tempo";
import { Board } from "../game/Board";
import { lastMoveKeys } from "../lib/chess";
import { linkProps, navigate, paths } from "../lib/router";
import { availableLevelId } from "../lib/levels";
import { t } from "../i18n";
import { GameRow } from "./GameRow";
import { RatingTeaser } from "./RatingTeaser";
import { TrainingTeaser } from "../training/TrainingTeaser";
import { LessonsTeaser } from "../lessons/LessonsCard";
import { opponentName } from "../i18n/labels";

export function defaultSetup(levelId: string | undefined): SetupChoice {
  return { mode: "rated", color: "white", levelId: levelId ?? "maia-800", timeControl: "10+5" };
}

/** Start a game once the engines answer; on a conflict open the game that already runs. */
export async function startGame(choice: SetupChoice, ensureReady: () => Promise<boolean>): Promise<string | null> {
  if (!(await ensureReady())) return null;
  try {
    const game = await api.newGame(choice);
    return game.id;
  } catch (error) {
    if (error instanceof ApiError && error.code === "active_game_exists" && typeof error.body.gameId === "string") {
      return error.body.gameId;
    }
    throw error;
  }
}

/** Only a rated start becomes the quick start: a game without a clock must not replace its tempo, level and colour. */
export function rememberSetup(choice: SetupChoice): boolean {
  return choice.mode === "rated";
}

export function HomeScreen() {
  const app = useApp();
  const [active, setActive] = useState<GameState | null | undefined>(undefined);
  const [recent, setRecent] = useState<GameSummary[] | null>(null);
  const [starting, setStarting] = useState<"rated" | "training" | null>(null);
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [training, setTraining] = useState<TrainingState | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.activeGame().then((res) => !cancelled && setActive(res.game), () => !cancelled && setActive(null));
    api.games().then((res) => !cancelled && setRecent(res.games.slice(0, 6)), () => !cancelled && setRecent([]));
    api.profile().then((res) => !cancelled && setProfile(res), () => undefined);
    api.training().then((res) => !cancelled && setTraining(res), () => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const levels = app.config?.levels ?? [];
  const last = app.settings.lastSetup;
  const lastLevel = last?.mode === "rated" ? availableLevelId(app.config, last.levelId) : undefined;
  const rated: SetupChoice = last && lastLevel ? { ...last, levelId: lastLevel } : defaultSetup(app.config?.defaultLevel);
  const level = levels.find((l) => l.id === rated.levelId);
  const colorText = rated.color === "white" ? t("color.white") : rated.color === "black" ? t("color.black") : t("color.random");

  const start = async (choice: SetupChoice) => {
    setStarting(choice.mode);
    try {
      const id = await startGame(choice, app.ensureReady);
      if (id) {
        if (rememberSetup(choice)) void app.updateSettings({ lastSetup: choice });
        navigate(paths.game(id));
      }
    } catch {
      app.toast(t("error.generic"));
    } finally {
      setStarting(null);
    }
  };

  const greeting = app.me.user.name ? t("home.greeting", { name: app.me.user.name }) : t("home.greetingAnon");

  return (
    <main className="page home">
      <div className="page__head">
        <h1 className="page__title">{greeting}</h1>
        <p className="page__lead">{t("app.tagline")}</p>
      </div>

      <div className="home__grid">
        <div className="home__pull">
          {active ? (
            <a className="card pull pull--live" {...linkProps(paths.game(active.id))}>
              <span className="card__tab">{t("home.liveTab")}</span>
              <span className="pull__board">
                <Board
                  mini
                  fen={active.fen}
                  orientation={active.humanColor}
                  turnColor={active.turn}
                  lastMove={lastMoveKeys(active.moves[active.moves.length - 1]?.uci)}
                  label={opponentName(active.opponent)}
                />
              </span>
              <span className="pull__text">
                <span className="pull__title">{opponentName(active.opponent)}</span>
                <span className="pull__meta">
                  {active.mode === "rated" && active.timeControl ? `${t("game.mode.rated")} · ${active.timeControl.label}` : t("home.training")}
                </span>
                <span className={`pull__turn${active.turn === active.humanColor ? " pull__turn--you" : ""}`}>
                  {active.turn === active.humanColor ? t("home.yourMove") : t("home.botMove")}
                </span>
                {/* The page's one loud action; the whole card is the link, so this only looks like a button. */}
                <span className="btn btn--primary pull__continue">{t("home.continue")}</span>
              </span>
            </a>
          ) : (
            <div className="card pull">
              <span className="card__tab">{t("game.mode.rated")}</span>
              <div className="card__head">
                <h2 className="card__title">{t("home.newCard")}</h2>
              </div>
              <div className="pull__start">
                <button type="button" className="pull__go" disabled={starting !== null || active === undefined} onClick={() => start(rated)}>
                  <span className="pull__tc">
                    {rated.timeControl === "untimed" ? t("game.untimed") : <Tempo label={rated.timeControl} />}
                  </span>
                  <span className="pull__cta">{starting === "rated" ? t("setup.starting") : t("nav.play")}</span>
                </button>
                <p className="pull__hint ink-2">{t("home.quickHint", {
                    tempo: rated.timeControl === "untimed" ? t("game.untimed") : tempoText(rated.timeControl),
                    level: level ? opponentName(level) : "",
                    color: colorText,
                  })}</p>
              </div>
              <div className="pull__more">
                <button
                  type="button"
                  className="btn btn--quiet"
                  disabled={starting !== null || active === undefined}
                  onClick={() => start({ mode: "training", color: rated.color, levelId: rated.levelId, timeControl: "untimed" })}
                >
                  {starting === "training" ? t("setup.starting") : t("home.training")}
                </button>
                <a className="btn btn--quiet" {...linkProps(paths.setup())}>
                  {t("home.custom")}
                </a>
              </div>
            </div>
          )}
          {training && <TrainingTeaser state={training} />}
          <LessonsTeaser />
          {profile && profile.ratings.length > 0 && <RatingTeaser profile={profile} />}
        </div>

        <section className="home__recent drawer" aria-labelledby="recent-title">
          <div className="drawer__head">
            <h2 id="recent-title" className="drawer__plate">
              {t("home.recent")}
            </h2>
            <a className="section-head__link" {...linkProps(paths.games())}>
              {t("home.allGames")}
            </a>
          </div>
          {recent === null ? (
            <div className="rows rows--loading" aria-busy="true" />
          ) : recent.length === 0 ? (
            <p className="empty">{t("home.empty")}</p>
          ) : (
            <ul className="rows">
              {recent.map((game) => (
                <GameRow key={game.id} game={game} />
              ))}
            </ul>
          )}
        </section>
      </div>
    </main>
  );
}
