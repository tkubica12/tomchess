import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { FindResult, LessonDetail, LessonRun, LessonStep, LessonSummary, PuzzleView, RunHint, RunMoveResult, Variant } from "../api/types";
import { useApp } from "../app/context";
import { ClassGlyph } from "../review/ClassGlyph";
import { tMove } from "../review/CoachProse";
import { Dots } from "../review/SummaryCard";
import { classLabelKey } from "../review/classes";
import { figurine, sanOf, turnOf } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { t, tPlural, type MessageKey } from "../i18n";
import { arrow, errorCode, errorText, safePlay } from "../training/common";
import { LineSteps } from "../training/LineSteps";
import { isOver, runFen, runLastMove, runStep } from "../training/model";
import { HintBox, hintShapes } from "../training/HintBox";
import { OutcomeFacts, PuzzleVerdict, failedLine, hintKey, usePuzzleHints } from "../training/PuzzleScreen";
import { BoardPlaceholder, TrainBoard } from "../training/TrainBoard";
import { usePuzzleRun } from "../training/usePuzzleRun";
import { announceXp } from "../training/xp";
import { INITIAL_FEN, goalText, hasSavedRun, nextStepIndex, numberedMoves, resumeStep, runKey, withStep, withSummary } from "./model";
import { LessonFrame, LessonIntro, LessonProse, revealBoard } from "./parts";
import { PlanBoard } from "./PlanBoard";

const SETUP_MS = 600;
const REPLY_MS = 450;

interface Props {
  lesson: LessonDetail;
  onUpdate: (change: (lesson: LessonDetail) => LessonDetail) => void;
}

interface StepProps {
  lesson: LessonDetail;
  step: LessonStep;
  head: ReactNode;
  /** Fold a server result (step and lesson progress) into the lesson. */
  onProgress: (step: LessonStep | null, summary: LessonSummary) => void;
  /** null = the last step. */
  onNext: (() => void) | null;
}

