import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { PuzzleView, RushState } from "../api/types";
import { useApp } from "../app/context";
import { formatClock } from "../lib/clock";
import { linkProps, navigate, paths } from "../lib/router";
import { t } from "../i18n";
import { errorCode, errorText, tabStyle, useTrainingHeartbeat, useWallClock } from "./common";
import { isOver, runFen, runLastMove, rushClock, rushRemaining, type RushClock } from "./model";
import { SolveFrame } from "./SolveFrame";
import { BoardPlaceholder, TrainBoard } from "./TrainBoard";
import { usePuzzleRun } from "./usePuzzleRun";
import { announceXp } from "./xp";

type Phase =
  | { kind: "choose" }
  | { kind: "starting"; minutes: 3 | 5 }
  | { kind: "resuming" }
  | { kind: "running" }
  | { kind: "summary" };

const SETUP_MS = 250;
const REPLY_MS = 200;
const BETWEEN_MS = 450;
const END_POLL_MS = 1000;
const ENDED = new Set(["rush_finished", "rush_expired"]);

/** sessionStorage key of this tab's rush, so a reload returns to the same run (or its result) instead of a new one. */
export const RUSH_KEY = "tomchess.rush";

export function storedRush(): string | null {
  try {
    return window.sessionStorage.getItem(RUSH_KEY);
  } catch {
    return null;
  }
}

export function rememberRush(id: string | null): void {
  try {
    if (id) window.sessionStorage.setItem(RUSH_KEY, id);
    else window.sessionStorage.removeItem(RUSH_KEY);
  } catch {
    // Private mode: a reload then simply offers a new rush.
  }
}

