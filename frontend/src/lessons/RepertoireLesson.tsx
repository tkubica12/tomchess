import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { ChapterCursor, ChapterResult, HumanMoves, LessonDetail, Repertoire, RepertoireLine } from "../api/types";
import { t } from "../i18n";
import { figurine } from "../lib/chess";
import { linkProps, paths } from "../lib/router";
import { tMove } from "../review/CoachProse";
import { arrow, errorCode, errorText } from "../training/common";
import { TrainBoard } from "../training/TrainBoard";
import { announceXp } from "../training/xp";
import { INITIAL_FEN, childrenAt, hasSavedRun, indexNodes, numberedMoves, runKey, runPlayerMoves, withSummary } from "./model";
import { LessonFrame, LessonIntro, LessonProse, ProgressBar, revealBoard } from "./parts";
import { PlanBoard } from "./PlanBoard";

interface Props {
  lesson: LessonDetail;
  rep: Repertoire;
  onUpdate: (change: (lesson: LessonDetail) => LessonDetail) => void;
}

function firstPosition(rep: Repertoire): ChapterCursor {
  if (rep.resume) return rep.resume;
  const line = rep.lines.find((l) => !l.clean) ?? rep.lines[0];
  const index = line.decisions.findIndex((key) => !rep.seen.includes(key));
  return { line: line.id, index: Math.max(0, index), mode: "learn", answered: false };
}

