import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { HumanMoves, LessonDetail, LessonRun, Repertoire, RunMoveResult } from "../api/types";
import { tMove } from "../review/CoachProse";
import { Dots } from "../review/SummaryCard";
import { figurine, turnOf } from "../lib/chess";
import { t } from "../i18n";
import { arrow, errorCode, errorText, safePlay } from "../training/common";
import { TrainBoard } from "../training/TrainBoard";
import { announceXp } from "../training/xp";
import {
  childByUci,
  childrenAt,
  cleanLines,
  fenAt,
  indexNodes,
  lineEnd,
  lineThrough,
  numberedMoves,
  openingAt,
  pathTo,
  playerMoveAt,
  hasSavedRun,
  runKey,
  stepBack,
  stepForward,
  turnAt,
  withCleanLine,
  withSummary,
  withoutOverlaps,
  INITIAL_FEN,
} from "./model";
import { LessonFrame, LessonIntro, LessonProse, ProgressBar, revealBoard } from "./parts";

const REPLY_MS = 450;
const HUMAN_SHOWN = 5;

type Mode = "learn" | "practice";

interface Props {
  lesson: LessonDetail;
  onUpdate: (change: (lesson: LessonDetail) => LessonDetail) => void;
}

/** An opening repertoire: walk the tree (Projít) or play its lines from memory (Procvičit). */
export function RepertoireLesson({ lesson, onUpdate }: Props) {
  const [mode, setMode] = useState<Mode>(() => (lesson.done > 0 || hasSavedRun(lesson.id, null) ? "practice" : "learn"));
  const rep = lesson.repertoire as Repertoire;

  // The intro folds on the first step as well as on a mode switch, so the board keeps its place on a phone.
  const head = (step: string) => (
    <>
      <LessonIntro lesson={lesson} fold={`${mode}:${step}`} />
      <div className="ls-modes" role="group" aria-label={t("lesson.rep.mode")}>
        <button type="button" className="ls-mode" aria-pressed={mode === "learn"} onClick={() => setMode("learn")}>
          {t("lesson.rep.learn")}
        </button>
        <button type="button" className="ls-mode" aria-pressed={mode === "practice"} onClick={() => setMode("practice")}>
          {t("lesson.rep.practice")}
        </button>
      </div>
    </>
  );

  return mode === "learn" ? (
    <Learn lesson={lesson} rep={rep} head={head} onPractice={() => setMode("practice")} />
  ) : (
    <Practice lesson={lesson} rep={rep} head={head("")} onUpdate={onUpdate} onLearn={() => setMode("learn")} />
  );
}

// ------------------------------------------------------------------------------------------------ learn

type Human = { kind: "loading" } | { kind: "error" } | { kind: "ready"; value: HumanMoves };