export function RushScreen({ autostart }: { autostart?: 3 | 5 }) {
  const app = useApp();
  const [phase, setPhase] = useState<Phase>({ kind: "choose" });
  const [rush, setRush] = useState<RushState | null>(null);
  const [clock, setClock] = useState<RushClock | null>(null);
  const [puzzle, setPuzzle] = useState<PuzzleView | null>(null);
  const [best, setBest] = useState<{ best3: number | null; best5: number | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<"solved" | "failed" | null>(null);
  const autostarted = useRef(false);
  const announced = useRef<string | null>(null);
  const finished = useRef(false);

  useTrainingHeartbeat();

  useEffect(() => {
    let cancelled = false;
    api.training().then(
      (state) => !cancelled && setBest(state.rush),
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const accept = useCallback((state: RushState) => {
    setRush(state);
    setClock(rushClock(state, Date.now()));
    if (state.finished) {
      finished.current = true;
      setPhase({ kind: "summary" });
      if (announced.current !== state.id) {
        announced.current = state.id;
        announceXp(state.xp);
      }
      setBest((b) => {
        const key = state.minutes === 3 ? "best3" : "best5";
        return { best3: b?.best3 ?? null, best5: b?.best5 ?? null, [key]: state.best };
      });
    }
  }, []);

  const confirmEnd = useCallback(
    async (id: string) => {
      try {
        accept(await api.rush(id));
      } catch {
        setPhase({ kind: "summary" });
      }
    },
    [accept],
  );

  const { run, move, resetKey } = usePuzzleRun(puzzle, {
    setupMs: SETUP_MS,
    replyMs: REPLY_MS,
    send: (current, uci) =>
      api.puzzleMove(current.puzzle.id, { moves: current.line, uci, mode: "rush", rushId: rush?.id ?? current.puzzle.rushId }),
    onResult: (result) => {
      const ended = result.done || !result.correct;
      if (ended) setFlash(result.correct ? "solved" : "failed");
      const state = result.rush;
      if (state && !state.finished) {
        setRush(state);
        setClock(rushClock(state, Date.now()));
      }
      if (!ended) return;
      window.setTimeout(() => {
        setFlash(null);
        if (state?.finished) accept(state);
        else if (result.next) setPuzzle(result.next);
        else if (state) void confirmEnd(state.id);
      }, BETWEEN_MS);
    },
    onError: (err) => {
      const code = errorCode(err);
      if (code && ENDED.has(code) && rush) {
        void confirmEnd(rush.id);
        return true;
      }
      return false;
    },
  });

  const running = phase.kind === "running";
  const now = useWallClock(running, 100);
  const remaining = clock ? rushRemaining(clock, now) : 0;

  // Local zero is only a guess: the server decides when the rush is over (after its grace period),
  // so keep asking until it reports the end or a resynced clock shows time left.
  const rushId = rush?.id;
  const atZero = remaining <= 0;
  useEffect(() => {
    if (!running || !rushId || !atZero) return;
    let cancelled = false;
    let timer = 0;
    const poll = () => {
      api.rush(rushId).then(
        (state) => {
          if (cancelled) return;
          if (state.finished) {
            accept(state);
            return;
          }
          setClock(rushClock(state, Date.now()));
          timer = window.setTimeout(poll, END_POLL_MS);
        },
        () => {
          if (!cancelled) timer = window.setTimeout(poll, END_POLL_MS * 2);
        },
      );
    };
    poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [running, rushId, atZero, accept]);

  const start = async (minutes: 3 | 5) => {
    setPhase({ kind: "starting", minutes });
    setError(null);
    if (!(await app.ensureReady())) {
      setPhase({ kind: "choose" });
      return;
    }
    try {
      const res = await api.startRush(minutes);
      announced.current = null;
      finished.current = false;
      rememberRush(res.rush.id);
      // Without ?min= a reload resumes this run rather than starting another.
      navigate(paths.rush(), { replace: true });
      setRush(res.rush);
      setClock(rushClock(res.rush, Date.now()));
      setPuzzle(res.puzzle);
      setPhase({ kind: "running" });
    } catch (err) {
      setError(errorText(err));
      setPhase({ kind: "choose" });
    }
  };

  const resume = async (id: string) => {
    setPhase({ kind: "resuming" });
    if (!(await app.ensureReady())) {
      setPhase({ kind: "choose" });
      return;
    }
    try {
      const state = await api.rush(id);
      if (state.finished) {
        // The result was shown (or its XP announced) before the reload; just show it again.
        announced.current = state.id;
        accept(state);
      } else if (state.puzzle) {
        finished.current = false;
        setRush(state);
        setClock(rushClock(state, Date.now()));
        setPuzzle(state.puzzle);
        setPhase({ kind: "running" });
      } else {
        await confirmEnd(state.id);
      }
    } catch {
      rememberRush(null);
      setPhase({ kind: "choose" });
    }
  };

  useEffect(() => {
    if (autostarted.current) return;
    autostarted.current = true;
    // An explicit start (?min=) begins a new run; otherwise this tab's last run comes back.
    const saved = storedRush();
    if (autostart) void start(autostart);
    else if (saved) void resume(saved);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Leaving a finished rush forgets it; a running one stays resumable from this tab.
  useEffect(
    () => () => {
      if (finished.current) rememberRush(null);
    },
    [],
  );

  const again = () => {
    rememberRush(null);
    finished.current = false;
    setPuzzle(null);
    setRush(null);
    setClock(null);
    setPhase({ kind: "choose" });
  };

  const view = useMemo(() => (run ? { fen: runFen(run), lastMove: runLastMove(run) } : null), [run]);

  if (phase.kind === "choose" || phase.kind === "starting") {
    return (
      <SolveFrame
        className="solve--rush solve--choose"
        pill={t("rush.pill")}
        board={<BoardPlaceholder />}
        side={
          <section className="card rv-card solve__card" aria-labelledby="rush-title">
            <span className="card__tab" style={tabStyle("train")}>
              {t("training.rush.tab")}
            </span>
            <div className="solve__body">
              <h2 className="card__title solve__q" id="rush-title">
                {t("rush.choose")}
              </h2>
              <p className="rv-practice__sub">{t("rush.rules")}</p>
              <RushChoices best={best} starting={phase.kind === "starting" ? phase.minutes : null} onStart={(m) => void start(m)} />
              {error && (
                <p className="notice notice--error" role="alert">
                  {error}
                </p>
              )}
            </div>
          </section>
        }
      />
    );
  }

  if (phase.kind === "summary" && rush) {
    const record = rush.best !== null && rush.score > 0 && rush.score >= rush.best;
    return (
      <SolveFrame
        className="solve--rush solve--summary"
        pill={t("rush.pill")}
        board={
          view && run ? (
            <TrainBoard fen={view.fen} orientation={run.puzzle.color} movable={false} lastMove={view.lastMove} label={t("rush.pill")} />
          ) : (
            <BoardPlaceholder />
          )
        }
        side={
          <section className="card rv-card solve__card" aria-labelledby="rush-title">
            <span className="card__tab" style={tabStyle("train")}>
              {t("training.rush.tab")}
            </span>
            <div className="solve__body">
              <h2 className="card__title solve__q" id="rush-title">
                {t("rush.over")}
              </h2>
              <p className="rv-practice__sub">{rush.strikes >= 3 ? t("rush.struckOut") : t("rush.timeUp")}</p>
              <div className="rush-score" role="status">
                <span className="rush-score__number">{rush.score}</span>
                <span className="rush-score__label">{t("rush.result")}</span>
                {record && <span className="stamp stamp--win rush-score__stamp">{t("rush.record")}</span>}
              </div>
              <div className="solve__facts">
                {rush.best !== null && <span className="solve__again">{t("rush.best", { n: rush.best })}</span>}
                {rush.xp && rush.xp.amount > 0 && <span className="solve__xp">{t("xp.gain", { n: rush.xp.amount })}</span>}
              </div>
              <div className="rv-practice__actions solve__actions">
                <button type="button" className="btn btn--primary" onClick={again}>
                  {t("rush.again")}
                </button>
                <a className="btn btn--quiet" {...linkProps(paths.training())}>
                  {t("training.back")}
                </a>
              </div>
            </div>
          </section>
        }
      />
    );
  }

  const strikes = rush?.strikes ?? 0;
  const low = remaining < 10_000;
  const waitingEnd = running && remaining === 0;
  const color = run ? t(run.puzzle.color === "white" ? "color.white" : "color.black") : "";

  return (
    <SolveFrame
      className={`solve--rush${flash ? ` is-${flash}` : ""}`}
      pill={t("rush.pill")}
      meta={rush ? t(rush.minutes === 3 ? "training.rush.min3" : "training.rush.min5") : undefined}
      strip={
        <div className="rush-strip">
          <div className={`rush-strip__clock${low ? " is-low" : ""}`}>
            <span className="rush-strip__label">{t("rush.time")}</span>
            <span className="rush-strip__time" role="timer" aria-live="off">
              {formatClock(remaining)}
            </span>
          </div>
          <div className="rush-strip__score">
            <span className="rush-strip__label">{t("rush.score")}</span>
            <span className="rush-strip__number" aria-live="polite">
              {rush?.score ?? 0}
            </span>
          </div>
          <div className="rush-strip__strikes" role="img" aria-label={t("rush.strikes", { n: strikes })}>
            {[0, 1, 2].map((i) => (
              <span key={i} className={i < strikes ? "rush-strike is-on" : "rush-strike"} aria-hidden="true">
                ✕
              </span>
            ))}
          </div>
        </div>
      }
      board={
        run && view ? (
          <TrainBoard
            fen={view.fen}
            orientation={run.puzzle.color}
            movable={run.phase === "await" && !waitingEnd}
            lastMove={view.lastMove}
            onMove={(uci) => void move(uci)}
            resetKey={resetKey}
            label={t("rush.pill")}
          />
        ) : (
          <BoardPlaceholder />
        )
      }
      side={
        <section className="card rv-card solve__card" aria-labelledby="rush-title">
          <span className="card__tab" style={tabStyle("train")}>
            {t("training.rush.tab")}
          </span>
          <div className="solve__body">
            <h2 className="card__title solve__q" id="rush-title">
              {run ? t("puzzle.find", { color }) : t(phase.kind === "resuming" ? "rush.resuming" : "rush.starting")}
            </h2>
            <p className="rv-wait solve__status" aria-live="polite">
              {waitingEnd
                ? t("rush.ending")
                : flash === "solved"
                  ? t("puzzle.solved")
                  : flash === "failed"
                    ? t("puzzle.failed")
                    : run && !isOver(run) && run.phase === "setup"
                      ? t("puzzle.setup")
                      : run && run.line.length > 0 && !isOver(run)
                        ? t("puzzle.good")
                        : null}
            </p>
          </div>
        </section>
      }
    />
  );
}

function RushChoices({
  best,
  starting,
  onStart,
}: {
  best: { best3: number | null; best5: number | null } | null;
  starting: 3 | 5 | null;
  onStart: (minutes: 3 | 5) => void;
}) {
  const options: { minutes: 3 | 5; label: string; best: number | null }[] = [
    { minutes: 3, label: t("training.rush.min3"), best: best?.best3 ?? null },
    { minutes: 5, label: t("training.rush.min5"), best: best?.best5 ?? null },
  ];
  return (
    <div className="rush-choices">
      {options.map((o) => (
        <button key={o.minutes} type="button" className="rush-choice" disabled={starting !== null} onClick={() => onStart(o.minutes)}>
          <span className="rush-choice__time">{starting === o.minutes ? t("rush.starting") : o.label}</span>
          <span className="rush-choice__best">{o.best !== null ? t("training.rush.best", { n: o.best }) : t("training.rush.noBest")}</span>
        </button>
      ))}
    </div>
  );
}