/** Mates and endgames: a short intro and a row of steps, one of them on the board. */
export function StepsLesson({ lesson, onUpdate }: Props) {
  const steps = lesson.steps ?? [];
  const [active, setActive] = useState(() => resumeStep(steps, (id) => hasSavedRun(lesson.id, id)));
  const [attempt, setAttempt] = useState(0);
  const step = steps[Math.min(active, steps.length - 1)];
  const next = nextStepIndex(steps, active);

  const pick = (index: number) => {
    setActive(index);
    if (window.matchMedia("(max-width: 899.98px)").matches) window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const onProgress = (changed: LessonStep | null, summary: LessonSummary) =>
    onUpdate((current) => {
      const merged = withSummary(current, summary);
      return changed ? withStep(merged, changed) : merged;
    });

  if (!step) {
    return (
      <LessonFrame lesson={lesson} board={<BoardPlaceholder />}>
        <p className="pf-note">{t("lesson.noSteps")}</p>
      </LessonFrame>
    );
  }

  const head = (
    <>
      {lesson.complete && (
        <p className="ls-done-banner">
          <span className="stamp stamp--win">{t("lesson.complete")}</span>
          <span>{t("lesson.completeText")}</span>
        </p>
      )}
      <LessonIntro lesson={lesson} fold={`${active}:${steps.filter((s) => s.done).length}:${attempt}`} />
      <Stepper steps={steps} active={active} onPick={pick} />
    </>
  );

  const props: StepProps = { lesson, step, head, onProgress, onNext: next === null ? null : () => pick(next) };
  if (step.type === "choice" && step.fen && step.side && step.options && step.tip) {
    return <PlanBoard key={step.id} lesson={lesson} head={head}
      plan={{ fen: step.fen, side: step.side, prompt: step.prompt, options: step.options, tip: step.tip }}
      choose={async (uci) => {
        const result = await api.lessonChoice(lesson.id, step.id, uci);
        setAttempt((n) => n + 1);
        announceXp(result.xp);
        onProgress(result.step, result.lesson);
        return result;
      }}
      next={<NextAction onNext={props.onNext} />} />;
  }
  if (step.type === "find") return <FindStep key={step.id} {...props} />;
  if (step.type === "puzzles") return <PuzzlesStep key={step.id} {...props} />;
  return <GoalStep key={step.id} {...props} />;
}

function Stepper({ steps, active, onPick }: { steps: LessonStep[]; active: number; onPick: (index: number) => void }) {
  return (
    <ol className="ls-steps" aria-label={t("lesson.steps")}>
      {steps.map((step, i) => (
        <li key={step.id}>
          <button
            type="button"
            className={`ls-step${step.done ? " is-done" : ""}`}
            aria-current={i === active ? "step" : undefined}
            aria-label={`${t("lesson.stepOf", { i: i + 1, n: steps.length })}: ${step.title}${step.done ? ` (${t("lesson.step.done")})` : ""}`}
            onClick={() => onPick(i)}
          >
            <span className="ls-step__mark" aria-hidden="true">
              {step.done ? "✓" : i + 1}
            </span>
            <span className="ls-step__type" aria-hidden="true">
              {step.title}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

function NextAction({ onNext, primary = true }: { onNext: (() => void) | null; primary?: boolean }) {
  const cls = primary ? "btn btn--primary" : "btn btn--quiet";
  return onNext ? (
    <button type="button" className={cls} onClick={onNext}>
      {t("lesson.next")}
    </button>
  ) : (
    <a className={cls} {...linkProps(paths.lessons())}>
      {t("lesson.finish")}
    </a>
  );
}

function XpChip({ amount }: { amount: number | undefined }) {
  return amount && amount > 0 ? <span className="solve__xp">{t("xp.gain", { n: amount })}</span> : null;
}

function Explain({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return (
    <div className="ls-explain">
      <span className="ls-explain__label">{t("lesson.why")}</span>
      <LessonProse as="p" text={text} />
    </div>
  );
}

function colorName(side: "white" | "black") {
  return t(side === "white" ? "color.white" : "color.black");
}

// ------------------------------------------------------------------------------------------------ find

type Attempt = { kind: "idle"; error?: string } | { kind: "checking"; uci: string } | { kind: "done"; uci: string; result: FindResult };
type Branch = "best" | "yours";

function FindStep({ lesson, step, head, onProgress, onNext }: StepProps) {
  const app = useApp();
  const fen = step.fen ?? INITIAL_FEN;
  const side = step.side ?? turnOf(fen);
  const [attempt, setAttempt] = useState<Attempt>({ kind: "idle" });
  const [reveal, setReveal] = useState(false);
  const [branch, setBranch] = useState<Branch>("yours");
  const [index, setIndex] = useState(0);
  const [resetKey, setResetKey] = useState(0);

  const result = attempt.kind === "done" ? attempt.result : null;
  const missed = result !== null && !result.accepted;
  // After a miss the player may simply try another move on the board.
  const canMove = attempt.kind === "idle" || (missed && !reveal);

  const submit = async (uci: string) => {
    if (!canMove) return;
    setAttempt({ kind: "checking", uci });
    setReveal(false);
    if (!(await app.ensureReady())) {
      setAttempt({ kind: "idle" });
      setResetKey((k) => k + 1);
      return;
    }
    try {
      const found = await api.lessonFind(lesson.id, step.id, uci);
      announceXp(found.xp);
      onProgress(found.step, found.lesson);
      setBranch(found.accepted ? "yours" : "best");
      setReveal(found.accepted);
      setIndex(0);
      setAttempt({ kind: "done", uci, result: found });
    } catch (error) {
      setAttempt({ kind: "idle", error: errorText(error) });
      setResetKey((k) => k + 1);
    }
  };

  const retry = () => {
    setAttempt({ kind: "idle" });
    setReveal(false);
    setIndex(0);
    setResetKey((k) => k + 1);
  };

  const shown: Variant | null = result && reveal ? (branch === "best" ? result.bestLine : result.line) : null;

  const view = useMemo(() => {
    if (attempt.kind === "checking") return { fen: safePlay(fen, [attempt.uci]) ?? fen, lastMove: attempt.uci, shapes: [] };
    if (attempt.kind === "done" && !reveal) return { fen, lastMove: undefined, shapes: arrow(attempt.uci, "mistake") };
    if (attempt.kind === "done" && shown) {
      const at = safePlay(shown.fen, shown.moves.slice(0, index)) ?? shown.fen;
      const fromStart = samePosition(shown.fen, fen);
      const lastMove = index > 0 ? shown.moves[index - 1] : fromStart ? undefined : attempt.uci;
      const shapes =
        index === 0 && fromStart && !attempt.result.accepted
          ? [...arrow(attempt.uci, "mistake"), ...arrow(attempt.result.best.uci, "best")]
          : arrow(shown.moves[index], branch === "best" ? "best" : attempt.result.accepted ? "line" : "blunder");
      return { fen: at, lastMove, shapes };
    }
    return { fen, lastMove: undefined, shapes: [] };
  }, [attempt, reveal, shown, index, branch, fen]);

  const board = (
    <TrainBoard
      fen={view.fen}
      orientation={side}
      movable={canMove}
      lastMove={view.lastMove}
      shapes={view.shapes}
      onMove={(uci) => void submit(uci)}
      resetKey={resetKey}
      label={step.prompt}
    />
  );

  return (
    <LessonFrame lesson={lesson} board={board} head={head}>
      <p className="ls-prompt">
        <LessonProse text={step.prompt} />
      </p>
      <p className="rv-practice__sub">
        {t("lesson.find.side", { color: colorName(side) })}
        {step.mate ? ` ${t("lesson.find.mate")}` : ""}
      </p>
      {step.done && attempt.kind === "idle" && <p className="pf-note">{t("lesson.step.again")}</p>}
      {attempt.kind === "checking" && (
        <p className="rv-wait">
          <Dots />
          {t("drill.checking")}
        </p>
      )}
      {attempt.kind === "idle" && attempt.error && (
        <p className="notice notice--error" role="alert">
          {attempt.error}
        </p>
      )}
      {attempt.kind === "done" && result && (
        <>
          <div className={`rv-verdict${result.accepted ? " rv-verdict--yes" : ""}`} role="status">
            {!result.notMate && (
              <span className="rv-verdict__glyph">
                <ClassGlyph cls={result.cls} labelled />
              </span>
            )}
            <span className="rv-verdict__text">{result.accepted ? t("drill.success") : t("lesson.find.miss")}</span>
            <span className="rv-verdict__sub">
              {result.notMate
                ? tMove("lesson.find.notMate", figurine(result.san || safeSan(fen, attempt.uci)))
                : tMove("drill.successText", figurine(result.san || safeSan(fen, attempt.uci)), { cls: t(classLabelKey(result.cls)) })}
            </span>
          </div>
          {missed && !reveal && (
            <>
              <p className="pf-note">{t("lesson.find.tryAgain")}</p>
              <div className="rv-practice__actions solve__actions">
                <button type="button" className="btn btn--primary" onClick={retry}>
                  {t("lesson.retry")}
                </button>
                <button type="button" className="btn btn--quiet" onClick={() => setReveal(true)}>
                  {t("lesson.find.reveal")}
                </button>
              </div>
            </>
          )}
          {reveal && (
            <>
              {missed && <p className="solve__best">{tMove("drill.best", figurine(result.best.san))}</p>}
              <Explain text={result.explain} />
              {result.xp && result.xp.amount > 0 && (
                <div className="solve__facts">
                  <XpChip amount={result.xp.amount} />
                </div>
              )}
              {missed ? (
                <div className="rv-branches__tabs solve__tabs" role="group" aria-label={t("drill.line.best")}>
                  <button type="button" className="rv-branch rv-branch--better" aria-pressed={branch === "best"} onClick={() => (setBranch("best"), setIndex(0))}>
                    <span className="rv-branch__key" aria-hidden="true" />
                    {t("drill.line.best")}
                  </button>
                  <button type="button" className="rv-branch rv-branch--refutation" aria-pressed={branch === "yours"} onClick={() => (setBranch("yours"), setIndex(0))}>
                    <span className="rv-branch__key" aria-hidden="true" />
                    {t("drill.line.yours")}
                  </button>
                </div>
              ) : (
                result.line.moves.length > 0 && <p className="solve__subhead">{t("drill.line.after")}</p>
              )}
              {shown && shown.moves.length > 0 && <LineSteps variant={shown} index={index} onStep={setIndex} />}
              <div className="rv-practice__actions solve__actions">
                <NextAction onNext={onNext} />
                <button type="button" className="btn btn--quiet" onClick={retry}>
                  {t("lesson.retry")}
                </button>
              </div>
            </>
          )}
        </>
      )}
    </LessonFrame>
  );
}

function samePosition(a: string, b: string): boolean {
  return a.split(" ").slice(0, 4).join(" ") === b.split(" ").slice(0, 4).join(" ");
}

function safeSan(fen: string, uci: string): string {
  try {
    return sanOf(fen, uci);
  } catch {
    return uci;
  }
}

// ------------------------------------------------------------------------------------------------ puzzles

type PuzzleLoad = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; puzzle: PuzzleView };

function PuzzlesStep({ lesson, step, head, onProgress, onNext }: StepProps) {
  const [load, setLoad] = useState<PuzzleLoad>({ kind: "loading" });
  const [reload, setReload] = useState(0);
  const [index, setIndex] = useState(0);
  const [progress, setProgress] = useState({ solved: step.solved ?? 0, count: step.count ?? 0, done: step.done });

  useEffect(() => {
    let cancelled = false;
    setLoad({ kind: "loading" });
    setIndex(0);
    api.lessonPuzzle(lesson.id, step.id).then(
      (res) => {
        if (cancelled) return;
        setProgress((p) => ({ ...p, solved: res.solved, count: res.count }));
        setLoad({ kind: "ready", puzzle: res.puzzle });
      },
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [lesson.id, step.id, reload]);

  const puzzle = load.kind === "ready" ? load.puzzle : null;
  const { run, move, reveal, resetKey, error } = usePuzzleRun(puzzle, {
    setupMs: SETUP_MS,
    replyMs: REPLY_MS,
    send: (current, uci) => api.lessonPuzzleMove(lesson.id, step.id, current.puzzle.id, { moves: current.line, uci }),
    onResult: (result) => {
      if (result.done || !result.correct) announceXp(result.outcome?.xp);
      const info = result.outcome?.lesson;
      if (info) {
        setProgress({ solved: info.solved, count: info.count, done: info.stepDone });
        onProgress(info.step, info.lesson);
      }
    },
  });

  const solution = useMemo(() => failedLine(run), [run]);
  const [hints, setHints] = usePuzzleHints(run);
  const view = useMemo(() => {
    if (!run) return null;
    if (run.phase === "failed" && solution) {
      const fen = safePlay(solution.fen, solution.moves.slice(0, index)) ?? solution.fen;
      const shapes = index === 0 ? [...arrow(run.wrong, "blunder"), ...arrow(solution.moves[0], "best")] : arrow(solution.moves[index], "best");
      return { fen, lastMove: index > 0 ? solution.moves[index - 1] : run.line[run.line.length - 1] ?? run.puzzle.setup, shapes };
    }
    return { fen: runFen(run), lastMove: runLastMove(run), shapes: run.phase === "await" ? hintShapes(hints) : [] };
  }, [run, solution, index, hints]);

  const board =
    run && view ? (
      <TrainBoard
        fen={view.fen}
        orientation={run.puzzle.color}
        movable={run.phase === "await"}
        lastMove={view.lastMove}
        shapes={view.shapes}
        onMove={(uci) => void move(uci)}
        resetKey={resetKey}
        label={step.prompt}
      />
    ) : (
      <BoardPlaceholder />
    );

  const over = run ? isOver(run) : false;
  const solved = run?.phase === "solved";
  const status = !run
    ? null
    : run.phase === "setup"
      ? t("puzzle.setup")
      : run.phase === "checking"
        ? run.pending
          ? t("puzzle.checking")
          : null
        : run.line.length > 0 && !over
          ? t("puzzle.good")
          : null;

  return (
    <LessonFrame lesson={lesson} board={board} head={head} busy={load.kind === "loading"}>
      <p className="ls-prompt">
        <LessonProse text={step.prompt} />
      </p>
      {progress.count > 0 && (
        <div className="ls-count">
          <span className="ls-count__text">{t("lesson.puzzles.progress", { solved: Math.min(progress.solved, progress.count), count: progress.count })}</span>
          <span className="ls-dots" aria-hidden="true">
            {Array.from({ length: progress.count }, (_, i) => (
              <span key={i} className={i < progress.solved ? "ls-dot is-done" : "ls-dot"} />
            ))}
          </span>
        </div>
      )}
      {load.kind === "loading" && (
        <p className="rv-wait">
          <Dots />
          {t("puzzle.loading")}
        </p>
      )}
      {load.kind === "error" && (
        <>
          <p className="notice notice--error" role="alert">
            {load.message}
          </p>
          <div className="rv-practice__actions">
            <button type="button" className="btn btn--quiet" onClick={() => setReload((r) => r + 1)}>
              {t("training.retry")}
            </button>
          </div>
        </>
      )}
      {run && !over && (
        <>
          <p className="card__title solve__q">{t("puzzle.find", { color: colorName(run.puzzle.color) })}</p>
          {run.puzzle.plies > 1 && <p className="rv-practice__sub solve__step">{t("puzzle.step", { i: runStep(run), n: run.puzzle.plies })}</p>}
          <p className="rv-wait solve__status">
            {(run.phase === "setup" || run.phase === "checking") && <Dots />}
            {status}
          </p>
          {error && (
            <p className="notice notice--error" role="alert">
              {error}
            </p>
          )}
          <HintBox
            key={hintKey(run)}
            hints={hints}
            onHint={(hint) => setHints((list) => [...list, hint])}
            load={(level) => api.puzzleHint(run.puzzle.id, { moves: run.line, level, mode: "lesson" })}
            onReveal={() => void reveal((current) => api.puzzleReveal(current.puzzle.id, { moves: current.line, mode: "lesson" }))}
            disabled={run.phase !== "await"}
            cost={t("hint.cost.puzzle")}
          />
        </>
      )}
      {run && over && (
        <>
          <PuzzleVerdict run={run} solution={solution} />
          {!solved && solution && solution.moves.length > 0 && (
            <>
              <p className="solve__subhead">{t("puzzle.solution")}</p>
              <LineSteps variant={solution} index={index} onStep={setIndex} />
            </>
          )}
          {run.outcome && <OutcomeFacts outcome={run.outcome} />}
          {progress.done && <p className="ls-step-done">{t("lesson.puzzles.stepDone")}</p>}
          <div className="rv-practice__actions solve__actions">
            {progress.done ? (
              <>
                <NextAction onNext={onNext} />
                <button type="button" className="btn btn--quiet" onClick={() => setReload((r) => r + 1)}>
                  {t("lesson.puzzles.more")}
                </button>
              </>
            ) : (
              <button type="button" className="btn btn--primary" onClick={() => setReload((r) => r + 1)}>
                {t("puzzle.next")}
              </button>
            )}
          </div>
        </>
      )}
    </LessonFrame>
  );
}

// ------------------------------------------------------------------------------------------------ goal

function GoalStep({ lesson, step, head, onProgress, onNext }: StepProps) {
  const app = useApp();
  const key = runKey(lesson.id, step.id);
  const startFen = step.fen ?? INITIAL_FEN;
  const side = step.side ?? turnOf(startFen);
  const [run, setRun] = useState<LessonRun | null>(null);
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  /** The player's move shown while the server answers and the reply waits its turn. */
  const [shown, setShown] = useState<{ fen: string; lastMove: string } | null>(null);
  const [last, setLast] = useState<RunMoveResult | null>(null);
  const [failedFrom, setFailedFrom] = useState<string | null>(null);
  const [hint, setHint] = useState<RunHint | null>(null);
  const [hinting, setHinting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const remember = (id: string | null) => {
    try {
      if (id) window.sessionStorage.setItem(key, id);
      else window.sessionStorage.removeItem(key);
    } catch {
      // No storage: a reload just starts over.
    }
  };

  // A reload resumes the attempt that was running.
  useEffect(() => {
    let saved: string | null = null;
    try {
      saved = window.sessionStorage.getItem(key);
    } catch {
      return;
    }
    if (!saved) return;
    let cancelled = false;
    api.lessonRun(saved).then(
      (resumed) => {
        if (cancelled) return;
        if (resumed.status === "running" && resumed.stepId === step.id) setRun(resumed);
        else remember(null);
      },
      () => remember(null),
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const start = async () => {
    setStarting(true);
    setError(null);
    setLast(null);
    setHint(null);
    setFailedFrom(null);
    setShown(null);
    if (!(await app.ensureReady())) {
      setStarting(false);
      return;
    }
    try {
      const started = await api.startGoalRun(lesson.id, step.id);
      remember(started.id);
      setRun(started);
      setResetKey((k) => k + 1);
      revealBoard();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setStarting(false);
    }
  };

  const move = async (uci: string) => {
    if (!run || run.status !== "running" || busy) return;
    const before = run.fen;
    const after = safePlay(before, [uci]);
    setBusy(true);
    setHint(null);
    setError(null);
    if (after) setShown({ fen: after, lastMove: uci });
    try {
      const result = await api.lessonRunMove(run.id, { uci, ply: run.moves.length });
      setLast(result);
      announceXp(result.xp);
      onProgress(result.step, result.lesson);
      if (result.run.status !== "running") remember(null);
      setFailedFrom(!result.ok && result.best ? before : null);
      if (result.reply && result.run.status === "running") {
        timer.current = window.setTimeout(() => {
          setRun(result.run);
          setShown(null);
          setBusy(false);
        }, REPLY_MS);
        return;
      }
      setRun(result.run);
      setShown(null);
    } catch (err) {
      const code = errorCode(err);
      if (code === "stale_run" || code === "run_finished") {
        try {
          setRun(await api.lessonRun(run.id));
        } catch {
          // Keep the old state; the message says what happened.
        }
      }
      setError(errorText(err));
      setShown(null);
      setResetKey((k) => k + 1);
    }
    setBusy(false);
  };

  const askHint = async () => {
    if (!run || hinting) return;
    setHinting(true);
    try {
      const given = await api.lessonRunHint(run.id);
      setHint(given);
      setRun((current) => (current ? { ...current, hints: current.hints + 1, verifiedBy: given.verifiedBy } : current));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setHinting(false);
    }
  };

  const status = run?.status ?? null;
  const failed = status === "failed";
  const won = status === "won";
  const undecided = status === "undecided";

  const view = useMemo(() => {
    if (failed && failedFrom && last?.best) {
      return { fen: failedFrom, lastMove: undefined, shapes: [...arrow(last.player?.uci, "mistake"), ...arrow(last.best.uci, "best")] };
    }
    const fen = shown?.fen ?? run?.fen ?? startFen;
    const lastMove = shown?.lastMove ?? run?.moves[run.moves.length - 1]?.uci;
    return { fen, lastMove, shapes: hint ? arrow(hint.uci, "line") : [] };
  }, [failed, failedFrom, last, shown, run, startFen, hint]);

  const board = (
    <TrainBoard
      fen={view.fen}
      orientation={side}
      movable={status === "running" && !busy}
      lastMove={view.lastMove}
      shapes={view.shapes}
      onMove={(uci) => void move(uci)}
      resetKey={resetKey}
      label={step.prompt}
    />
  );

  const goal = goalText(step);
  const goalLine =
    goal.key === "mateAny"
      ? t("lesson.goal.mateAny")
      : goal.key === "promoteAny"
        ? t("lesson.goal.promoteAny")
        : t(`lesson.goal.${goal.key}` as MessageKey, { moves: tPlural("games.moves", goal.n) });
  const left = run?.movesLeft ?? null;
  const moves = run ? numberedMoves(run.startFen, run.moves) : [];
  const playerTurn = run !== null && status === "running" && !busy && turnOf(run.fen) === side;

  return (
    <LessonFrame lesson={lesson} board={board} head={head} busy={busy || starting} className={won ? "is-won" : failed ? "is-failed" : ""}>
      <p className="ls-prompt">
        <LessonProse text={step.prompt} />
      </p>
      <p className="ls-goal">
        <span className="ls-goal__label">{t("lesson.goal.label")}</span>
        <span>{goalLine}</span>
      </p>
      {run && <Trust verifiedBy={run.verifiedBy} />}

      {!run && (
        <>
          {step.tip && (
            <div className="ls-tip">
              <span className="ls-tip__label">{t("lesson.tip")}</span>
              <LessonProse as="p" text={step.tip} />
            </div>
          )}
          {step.done && <p className="pf-note">{t("lesson.step.again")}</p>}
          <div className="rv-practice__actions solve__actions">
            <button type="button" className="btn btn--primary btn--wide" disabled={starting} onClick={() => void start()}>
              {starting ? t("lesson.goal.starting") : t("lesson.goal.start")}
            </button>
          </div>
        </>
      )}

      {run && status === "running" && (
        <>
          <div className="ls-runbar">
            <span className={`ls-turn${playerTurn ? " is-you" : ""}`}>
              {busy && <Dots />}
              {playerTurn ? t("lesson.goal.yourMove") : busy ? t("lesson.goal.thinking") : t("lesson.goal.wait")}
            </span>
            {left !== null && (
              <span className="ls-left">
                <span className="ls-left__label">{run.goal === "hold" ? t("lesson.goal.holdLeft") : t("lesson.goal.left")}</span>
                <span className="ls-left__n">{left}</span>
              </span>
            )}
          </div>
          {hint && (
            <p className="ls-hint">
              {tMove("lesson.goal.hintText", figurine(hint.san))}
              {hint.source !== "repertoire" && <span className="ls-hint__source">{t(`lesson.goal.hintBy.${hint.source}`)}</span>}
              {hint.purpose && (
                <>
                  {" "}
                  <LessonProse text={hint.purpose} />
                </>
              )}
            </p>
          )}
        </>
      )}

      {moves.length > 0 && (
        <ol className="ls-moves" aria-label={t("lesson.moves")}>
          {moves.map((m, i) => (
            <li key={i} className={run?.moves[i]?.by === "player" ? "is-you" : undefined}>
              {m.prefix && <span className="ls-moves__n">{m.prefix}</span>}
              <span className="san">{figurine(m.san)}</span>
            </li>
          ))}
        </ol>
      )}

      {error && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}

      {run && status === "running" && (
        <div className="rv-practice__actions solve__actions">
          <button type="button" className="btn btn--quiet" disabled={hinting || busy || !playerTurn} onClick={() => void askHint()}>
            {t("lesson.goal.hint")}
          </button>
          <button type="button" className="btn btn--quiet" disabled={starting} onClick={() => void start()}>
            {t("lesson.goal.restart")}
          </button>
        </div>
      )}

      {run && failed && (
        <>
          <div className="rv-verdict" role="status">
            <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
              ✕
            </span>
            <span className="rv-verdict__text">{t("lesson.goal.failed")}</span>
            <span className="rv-verdict__sub">{reasonText(run)}</span>
          </div>
          {last?.best && <p className="solve__best">{tMove("lesson.goal.best", figurine(last.best.san))}</p>}
          <div className="rv-practice__actions solve__actions">
            <button type="button" className="btn btn--primary" disabled={starting} onClick={() => void start()}>
              {t("lesson.retry")}
            </button>
          </div>
        </>
      )}

      {run && undecided && (
        <>
          <div className="rv-verdict ls-verdict--open" role="status">
            <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
              ?
            </span>
            <span className="rv-verdict__text">{t("lesson.goal.undecided")}</span>
            <span className="rv-verdict__sub">{reasonText(run)}</span>
          </div>
          <div className="rv-practice__actions solve__actions">
            <button type="button" className="btn btn--primary" disabled={starting} onClick={() => void start()}>
              {t("lesson.retry")}
            </button>
          </div>
        </>
      )}

      {run && won && (
        <>
          <div className="rv-verdict rv-verdict--yes" role="status">
            <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
              ✓
            </span>
            <span className="rv-verdict__text">{t("lesson.goal.won")}</span>
            <span className="rv-verdict__sub">{reasonText(run)}</span>
          </div>
          <Explain text={last?.step?.explain ?? step.explain} />
          {last?.xp && last.xp.amount > 0 && (
            <div className="solve__facts">
              <XpChip amount={last.xp.amount} />
            </div>
          )}
          <div className="rv-practice__actions solve__actions">
            <NextAction onNext={onNext} />
            <button type="button" className="btn btn--quiet" disabled={starting} onClick={() => void start()}>
              {t("lesson.retry")}
            </button>
          </div>
        </>
      )}
    </LessonFrame>
  );
}

function reasonText(run: LessonRun): string {
  if (run.reason === "promoted") return t(`lesson.reason.promoted.${run.promoted ?? "q"}`);
  if (run.reason === "unverified")
    return run.goal === "hold"
      ? t("lesson.reason.unverified.hold", { moves: tPlural("games.moves", run.holdMoves ?? 0) })
      : t("lesson.reason.unverified.promote");
  return run.reason ? t(`lesson.reason.${run.reason}` as MessageKey) : "";
}

function Trust({ verifiedBy }: { verifiedBy: LessonRun["verifiedBy"] }) {
  if (verifiedBy === "tablebase")
    return (
      <p className="ls-trust">
        <span className="ls-trust__mark" aria-hidden="true">
          ✓
        </span>
        {t("lesson.trust.tablebase")}
      </p>
    );
  if (verifiedBy === "engine") return <p className="pf-note ls-trust-note">{t("lesson.trust.engine")}</p>;
  return null;
}