function Learn({ lesson, rep, head, onPractice }: { lesson: LessonDetail; rep: Repertoire; head: (step: string) => ReactNode; onPractice: () => void }) {
  const index = useMemo(() => indexNodes(rep), [rep]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(rep.lines[0]?.id ?? null);
  const [wrong, setWrong] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const [human, setHuman] = useState<Record<string, Human>>({});
  const [pointed, setPointed] = useState<string | null>(null);

  const path = useMemo(() => pathTo(index, cursor), [index, cursor]);
  const turn = turnAt(index, cursor);
  const playerTurn = turn === rep.side;
  const mine = playerMoveAt(rep, index, cursor);
  const replies = playerTurn ? [] : childrenAt(rep, index, cursor);
  const line = lineThrough(rep, cursor, focus);
  const node = cursor ? index.get(cursor) ?? null : null;
  const opening = openingAt(index, cursor);
  const humanKey = cursor ?? "";
  const humanState = human[humanKey];

  const go = useCallback((id: string | null) => {
    setCursor(id);
    setWrong(null);
    setPointed(null);
    revealBoard();
  }, []);

  // What people at the player's level answer here (opponent to move only), once per node.
  useEffect(() => {
    if (playerTurn || humanState) return;
    const controller = new AbortController();
    setHuman((h) => ({ ...h, [humanKey]: { kind: "loading" } }));
    api.lessonHuman(lesson.id, cursor, controller.signal).then(
      (value) => setHuman((h) => ({ ...h, [humanKey]: { kind: "ready", value } })),
      () => !controller.signal.aborted && setHuman((h) => ({ ...h, [humanKey]: { kind: "error" } })),
    );
    return () => {
      controller.abort();
      setHuman((h) => (h[humanKey]?.kind === "loading" ? omit(h, humanKey) : h));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lesson.id, cursor, playerTurn]);

  const forward = useCallback(() => {
    const next = stepForward(rep, index, cursor, line);
    if (next) go(next.id);
  }, [rep, index, cursor, line, go]);

  const back = useCallback(() => go(stepBack(index, cursor)), [index, cursor, go]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      if (event.key === "ArrowRight") forward();
      else if (event.key === "ArrowLeft") back();
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [forward, back]);

  const onMove = (uci: string) => {
    const child = childByUci(rep, index, cursor, uci);
    if (child) {
      go(child.id);
      return;
    }
    setWrong(uci);
    setResetKey((k) => k + 1);
  };

  const humanMoves = humanState?.kind === "ready" ? humanState.value.moves.slice(0, HUMAN_SHOWN) : [];
  // One arrow for one reply: the one pointed at in the list, otherwise the one this line continues with.
  const ahead = playerTurn ? null : stepForward(rep, index, cursor, line);
  const shownReply = replies.find((r) => r.id === pointed) ?? replies.find((r) => r.id === ahead?.id) ?? replies[0] ?? null;
  const shapes = playerTurn
    ? arrow(mine?.uci, "best")
    : withoutOverlaps([
        ...arrow(shownReply?.uci, "line"),
        ...humanMoves.filter((m) => !m.node && m.p >= 0.08).flatMap((m) => arrow(m.uci, "human")),
      ]);

  const board = (
    <TrainBoard
      fen={fenAt(index, cursor)}
      orientation={rep.side}
      movable={playerTurn && mine !== null}
      lastMove={node?.uci}
      shapes={shapes}
      onMove={onMove}
      resetKey={resetKey}
      label={lesson.title}
    />
  );

  const numbered = numberedMoves(INITIAL_FEN, path);
  const atEnd = !mine && replies.length === 0 && cursor !== null;
  const said = node && node.mover !== rep.side && node.purpose ? node : null;
  const caption = said ? (
    <>
      <span className="ls-said__who">{tMove("lesson.rep.theyPlayed", figurine(said.san))}</span> <LessonProse text={said.purpose} />
    </>
  ) : node && node.mover === rep.side && node.purpose && !playerTurn ? (
    <>
      <span className="ls-said__who">{tMove("lesson.rep.youPlayed", figurine(node.san))}</span> <LessonProse text={node.purpose} />
    </>
  ) : playerTurn && mine ? (
    <>
      <span className="ls-said__who">{tMove("lesson.rep.yourMove", figurine(mine.san))}</span>
      {mine.purpose && (
        <>
          {" "}
          <LessonProse text={mine.purpose} />
        </>
      )}
    </>
  ) : null;

  return (
    <LessonFrame lesson={lesson} board={board} head={head(cursor ?? "")} caption={caption}>
      <div className="ls-path">
        <div className="rv-opening ls-opening">
          {opening ? (
            <>
              <span className="rv-opening__eco">{opening.eco}</span>
              <span className="rv-opening__name">{opening.name}</span>
            </>
          ) : (
            <span className="rv-opening__name">{t("lesson.rep.start")}</span>
          )}
        </div>
        <ol className="rv-line ls-line" aria-label={t("lesson.moves")}>
          <li>
            <button type="button" className="rv-line__start" aria-current={cursor === null} aria-label={t("line.start")} onClick={() => go(null)}>
              ⌂
            </button>
          </li>
          {path.map((step, i) => (
            <li key={step.id}>
              {numbered[i].prefix && <span className="ls-line__n">{numbered[i].prefix}</span>}
              <button type="button" className="rv-line__move san" aria-current={step.id === cursor} onClick={() => go(step.id)}>
                {figurine(step.san)}
              </button>
            </li>
          ))}
        </ol>
        <div className="ls-nav">
          <button type="button" className="btn btn--quiet" disabled={cursor === null} onClick={back} aria-keyshortcuts="ArrowLeft">
            {t("lesson.rep.back")}
          </button>
          <button type="button" className="btn btn--quiet" disabled={!stepForward(rep, index, cursor, line)} onClick={forward} aria-keyshortcuts="ArrowRight">
            {t("lesson.rep.forward")}
          </button>
        </div>
      </div>

      {said && (
        <p className="ls-said">
          <span className="ls-said__who">{tMove("lesson.rep.theyPlayed", figurine(said.san))}</span> <LessonProse text={said.purpose} />
        </p>
      )}

      {playerTurn && mine && (
        <div className="ls-move ls-move--mine">
          <p className="ls-move__head">{tMove("lesson.rep.yourMove", figurine(mine.san))}</p>
          {mine.purpose && (
            <div className="ls-move__why">
              <LessonProse as="p" text={mine.purpose} />
            </div>
          )}
          {wrong && <p className="ls-move__wrong">{t("lesson.rep.notThis")}</p>}
          <div className="rv-practice__actions">
            <button type="button" className="btn btn--primary" onClick={() => go(mine.id)}>
              {t("lesson.rep.play")}
            </button>
          </div>
        </div>
      )}

      {!playerTurn && replies.length > 0 && (
        <div className="ls-replies">
          <p className="solve__subhead">{t("lesson.rep.replies")}</p>
          <ul className="ls-reply-list">
            {replies.map((reply) => (
              <li key={reply.id}>
                <button
                  type="button"
                  className={`ls-reply${reply.id === shownReply?.id ? " is-shown" : ""}`}
                  onClick={() => go(reply.id)}
                  onPointerEnter={() => setPointed(reply.id)}
                  onPointerLeave={() => setPointed(null)}
                  onFocus={() => setPointed(reply.id)}
                  onBlur={() => setPointed(null)}
                >
                  <span className="ls-reply__san san">{figurine(reply.san)}</span>
                  <span className="ls-reply__why">
                    <LessonProse text={reply.purpose} />
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {!playerTurn && !atEnd && <HumanPanel state={humanState} onFollow={go} />}

      {atEnd && (
        <div className="ls-end">
          <p className="ls-end__title">{t("lesson.rep.end")}</p>
          <p className="pf-note">{t("lesson.rep.endText")}</p>
          <div className="rv-practice__actions">
            <button type="button" className="btn btn--primary" onClick={onPractice}>
              {t("lesson.rep.practice")}
            </button>
            <button type="button" className="btn btn--quiet" onClick={() => go(null)}>
              {t("line.start")}
            </button>
          </div>
        </div>
      )}

      <LinePicker
        rep={rep}
        current={line?.id ?? null}
        onStart={(id) => {
          setFocus(id);
          go(null);
        }}
        onEnd={(id) => {
          const picked = rep.lines.find((l) => l.id === id);
          setFocus(id);
          if (picked) go(lineEnd(picked));
        }}
      />
    </LessonFrame>
  );
}

function omit<T>(record: Record<string, T>, key: string): Record<string, T> {
  const copy = { ...record };
  delete copy[key];
  return copy;
}

function HumanPanel({ state, onFollow }: { state: Human | undefined; onFollow: (id: string) => void }) {
  if (!state) return null;
  return (
    <div className="ls-human">
      <p className="solve__subhead ls-human__title">
        <span className="ls-human__key" aria-hidden="true" />
        {state.kind === "ready" ? t("lesson.rep.human", { elo: state.value.elo }) : t("lesson.rep.humanPlain")}
      </p>
      {state.kind === "loading" && (
        <p className="rv-wait">
          <Dots />
          {t("lesson.rep.humanLoading")}
        </p>
      )}
      {state.kind === "error" && <p className="pf-note">{t("lesson.rep.humanError")}</p>}
      {state.kind === "ready" && (
        <ul className="ls-human__list">
          {state.value.moves.slice(0, HUMAN_SHOWN).map((m) => {
            const pct = Math.round(m.p * 100);
            const body = (
              <>
                <span className="ls-human__san san">{figurine(m.san)}</span>
                <span className="ls-human__bar" aria-hidden="true">
                  <span className="ls-human__fill" style={{ width: `${Math.max(2, pct)}%` }} />
                </span>
                <span className="ls-human__pct">{pct} %</span>
                <span className={`ls-human__tag${m.node ? " is-in" : ""}`}>{m.node ? t("lesson.rep.covered") : t("lesson.rep.uncovered")}</span>
              </>
            );
            return (
              <li key={m.uci}>
                {m.node ? (
                  <button type="button" className="ls-human__row is-in" onClick={() => onFollow(m.node as string)}>
                    {body}
                  </button>
                ) : (
                  <span className="ls-human__row">{body}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function LinePicker({ rep, current, onStart, onEnd }: { rep: Repertoire; current: string | null; onStart: (id: string) => void; onEnd: (id: string) => void }) {
  if (rep.lines.length === 0) return null;
  return (
    <details className="ls-lines">
      <summary className="ls-lines__summary">
        {t("lesson.rep.lines")}
        <span className="ls-lines__count">{t("lesson.rep.linesClean", { done: cleanLines(rep), total: rep.lines.length })}</span>
      </summary>
      <ul className="ls-lines__list">
        {rep.lines.map((line) => (
          <li key={line.id} className={`ls-lines__row${line.id === current ? " is-current" : ""}`}>
            <button type="button" className="ls-lines__title" onClick={() => onStart(line.id)}>
              {line.clean > 0 && (
                <span className="ls-lines__check" aria-hidden="true">
                  ✓
                </span>
              )}
              <span>{line.title}</span>
              <span className="ls-lines__clean">{line.clean > 0 ? t("lesson.rep.clean", { n: line.clean }) : t("lesson.rep.notYet")}</span>
            </button>
            <button type="button" className="btn btn--quiet ls-lines__end" onClick={() => onEnd(line.id)}>
              {t("lesson.rep.toEnd")}
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

// ------------------------------------------------------------------------------------------------ practice

interface Feedback {
  player: { san: string; purpose: string | null } | null;
  reply: { san: string; purpose?: string } | null;
}

function Practice({
  lesson,
  rep,
  head,
  onUpdate,
  onLearn,
}: {
  lesson: LessonDetail;
  rep: Repertoire;
  head: ReactNode;
  onUpdate: Props["onUpdate"];
  onLearn: () => void;
}) {
  const key = runKey(lesson.id, null);
  const [run, setRun] = useState<LessonRun | null>(null);
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<{ fen: string; lastMove: string } | null>(null);
  const [wrong, setWrong] = useState<{ played: string; expected: NonNullable<RunMoveResult["expected"]> } | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [xp, setXp] = useState(0);
  const [celebrate, setCelebrate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const wasComplete = useRef(lesson.complete);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const remember = (id: string | null) => {
    try {
      if (id) window.sessionStorage.setItem(key, id);
      else window.sessionStorage.removeItem(key);
    } catch {
      // No storage: a reload starts a new line.
    }
  };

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
        if (resumed.status === "running" && resumed.kind === "practice") setRun(resumed);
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
    setWrong(null);
    setFeedback(null);
    setShown(null);
    setXp(0);
    setCelebrate(false);
    try {
      const started = await api.startPractice(lesson.id);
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
    const after = safePlay(run.fen, [uci]);
    setBusy(true);
    setError(null);
    if (after) setShown({ fen: after, lastMove: uci });
    try {
      const result = await api.lessonRunMove(run.id, { uci, ply: run.moves.length });
      announceXp(result.xp);
      if (result.xp) setXp((n) => n + result.xp!.amount);
      const finished = result.run.status !== "running";
      if (finished) remember(null);
      onUpdate((current) => {
        let next = withSummary(current, result.lesson);
        if (finished && result.run.status === "won" && result.run.mistakes === 0) next = withCleanLine(next, result.run.lineId);
        return next;
      });
      if (result.lesson.complete && !wasComplete.current) {
        wasComplete.current = true;
        setCelebrate(true);
      }
      if (!result.ok && result.expected) {
        setWrong({ played: uci, expected: result.expected });
        setFeedback(null);
        setRun(result.run);
        setShown(null);
        setResetKey((k) => k + 1);
        setBusy(false);
        return;
      }
      setWrong(null);
      setFeedback({
        player: result.player ? { san: result.player.san, purpose: result.purpose } : null,
        reply: result.reply ? { san: result.reply.san, purpose: result.reply.purpose } : null,
      });
      if (result.reply && !finished) {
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
          // Keep what we have.
        }
      }
      setError(errorText(err));
      setShown(null);
      setResetKey((k) => k + 1);
    }
    setBusy(false);
  };

  const fen = shown?.fen ?? run?.fen ?? INITIAL_FEN;
  const lastMove = shown?.lastMove ?? run?.moves[run.moves.length - 1]?.uci;
  const shapes = wrong ? [...arrow(wrong.played, "mistake"), ...arrow(wrong.expected.uci, "best")] : [];
  const running = run?.status === "running";
  const finished = run !== null && !running;
  const playerTurn = running && !busy && turnOf(run.fen) === rep.side;

  const board = (
    <TrainBoard
      fen={fen}
      orientation={rep.side}
      movable={running && !busy}
      lastMove={lastMove}
      shapes={shapes}
      onMove={(uci) => void move(uci)}
      resetKey={resetKey}
      label={lesson.title}
    />
  );

  const clean = cleanLines(rep);
  const total = rep.lines.length;
  const moves = run ? numberedMoves(run.startFen, run.moves) : [];

  return (
    <LessonFrame lesson={lesson} board={board} head={head} busy={busy || starting} className={celebrate ? "is-won" : ""}>
      <div className="ls-count">
        <span className="ls-count__text">{t("lesson.rep.linesClean", { done: clean, total })}</span>
        <ProgressBar share={total > 0 ? clean / total : 0} label={t("lesson.rep.linesClean", { done: clean, total })} />
      </div>

      {!run && (
        <>
          <p className="ls-prompt">{t("lesson.rep.practiceText")}</p>
          <div className="rv-practice__actions solve__actions">
            <button type="button" className="btn btn--primary btn--wide" disabled={starting} onClick={() => void start()}>
              {starting ? t("lesson.goal.starting") : t("lesson.rep.startLine")}
            </button>
          </div>
        </>
      )}

      {run && (
        <p className="ls-linehead">
          <span className="ls-linehead__label">{t("lesson.rep.line")}</span>
          <span className="ls-linehead__title">{run.lineTitle ?? ""}</span>
          {run.mistakes > 0 && <span className="ls-linehead__mistakes">{t("lesson.rep.mistakes", { n: run.mistakes })}</span>}
        </p>
      )}

      {running && (
        <p className={`ls-turn${playerTurn ? " is-you" : ""}`}>
          {busy && <Dots />}
          {playerTurn ? t("lesson.rep.yourTurn") : t("lesson.goal.wait")}
        </p>
      )}

      {running && wrong && (
        <div className="ls-move ls-move--line" role="status">
          <p className="ls-move__head">{tMove("lesson.rep.expected", figurine(wrong.expected.san))}</p>
          {wrong.expected.purpose && <LessonProse as="p" text={wrong.expected.purpose} />}
          <p className="pf-note">{t("lesson.rep.playIt")}</p>
        </div>
      )}

      {!wrong && feedback && (
        <div className="ls-feedback" role="status">
          {feedback.player && (
            <p className="ls-feedback__row is-you">
              <span className="ls-feedback__mark" aria-hidden="true">
                ✓
              </span>
              <span>
                <span className="san san--chip">{figurine(feedback.player.san)}</span>
                {feedback.player.purpose && (
                  <>
                    {" "}
                    <LessonProse text={feedback.player.purpose} />
                  </>
                )}
              </span>
            </p>
          )}
          {feedback.reply && (
            <p className="ls-feedback__row">
              <span className="ls-feedback__mark" aria-hidden="true">
                ↩
              </span>
              <span>
                {tMove("lesson.rep.reply", figurine(feedback.reply.san))}
                {feedback.reply.purpose && (
                  <>
                    {" "}
                    <LessonProse text={feedback.reply.purpose} />
                  </>
                )}
              </span>
            </p>
          )}
        </div>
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

      {finished && run && (
        <>
          {celebrate ? (
            <div className="ls-celebrate" role="status">
              <span className="stamp stamp--win stamp--big">{t("lesson.rep.mastered")}</span>
              <p>{t("lesson.rep.masteredText")}</p>
            </div>
          ) : (
            <div className={`rv-verdict${run.mistakes === 0 ? " rv-verdict--yes" : ""}`} role="status">
              <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
                {run.mistakes === 0 ? "✓" : "↻"}
              </span>
              <span className="rv-verdict__text">{run.mistakes === 0 ? t("lesson.rep.cleanDone") : t("lesson.rep.lineDone")}</span>
              <span className="rv-verdict__sub">
                {run.mistakes === 0 ? t("lesson.rep.cleanText") : t("lesson.rep.mistakesText", { n: run.mistakes })}
              </span>
            </div>
          )}
          {xp > 0 && (
            <div className="solve__facts">
              <span className="solve__xp">{t("xp.gain", { n: xp })}</span>
            </div>
          )}
          <div className="rv-practice__actions solve__actions">
            <button type="button" className="btn btn--primary" disabled={starting} onClick={() => void start()}>
              {t("lesson.rep.nextLine")}
            </button>
            <button type="button" className="btn btn--quiet" onClick={onLearn}>
              {t("lesson.rep.learn")}
            </button>
          </div>
        </>
      )}
    </LessonFrame>
  );
}
