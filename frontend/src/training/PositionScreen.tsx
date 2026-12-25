import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { BranchReply, PositionLesson, PositionOfDay, Variant } from "../api/types";
import { AskCard, type AskContext } from "../review/AskCard";
import { tMove } from "../review/CoachProse";
import { Dots } from "../review/SummaryCard";
import { moverAt, outcomeOf, takeBack, type AltOutcome } from "../review/altGame";
import { branchPlay, emptyBranch, type Branch } from "../review/branch";
import { useBranchBot } from "../review/useBranchBot";
import { figurine, positionsAfter, sanOf } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { arrow, errorText, safePlay, sansFor, tabStyle, useTrainingHeartbeat } from "./common";
import { DrillExplain, DrillExplainWait, explainBranch, lineBrush, type ExplainRole } from "./DrillExplain";
import { HintBox, hintShapes } from "./HintBox";
import { LineSteps } from "./LineSteps";
import { isOver, runFen, runLastMove, runStep } from "./model";
import { positionCategoryName, positionResultText } from "./position";
import { failedLine, hintKey, hintMode, OutcomeFacts, PuzzleVerdict, usePuzzleHints } from "./PuzzleScreen";
import { SolveFrame } from "./SolveFrame";
import { BoardPlaceholder, TrainBoard } from "./TrainBoard";
import { usePuzzleRun } from "./usePuzzleRun";
import { announceXp } from "./xp";

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; pos: PositionOfDay };
type Lesson = { kind: "idle" } | { kind: "loading" } | { kind: "error" } | { kind: "ready"; data: PositionLesson };
/** After the attempt: the lesson, another try against a playing opponent, or a question for the coach. */
type Tab = "lesson" | "play" | "ask";

const SETUP_MS = 700;
const REPLY_MS = 400;

/**
 * Position of the day (VYU-9): a real position where the first idea is not the best one. The opponent's last move
 * is the only prompt; the ordinary puzzle board decides (rating and XP as for the daily puzzle), then a short lesson
 * explains why the solution works and why the tempting move does not. Other tries and questions are never stored.
 */