export function RepertoireLesson({ lesson, rep, onUpdate }: Props) {
  const nodes = useMemo(() => indexNodes(rep), [rep]);
  const [cursor, setCursor] = useState(() => firstPosition(rep));
  const [busy, setBusy] = useState(() => !rep.resume && hasSavedRun(lesson.id, null));
  const [error, setError] = useState("");
  const [reset, setReset] = useState(0);
  const [wrong, setWrong] = useState(false);
  const [human, setHuman] = useState<HumanMoves | null>(null);
  const [humanError, setHumanError] = useState(false);
  const line = rep.lines.find((l) => l.id === cursor.line)!;
  const { index, mode, answered } = cursor;
  const chapterIndex = line.chapters.findIndex((c) => index >= c.start && index < c.end);
  const chapter = line.chapters[chapterIndex];
  const decision = line.decisions[index];
  const node = nodes.get(decision);
  const ply = line.nodes.indexOf(decision);
  const previous = nodes.get(line.nodes[ply - 1]);
  const after = nodes.get(line.nodes[ply + 1]);
  const plan = line.plans[index - line.decisions.length + line.plans.length];
  const guided = mode === "learn";
  const aided = rep.aided.includes(decision);
  const last = index + 1 === chapter.end;
  const keys = line.decisions.slice(chapter.start, chapter.end);
  const missed = keys.findIndex((key) => !rep.known.includes(key));
  const seen = keys.filter((key) => rep.seen.includes(key)).length;
  const known = keys.filter((key) => rep.known.includes(key)).length;
  const count = t("lesson.chapter.count", { seen, known, n: keys.length });

  const apply = (result: ChapterResult) => {
    announceXp(result.xp);
    onUpdate((current) => ({
      ...withSummary(current, result.lesson),
      repertoire: { ...rep, ...result.progress, lines: rep.lines.map((l) => ({ ...l, clean: result.progress.clean[l.id] ?? 0 })) },
    }));
    if (result.progress.resume) setCursor(result.progress.resume);
  };

  // Import an unfinished pre-chapter practice once. Future visits use only account progress.
  useEffect(() => {
    if (rep.resume || !hasSavedRun(lesson.id, null)) return;
    const key = runKey(lesson.id, null);
    const id = window.sessionStorage.getItem(key);
    if (!id) return;
    let cancelled = false;
    async function resume(saved: string) {
      try {
        const run = await api.lessonRun(saved);
        if (cancelled) return;
        if (run.kind === "practice" && run.status === "running" && run.lineId && run.lessonId === lesson.id) {
          const position: ChapterCursor = { line: run.lineId, index: runPlayerMoves(run.moves), mode: "practice", answered: false };
          const migrated = await api.lessonChapter(lesson.id, position, "open", undefined, saved);
          if (!cancelled) apply(migrated);
        }
        window.sessionStorage.removeItem(key);
      } catch (err) {
        if (errorCode(err) === "not_found") window.sessionStorage.removeItem(key);
        else if (!cancelled) setError(errorText(err));
      } finally {
        if (!cancelled) setBusy(false);
      }
    }
    void resume(id);
    return () => { cancelled = true; };
  }, [lesson.id]);

  async function submit(action: "open" | "move" | "hint", position = cursor, uci?: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.lessonChapter(lesson.id, position, action, uci);
      setWrong(action === "move" && !result.accepted);
      setHuman(null);
      setHumanError(false);
      apply(result);
      revealBoard();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setReset((n) => n + 1);
      setBusy(false);
    }
  }

  function open(i: number, selected = line, nextMode = mode) {
    void submit("open", { line: selected.id, index: i, mode: nextMode, answered: false });
  }

  function pick(selected: RepertoireLine) {
    const remaining = selected.decisions.findIndex((d) => !(guided ? rep.seen : rep.known).includes(d));
    open(Math.max(0, remaining), selected);
  }

  useEffect(() => {
    if (mode !== "practice" || !answered || last || busy || error) return;
    const timer = window.setTimeout(() => open(index + 1), 550);
    return () => window.clearTimeout(timer);
  }, [cursor, busy, error, last]);

  const head = (
    <>
      <div className="ls-modes" role="group" aria-label={t("lesson.rep.mode")}>
        {(["learn", "practice"] as const).map((m) => (
          <button type="button" key={m} className="ls-mode" disabled={busy} aria-pressed={mode === m}
            onClick={() => open(chapter.start, line, m)}>{t(`lesson.rep.${m}`)}</button>
        ))}
      </div>
      <div className="ls-chapter" aria-live="polite">
        <strong>{line.title}</strong>
        <span>{t("lesson.chapter.part", { i: chapterIndex + 1, n: line.chapters.length })}</span>
        {guided || plan ? <LessonProse as="p" text={chapter.goal} /> : null}
        <div className="ls-count">
          <span className="ls-count__text">{count}</span>
          <ProgressBar label={count} share={(seen + known) / (2 * keys.length)} />
        </div>
      </div>
    </>
  );
  const following = rep.lines[rep.lines.indexOf(line) + 1];
  const advance = (
    <div className="rv-practice__actions">
      {last && missed >= 0 && (
        <button type="button" className="btn btn--primary" disabled={busy}
          onClick={() => open(chapter.start + (guided ? 0 : missed), line, "practice")}>
          {t(guided ? "lesson.chapter.practice" : "lesson.chapter.repair")}
        </button>
      )}
      {!last || index + 1 < line.decisions.length ? (
        <button type="button" className={`btn ${last && missed >= 0 ? "btn--quiet" : "btn--primary"}`} disabled={busy}
          onClick={() => open(index + 1, line, last ? "learn" : mode)}>
          {t(!last ? "lesson.next" : nodes.has(line.decisions[index + 1]) ? "lesson.chapter.next" : "lesson.chapter.plan")}
        </button>
      ) : following ? (
        <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => pick(following)}>{t("lesson.rep.nextLine")}</button>
      ) : <a className="btn btn--quiet" {...linkProps(paths.lessons())}>{t("lesson.finish")}</a>}
      {last && <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => open(chapter.start)}>{t("lesson.retry")}</button>}
    </div>
  );
  const picker = (
    <>
      {error && <p className="notice notice--error" role="alert">{error}</p>}
      <details className="ls-lines" key={`${line.id}:${chapterIndex}`}>
        <summary className="ls-lines__summary">{t("lesson.rep.lines")} · {lesson.done}/{lesson.total}</summary>
        {rep.lines.map((l) => (
          <div className="ls-branch" key={l.id}>
            <button type="button" className="ls-lines__title" disabled={busy} onClick={() => pick(l)}>
              {l.clean > 0 ? "✓ " : ""}{l.title}
            </button>
            <div className="ls-replay">
              {l.chapters.map((c, i) => {
                const part = l.decisions.slice(c.start, c.end);
                const complete = part.every((k) => rep.known.includes(k));
                const label = t(complete ? "lesson.chapter.known" : part.every((k) => rep.seen.includes(k)) ? "lesson.chapter.seen" : "lesson.chapter.part", { i: i + 1, n: l.chapters.length });
                return <button type="button" key={i} className="btn btn--quiet" disabled={busy}
                  aria-current={l.id === line.id && i === chapterIndex} aria-label={`${l.title}: ${c.goal} · ${label}`}
                  onClick={() => open(c.start, l)}>
                  {nodes.has(part[0]) ? i + 1 : c.goal} {complete ? "✓" : `${part.filter((k) => rep.seen.includes(k)).length}/${part.length}`}
                </button>;
              })}
            </div>
          </div>
        ))}
      </details>
      <LessonIntro lesson={lesson} fold={cursor} />
    </>
  );

  if (plan) {
    return <PlanBoard key={`${decision}:${mode}:${reset}`} lesson={lesson} head={head} plan={{ ...plan, review: answered ? plan.review : null }}
      from={nodes.get(line.nodes[line.nodes.length - 1])!.fen}
      hint={async () => apply(await api.lessonChapter(lesson.id, cursor, "hint"))}
      choose={async (uci) => {
        const result = await api.lessonChapter(lesson.id, cursor, "move", uci);
        if (!result.comparison) throw new Error(t("lesson.unsupported"));
        apply(result);
        return result.comparison;
      }}
      next={advance} footer={picker} />;
  }
  if (!node) throw new Error(t("lesson.unsupported"));
  const show = guided || aided;
  const moves = line.nodes.slice(0, ply + (answered ? 1 : 0)).map((id) => nodes.get(id)!);
  const branches = childrenAt(rep, nodes, node.id);
  const caption = answered ? tMove("lesson.rep.youPlayed", figurine(node.san)) :
    show ? tMove("lesson.rep.yourMove", figurine(node.san)) : t("lesson.rep.yourTurn");
  const board = (
    <TrainBoard fen={answered ? node.fen : previous?.fen ?? INITIAL_FEN} orientation={rep.side}
      movable={!busy && !answered} lastMove={answered ? node.uci : previous?.uci}
      shapes={!answered && show ? arrow(node.uci, "best") : []}
      onMove={(uci) => void submit("move", cursor, uci)} resetKey={reset} label={line.title} />
  );
  return (
    <LessonFrame lesson={lesson} head={head} board={board} busy={busy} caption={caption}>
      {!answered && previous && (
        <p><strong>{tMove("lesson.rep.theyPlayed", figurine(previous.san))}</strong>{" "}
          <LessonProse text={previous.purpose} /></p>
      )}
      {wrong && <p role="status">{t("lesson.chapter.outside")}</p>}
      <p className="ls-prompt"><strong>{caption}</strong>{" "}{(answered || show) && <LessonProse text={node.purpose} />}</p>
      {answered ? (
        <>
          <p className="pf-note">{t(rep.known.includes(decision) ? "lesson.chapter.known" : "lesson.chapter.seen")}</p>
          {last && after && <p>{tMove("lesson.rep.reply", figurine(after.san))} <LessonProse text={after.purpose} /></p>}
          {(guided || last || error) && advance}
          {guided && branches.length > 0 && (
            <details key={decision}>
              <summary className="ls-intro__summary">{t("lesson.rep.replies")}</summary>
              {branches.map((reply) => {
                const branch = reply === after ? line : rep.lines.find((l) => l.nodes.includes(reply.id))!;
                return <button key={reply.id} className="ls-reply" type="button" disabled={busy}
                  onClick={() => open(index + 1, branch)}>
                  <span className="ls-reply__san san">{figurine(reply.san)}</span>
                  <span className="ls-reply__why">{branch.title} · <LessonProse text={reply.purpose} /></span>
                </button>;
              })}
              {!human && <button type="button" className="btn btn--quiet" onClick={() => {
                setBusy(true);
                api.lessonHuman(lesson.id, node.id).then(setHuman, () => setHumanError(true)).finally(() => setBusy(false));
              }} disabled={busy}>{t("lesson.rep.humanPlain")}</button>}
              {humanError && !human && <p role="alert">{t("lesson.rep.humanError")}</p>}
              {human && <div className="ls-human">
                <p>{t("lesson.rep.human", { elo: human.elo })}</p>
                {human.moves.map((m) => <p key={m.uci}>{figurine(m.san)} · {Math.round(m.p * 100)}% · {t(m.node ? "lesson.rep.covered" : "lesson.rep.uncovered")}</p>)}
              </div>}
            </details>
          )}
        </>
      ) : guided ? (
        <button type="button" className="btn btn--primary" disabled={busy} onClick={() => void submit("move", cursor, node.uci)}>{t("lesson.rep.play")}</button>
      ) : !aided ? (
        <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => void submit("hint")}>{t("lesson.goal.hint")}</button>
      ) : <p>{t("lesson.rep.playIt")}</p>}
      {moves.length > 0 && (
        <div className="ls-replay" role="group" aria-label={t("lesson.moves")}>
          {numberedMoves(INITIAL_FEN, moves).map((m, i) => (
            <button type="button" className="btn btn--quiet san" key={i} disabled={busy}
              onClick={() => open(Math.floor((i + (rep.side === "white" ? 1 : 0)) / 2), line, "learn")}>
              {m.prefix}{figurine(m.san)}
            </button>
          ))}
        </div>
      )}
      {picker}
    </LessonFrame>
  );
}
