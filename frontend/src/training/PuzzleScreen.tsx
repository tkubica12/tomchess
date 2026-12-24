import { useEffect, useMemo, useState, type ReactNode } from "react";
import { IconEye } from "../app/icons";
import { api } from "../api/client";
import type { Hint, MotifCode, PuzzleOutcome, PuzzleView, Variant } from "../api/types";
import { Dots } from "../review/SummaryCard";
import { tMove } from "../review/CoachProse";
import { figurine } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { t } from "../i18n";
import { arrow, errorText, goNext, motifName, namedThemes, safePlay, sansFor, tabStyle, themeName, useTrainingHeartbeat } from "./common";
import { HintBox, hintShapes } from "./HintBox";
import { LineSteps } from "./LineSteps";
import { isOver, puzzleStart, runFen, runLastMove, runStep, type PuzzleRun } from "./model";
import { SolveFrame } from "./SolveFrame";
import { BoardPlaceholder, TrainBoard } from "./TrainBoard";
import { usePuzzleRun } from "./usePuzzleRun";
import { announceXp } from "./xp";

export type PuzzleSource = { kind: "id"; id: string; mode: "training" | "daily" } | { kind: "free"; motif?: MotifCode };

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; puzzle: PuzzleView };

const SETUP_MS = 600;
const REPLY_MS = 400;