export function PositionScreen() {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [reload, setReload] = useState(0);
  const [lesson, setLesson] = useState<Lesson>({ kind: "idle" });
  const [lessonTry, setLessonTry] = useState(0);
  const [role, setRole] = useState<ExplainRole>("best");
  const [index, setIndex] = useState(0);
  const [tab, setTab] = useState<Tab>("lesson");
  const [branch, setBranch] = useState<Branch>(emptyBranch);
  const [answer, setAnswer] = useState<{ variant: Variant; index: number } | null>(null);

  useTrainingHeartbeat();

  useEffect(() => {
    let cancelled = false;
    setLoad({ kind: "loading" });
    api.position().then(
      (pos) => !cancelled && setLoad({ kind: "ready", pos }),
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [reload]);

  const pos = load.kind === "ready" ? load.pos : null;
  const puzzle = pos && !pos.done ? pos.puzzle : null;
  const { run, move, reveal, resetKey, error } = usePuzzleRun(puzzle, {
    setupMs: SETUP_MS,
    replyMs: REPLY_MS,
    send: (current, uci) => api.puzzleMove(current.puzzle.id, { moves: current.line, uci, mode: "daily" }),
    onResult: (result) => {
      if (result.done || !result.correct) announceXp(result.outcome?.xp);
    },
  });
  const [hints, setHints] = usePuzzleHints(run);
  const finished = Boolean(pos && (pos.done || (run && isOver(run))));
  const start = pos ? safePlay(pos.puzzle.fen, [pos.puzzle.setup]) : null;
  const human = pos?.puzzle.color ?? "white";

  useEffect(() => {
    if (!finished) return;
    let cancelled = false;
    setLesson({ kind: "loading" });
    api.positionExplain().then(
      (data) => !cancelled && setLesson({ kind: "ready", data }),
      () => !cancelled && setLesson({ kind: "error" }),
    );
    return () => {
      cancelled = true;
    };
  }, [finished, lessonTry]);

  // ---- try differently: an alternative game from the position against a playing opponent
  const playFen = start ? (safePlay(start, branch.moves.slice(0, branch.cursor)) ?? start) : null;
  const atTip = branch.cursor === branch.moves.length;
  const outcome = playFen && start && atTip ? outcomeOf(playFen, positionsAfter(start, branch.moves).slice(0, -1), branch.gameOver) : null;
  const want = tab === "play" && start !== null && atTip && !outcome && moverAt(start, branch.moves.length) !== human;
  const onReply = useCallback((moves: string[], reply: BranchReply | { gameOver: string }) => {
    setBranch((b) => {
      if (b.moves.length !== moves.length || b.moves.some((m, i) => m !== moves[i])) return b;
      if (!("uci" in reply)) return { ...b, gameOver: reply.gameOver };
      return { moves: [...b.moves, reply.uci], sans: [...b.sans, reply.san], cursor: b.moves.length + 1, gameOver: reply.gameOver ?? undefined };
    });
  }, []);
  const askReply = useCallback((moves: string[], signal: AbortSignal) => api.positionReply(moves, signal), []);
  const bot = useBranchBot({ gameId: `potd:${pos?.day ?? ""}`, anchorPly: 0, moves: branch.moves, want, onReply, ask: askReply });

  const playMove = (uci: string) => {
    if (!playFen) return;
    let san: string;
    try {
      san = sanOf(playFen, uci);
    } catch {
      return;
    }
    setBranch((b) => branchPlay(b, uci, san));
    setAnswer(null);
  };

  const askMoves = branch.moves.slice(0, branch.cursor);
  const askMove = askMoves.length > 0 ? figurine(branch.sans[askMoves.length - 1] ?? askMoves[askMoves.length - 1]) : null;
  const askContext: AskContext = {
    ply: 0,
    moves: askMoves,
    move: askMove,
    label: askMove === null ? t("position.ask.atStart") : t("ask.at", { move: askMove }),
  };

  // ---- what the board shows
  const ready = lesson.kind === "ready" ? lesson.data : null;
  const explained = ready ? explainBranch(ready, role) : null;
  const solution = failedLine(run);
  // A line from the start follows the opponent's set-up move; after a good start, the last correct move.
  const prefix = ready?.prefix ?? run?.line ?? pos?.prefix ?? [];
  const startKey = start ? positionKey(start) : null;
  const arrivedBy = (fen: string) =>
    positionKey(fen) === startKey || prefix.length === 0 ? pos?.puzzle.setup : prefix[prefix.length - 1];
  let board: { fen: string; lastMove?: string; shapes: ReturnType<typeof arrow>; movable: boolean; onMove?: (uci: string) => void } | null = null;
  if (pos && start) {
    if (!finished) {
      if (run) {
        board = { fen: runFen(run), lastMove: runLastMove(run), shapes: run.phase === "await" ? hintShapes(hints) : [], movable: run.phase === "await", onMove: (uci) => void move(uci) };
      }
    } else if (tab === "ask" && answer) {
      const v = answer.variant;
      const i = Math.min(answer.index, v.moves.length);
      board = { fen: safePlay(v.fen, v.moves.slice(0, i)) ?? v.fen, lastMove: i > 0 ? v.moves[i - 1] : undefined, shapes: arrow(v.moves[i], "line"), movable: false };
    } else if (tab !== "lesson" && playFen) {
      board = {
        fen: playFen,
        lastMove: branch.cursor > 0 ? branch.moves[branch.cursor - 1] : pos.puzzle.setup,
        shapes: [],
        movable: tab === "play" && atTip && !outcome && !want,
        onMove: playMove,
      };
    } else if (explained) {
      const line = explained.line;
      const step = Math.min(index, line.moves.length);
      board = {
        fen: safePlay(line.fen, line.moves.slice(0, step)) ?? line.fen,
        lastMove: step > 0 ? line.moves[step - 1] : arrivedBy(line.fen),
        shapes: arrow(line.moves[step], lineBrush(explained)),
        movable: false,
      };
    } else if (solution) {
      const step = Math.min(index, solution.moves.length);
      board = {
        fen: safePlay(solution.fen, solution.moves.slice(0, step)) ?? solution.fen,
        lastMove: step > 0 ? solution.moves[step - 1] : arrivedBy(solution.fen),
        shapes: step === 0 ? [...arrow(run?.wrong, "blunder"), ...arrow(solution.moves[0], "best")] : arrow(solution.moves[step], "best"),
        movable: false,
      };
    } else {
      // A finished position waiting for its lesson stands where the attempt went wrong.
      const fen = run ? runFen(run) : (safePlay(start, prefix) ?? start);
      board = { fen, lastMove: run ? runLastMove(run) : arrivedBy(fen), shapes: [], movable: false };
    }
  }

  const theme = pos?.category ?? ready?.category ?? null;
  const themeText = theme ? positionCategoryName(theme, pos?.weakness ?? ready?.weakness) : null;
  const pill = t("position.title");

  const openTab = (next: Tab) => {
    setTab(next);
    setAnswer(null);
  };

  return (
    <SolveFrame
      className="solve--puzzle solve--potd"
      pill={pill}
      meta={load.kind === "loading" ? t("position.loading") : t("position.meta")}
      busy={load.kind === "loading"}
      board={
        pos && board ? (
          <TrainBoard
            fen={board.fen}
            orientation={pos.puzzle.color}
            movable={board.movable}
            lastMove={board.lastMove}
            shapes={board.shapes}
            onMove={board.onMove}
            resetKey={resetKey}
            label={pill}
          />
        ) : (
          <BoardPlaceholder />
        )
      }
      side={
        <>
          <section className="card rv-card solve__card potd" aria-labelledby="potd-title">
            <span className="card__tab" style={tabStyle("train")}>
              {pill}
            </span>
            {load.kind === "loading" && <div className="solve__skel" aria-label={t("position.loading")} />}
            {load.kind === "error" && (
              <div className="solve__body">
                <h2 className="card__title" id="potd-title">
                  {pill}
                </h2>
                <p className="notice notice--error" role="alert">
                  {load.message}
                </p>
                <div className="rv-practice__actions">
                  <button type="button" className="btn btn--quiet" onClick={() => setReload((r) => r + 1)}>
                    {t("training.retry")}
                  </button>
                  <a className="btn btn--quiet" {...linkProps(paths.training())}>
                    {t("training.back")}
                  </a>
                </div>
              </div>
            )}
            {pos && !finished && run && (
              <div className="solve__body">
                <div className="potd-prompt">
                  <p className="potd-prompt__lead">{pos.prompt.lead}</p>
                  <h2 className="card__title solve__q potd-prompt__ask" id="potd-title">
                    {pos.prompt.ask}
                  </h2>
                </div>
                {run.puzzle.plies > 1 && run.phase !== "setup" && (
                  <p className="rv-practice__sub solve__step">{t("puzzle.step", { i: runStep(run), n: run.puzzle.plies })}</p>
                )}
                <p className="rv-wait solve__status" aria-live="polite">
                  {(run.phase === "setup" || (run.phase === "checking" && run.pending)) && <Dots />}
                  {run.phase === "setup" ? t("position.setup") : run.phase === "checking" && run.pending ? t("puzzle.checking") : run.line.length > 0 ? t("puzzle.good") : null}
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
                  load={(level) => api.puzzleHint(run.puzzle.id, { moves: run.line, level, mode: hintMode(run.puzzle) })}
                  onReveal={() => void reveal((current) => api.puzzleReveal(current.puzzle.id, { moves: current.line, mode: hintMode(current.puzzle) }))}
                  disabled={run.phase !== "await"}
                  cost={t("hint.cost.puzzle")}
                />
              </div>
            )}
            {pos && finished && (
              <div className="solve__body">
                <h2 className="sr-only" id="potd-title">
                  {pill}
                </h2>
                {run && isOver(run) ? (
                  <PuzzleVerdict run={run} solution={solution} />
                ) : (
                  pos.result && (
                    <div className={`rv-verdict${pos.result !== "failed" ? " rv-verdict--yes" : ""}`} role="status">
                      <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
                        {pos.result !== "failed" ? "✓" : "✕"}
                      </span>
                      <span className="rv-verdict__text">{positionResultText(pos.result)}</span>
                    </div>
                  )
                )}
                {themeText && <p className="potd-theme">{t("position.theme", { theme: themeText })}</p>}
                <div className="potd-tabs" role="group" aria-label={t("position.tabs")}>
                  <button type="button" className="potd-tab" aria-pressed={tab === "lesson"} onClick={() => openTab("lesson")}>
                    {t("position.tab.lesson")}
                  </button>
                  <button type="button" className="potd-tab" aria-pressed={tab === "play"} onClick={() => openTab("play")}>
                    {t("position.tab.play")}
                  </button>
                  <button type="button" className="potd-tab" aria-pressed={tab === "ask"} onClick={() => openTab("ask")}>
                    {t("position.tab.ask")}
                  </button>
                </div>
                {tab === "lesson" && (
                  <LessonPanel
                    lesson={lesson}
                    role={role}
                    onRole={(next) => {
                      setRole(next);
                      setIndex(0);
                    }}
                    index={index}
                    onStep={setIndex}
                    solution={solution}
                    onRetry={() => setLessonTry((n) => n + 1)}
                  />
                )}
                {tab === "play" && (
                  <PlayPanel
                    branch={branch}
                    outcome={outcome}
                    human={human}
                    phase={bot.phase}
                    onRetry={bot.retry}
                    onTakeBack={() => start && setBranch((b) => takeBack(b, start, human, true))}
                    onRestart={() => setBranch(emptyBranch)}
                  />
                )}
                {tab === "ask" && <p className="pf-note potd-note">{t("position.ask.note")}</p>}
                {tab === "ask" && answer && answer.variant.moves.length > 0 && (
                  <LineSteps variant={answer.variant} index={answer.index} onStep={(i) => setAnswer((a) => (a ? { ...a, index: i } : a))} max={answer.variant.moves.length} />
                )}
                {run && isOver(run) && run.outcome && <OutcomeFacts outcome={run.outcome} />}
                {tab !== "ask" && <BackToTraining />}
              </div>
            )}
          </section>
          {pos && finished && (
            <AskCard
              gameId={`potd:${pos.day}`}
              context={askContext}
              hidden={tab !== "ask"}
              activeVariant={answer?.variant ?? null}
              onJump={(context) => {
                if (!start) return;
                setBranch({ moves: context.moves, sans: sansFor(start, context.moves), cursor: context.moves.length });
                setAnswer(null);
              }}
              onShowLine={(variant) => setAnswer({ variant, index: 0 })}
              ask={(context, question) => api.positionAsk(context.moves, question)}
            />
          )}
          {/* The way out follows the conversation rather than splitting the tab from it. */}
          {pos && finished && tab === "ask" && <BackToTraining />}
        </>
      }
    />
  );
}

/** The position itself (placement, side to move, castling, en passant), whatever the move counters say. */
function positionKey(fen: string): string {
  return fen.split(" ").slice(0, 4).join(" ");
}

function BackToTraining() {
  return (
    <div className="rv-practice__actions solve__actions">
      <a className="btn btn--quiet" {...linkProps(paths.training())}>
        {t("training.back")}
      </a>
    </div>
  );
}

interface LessonProps {
  lesson: Lesson;
  role: ExplainRole;
  onRole: (role: ExplainRole) => void;
  index: number;
  onStep: (index: number) => void;
  solution: Variant | null;
  onRetry: () => void;
}

function LessonPanel({ lesson, role, onRole, index, onStep, solution, onRetry }: LessonProps) {
  if (lesson.kind === "ready") {
    const { data } = lesson;
    const tempting = data.tempting;
    const best = data.branches.find((b) => b.roles.includes("best"));
    const step = Math.min(index, explainBranch(data, role).line.moves.length);
    return (
      <div className="potd-lesson">
        {tempting && tempting.uci !== best?.uci && (
          <p className="potd-tempting">{tMove("position.tempting", figurine(tempting.san))}</p>
        )}
        <DrillExplain explanation={data} role={role} onRole={onRole} index={step} onStep={onStep} />
      </div>
    );
  }
  return (
    <div className="potd-lesson">
      {lesson.kind === "loading" && <DrillExplainWait />}
      {lesson.kind === "error" && (
        <>
          <p className="rv-practice__sub">{t("position.lessonError")}</p>
          <button type="button" className="btn btn--quiet" onClick={onRetry}>
            {t("training.retry")}
          </button>
        </>
      )}
      {solution && solution.moves.length > 0 && (
        <>
          <p className="solve__subhead">{t("puzzle.solution")}</p>
          <LineSteps variant={solution} index={index} onStep={onStep} />
        </>
      )}
    </div>
  );
}

interface PlayProps {
  branch: Branch;
  outcome: AltOutcome | null;
  human: "white" | "black";
  phase: "idle" | "thinking" | "waking" | "error";
  onRetry: () => void;
  onTakeBack: () => void;
  onRestart: () => void;
}

function outcomeText(outcome: AltOutcome, human: "white" | "black"): string {
  if (outcome.kind === "mate") return outcome.winner === human ? t("alt.won") : t("alt.lost");
  if (outcome.kind === "stalemate") return t("alt.stalemate");
  if (outcome.kind === "material") return t("alt.material");
  return t("position.play.draw");
}

function PlayPanel({ branch, outcome, human, phase, onRetry, onTakeBack, onRestart }: PlayProps) {
  const status = outcome
    ? outcomeText(outcome, human)
    : phase === "thinking"
      ? t("alt.thinking")
      : phase === "waking"
        ? t("alt.waking")
        : phase === "error"
          ? t("alt.failed")
          : branch.moves.length === 0
            ? t("position.play.hint")
            : t("position.play.yourMove");
  return (
    <div className="potd-play">
      <p className="rv-wait potd-play__status" aria-live="polite">
        {(phase === "thinking" || phase === "waking") && !outcome && <Dots />}
        {status}
      </p>
      {branch.sans.length > 0 && (
        <p className="potd-play__line" aria-label={t("alt.line")}>
          {branch.sans.map((san) => figurine(san)).join(" ")}
        </p>
      )}
      <p className="pf-note">{t("position.play.free")}</p>
      <div className="rv-practice__actions potd-play__actions">
        {phase === "error" && !outcome && (
          <button type="button" className="btn btn--quiet" onClick={onRetry}>
            {t("alt.retry")}
          </button>
        )}
        <button type="button" className="btn btn--quiet" disabled={branch.moves.length === 0} onClick={onTakeBack}>
          {t("game.takeback")}
        </button>
        <button type="button" className="btn btn--quiet" disabled={branch.moves.length === 0} onClick={onRestart}>
          {t("position.play.restart")}
        </button>
      </div>
    </div>
  );
}