export function PuzzleScreen({ source }: { source: PuzzleSource }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [reload, setReload] = useState(0);
  const [index, setIndex] = useState(0);
  const [leaving, setLeaving] = useState(false);

  useTrainingHeartbeat();

  const sourceKey = source.kind === "id" ? `${source.id}:${source.mode}` : `free:${source.motif ?? ""}`;

  useEffect(() => {
    let cancelled = false;
    setLoad({ kind: "loading" });
    setIndex(0);
    setLeaving(false);
    const request = source.kind === "id" ? api.puzzle(source.id, source.mode) : api.nextPuzzle(source.motif);
    request.then(
      (puzzle) => !cancelled && setLoad({ kind: "ready", puzzle }),
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey, reload]);

  const puzzle = load.kind === "ready" ? load.puzzle : null;
  const { run, move, reveal, resetKey, error } = usePuzzleRun(puzzle, {
    setupMs: SETUP_MS,
    replyMs: REPLY_MS,
    send: (current, uci) => api.puzzleMove(current.puzzle.id, { moves: current.line, uci, mode: current.puzzle.mode }),
    onResult: (result) => {
      if (result.done || !result.correct) announceXp(result.outcome?.xp);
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

  const next = async () => {
    if (!run) return;
    if (source.kind === "free") {
      setReload((r) => r + 1);
      return;
    }
    setLeaving(true);
    await goNext(run.puzzle.id);
  };

  const pill = source.kind === "id" && source.mode === "daily" ? t("puzzle.pillDaily") : t("puzzle.pill");
  const motif = puzzle?.motif ?? (source.kind === "free" ? source.motif : undefined);

  return (
    <SolveFrame
      className="solve--puzzle"
      pill={pill}
      meta={motif ? t("puzzle.motif", { motif: motifName(motif) }) : load.kind === "loading" ? t("puzzle.loading") : undefined}
      busy={load.kind === "loading"}
      board={
        run && view ? (
          <TrainBoard
            fen={view.fen}
            orientation={run.puzzle.color}
            movable={run.phase === "await"}
            lastMove={view.lastMove}
            shapes={view.shapes}
            onMove={(uci) => void move(uci)}
            resetKey={resetKey}
            label={pill}
          />
        ) : (
          <BoardPlaceholder />
        )
      }
      side={
        <section className="card rv-card solve__card" aria-labelledby="puzzle-title">
          <span className="card__tab" style={tabStyle("train")}>
            {pill}
          </span>
          {load.kind === "loading" && <div className="solve__skel" aria-label={t("puzzle.loading")} />}
          {load.kind === "error" && (
            <div className="solve__body">
              <h2 className="card__title" id="puzzle-title">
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
          {run && (
            <PuzzleSide
              run={run}
              hintBox={
                <HintBox
                  key={hintKey(run)}
                  hints={hints}
                  onHint={(hint) => setHints((list) => [...list, hint])}
                  load={(level) => api.puzzleHint(run.puzzle.id, { moves: run.line, level, mode: hintMode(run.puzzle) })}
                  onReveal={() => void reveal((current) => api.puzzleReveal(current.puzzle.id, { moves: current.line, mode: hintMode(current.puzzle) }))}
                  disabled={run.phase !== "await"}
                  cost={t("hint.cost.puzzle")}
                />
              }
              error={error}
              solution={solution}
              index={index}
              onStep={setIndex}
              onNext={() => void next()}
              leaving={leaving}
            />
          )}
        </section>
      }
    />
  );
}

/** Hints belong to one move of one puzzle: a new move starts without any shown, and a late answer stays with its move. */
export function usePuzzleHints(run: PuzzleRun | null): [Hint[], (update: (list: Hint[]) => Hint[]) => void] {
  const key = hintKey(run);
  const [byMove, setByMove] = useState<Record<string, Hint[]>>({});
  return [byMove[key] ?? NO_HINTS, (update) => setByMove((all) => ({ ...all, [key]: update(all[key] ?? NO_HINTS) }))];
}

/** The position hints belong to; also the key that resets the hint box for a new move. */
export const hintKey = (run: PuzzleRun | null): string => (run ? `${run.puzzle.id}:${run.moves.length}` : "");

const NO_HINTS: Hint[] = [];

export const hintMode = (puzzle: PuzzleView): "training" | "daily" | "lesson" => (puzzle.mode === "rush" ? "training" : puzzle.mode);

/** The verdict at the end of a puzzle: solved (alone or with a hint), missed, or the solution asked for. */
export function PuzzleVerdict({ run, solution }: { run: PuzzleRun; solution: Variant | null }) {
  const solved = run.phase === "solved";
  const hinted = Boolean(run.outcome?.hinted);
  const title = run.revealed ? t("puzzle.revealed") : solved ? (hinted ? t("puzzle.solvedHinted") : t("puzzle.solved")) : t("puzzle.failed");
  return (
    <div className={`rv-verdict${solved ? " rv-verdict--yes" : run.revealed ? " rv-verdict--shown" : ""}`} role="status">
      <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
        {run.revealed ? <IconEye /> : solved ? "✓" : "✕"}
      </span>
      <span className="rv-verdict__text">{title}</span>
      {run.revealed && <span className="rv-verdict__sub">{t("puzzle.revealedText")}</span>}
      {!solved && !run.revealed && run.wrong && solution && (
        <span className="rv-verdict__sub">{tMove("puzzle.failedText", figurine(sansFor(solution.fen, [run.wrong])[0] ?? run.wrong))}</span>
      )}
      {solved && hinted && <span className="rv-verdict__sub">{t("puzzle.hintedNote")}</span>}
    </div>
  );
}

/** On a miss: the solution from the position before the wrong move. */
export function failedLine(run: PuzzleRun | null): Variant | null {
  if (!run || run.phase !== "failed") return null;
  const fen = safePlay(puzzleStart(run.puzzle), run.line);
  if (!fen) return null;
  return { id: "solution", label: "", fen, moves: run.solution, san: sansFor(fen, run.solution) };
}

interface SideProps {
  run: PuzzleRun;
  hintBox: ReactNode;
  error: string | null;
  solution: Variant | null;
  index: number;
  onStep: (index: number) => void;
  onNext: () => void;
  leaving: boolean;
}

function PuzzleSide({ run, hintBox, error, solution, index, onStep, onNext, leaving }: SideProps) {
  const color = t(run.puzzle.color === "white" ? "color.white" : "color.black");
  const over = isOver(run);
  const status =
    run.phase === "setup"
      ? t("puzzle.setup")
      : run.phase === "checking"
        ? run.pending
          ? t("puzzle.checking")
          : null
        : run.line.length > 0 && !over
          ? t("puzzle.good")
          : null;

  if (!over) {
    return (
      <div className="solve__body">
        <h2 className="card__title solve__q" id="puzzle-title">
          {t("puzzle.find", { color })}
        </h2>
        {run.puzzle.plies > 1 && <p className="rv-practice__sub solve__step">{t("puzzle.step", { i: runStep(run), n: run.puzzle.plies })}</p>}
        <p className="rv-wait solve__status" aria-live="polite">
          {(run.phase === "setup" || run.phase === "checking") && <Dots />}
          {status}
        </p>
        {error && (
          <p className="notice notice--error" role="alert">
            {error}
          </p>
        )}
        {hintBox}
      </div>
    );
  }

  const solved = run.phase === "solved";
  return (
    <div className="solve__body">
      <h2 className="sr-only" id="puzzle-title">
        {run.revealed ? t("puzzle.revealed") : solved ? t("puzzle.solved") : t("puzzle.failed")}
      </h2>
      <PuzzleVerdict run={run} solution={solution} />
      {!solved && solution && solution.moves.length > 0 && (
        <>
          <p className="solve__subhead">{t("puzzle.solution")}</p>
          <LineSteps variant={solution} index={index} onStep={onStep} />
        </>
      )}
      {run.outcome && <OutcomeFacts outcome={run.outcome} />}
      <div className="rv-practice__actions solve__actions">
        <button type="button" className="btn btn--primary" disabled={leaving} onClick={onNext}>
          {t("puzzle.next")}
        </button>
        <a className="btn btn--quiet" {...linkProps(paths.training())}>
          {t("training.back")}
        </a>
      </div>
    </div>
  );
}

export function OutcomeFacts({ outcome }: { outcome: PuzzleOutcome }) {
  const change = outcome.ratingChange;
  return (
    <dl className="solve__outcome">
      {outcome.firstAttempt && outcome.puzzleRating && change !== null ? (
        <div>
          <dt>{t("puzzle.rating")}</dt>
          <dd>
            <span className="solve__rating">{outcome.puzzleRating.rating}</span>
            <span className={`pf-delta ${change > 0 ? "is-up" : change < 0 ? "is-down" : ""}`}>
              {change > 0 ? `+${change}` : change < 0 ? `−${Math.abs(change)}` : "±0"}
            </span>
          </dd>
        </div>
      ) : (
        !outcome.firstAttempt && <p className="pf-note solve__note">{t("puzzle.ratingSame")}</p>
      )}
      <div>
        <dt>{t("puzzle.difficulty")}</dt>
        <dd>{outcome.rating}</dd>
      </div>
      {outcome.xp && outcome.xp.amount > 0 && (
        <div>
          <dt className="sr-only">XP</dt>
          <dd>
            <span className="solve__xp">{t("xp.gain", { n: outcome.xp.amount })}</span>
          </dd>
        </div>
      )}
      {namedThemes(outcome.themes).length > 0 && (
        <div className="solve__themes">
          <dt>{t("puzzle.themes")}</dt>
          <dd>
            <ul className="rv-chips">
              {namedThemes(outcome.themes).map((theme) => (
                <li key={theme} className="rv-chip">
                  {themeName(theme)}
                </li>
              ))}
            </ul>
          </dd>
        </div>
      )}
    </dl>
  );
}
