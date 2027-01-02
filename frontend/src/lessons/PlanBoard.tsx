import { useState, type ReactNode } from "react";
import type { Comparison, LessonDetail, Plan, PlanMove } from "../api/types";
import { IconNext, IconPrev } from "../app/icons";
import { t } from "../i18n";
import { figurine, play } from "../lib/chess";
import { arrow, errorText } from "../training/common";
import { TrainBoard } from "../training/TrainBoard";
import { numberedMoves } from "./model";
import { LessonFrame, LessonProse, revealBoard } from "./parts";

interface Props {
  lesson: LessonDetail;
  head: ReactNode;
  plan: Plan;
  from?: string;
  choose: (uci: string) => Promise<Comparison>;
  hint?: () => Promise<void>;
  next: ReactNode;
  footer?: ReactNode;
}

/** The two plans share a starting position. Only the submitted choice, never replay, earns credit. */
export function PlanBoard({ lesson, head, plan, from, choose, hint, next, footer }: Props) {
  const [result, setResult] = useState<Comparison | null>(plan.review ?? null);
  const [target, setTarget] = useState(true);
  const [ply, setPly] = useState(plan.review ? 1 : 0);
  const [setup, setSetup] = useState<number | null>(null);
  const [tip, setTip] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reset, setReset] = useState(0);
  const moves = result ? (target ? result.target : result.alternative) : [];
  const sequence = setup !== null ? plan.setup ?? [] : moves;
  const index = setup ?? ply;
  const start = setup !== null && from ? from : plan.fen;
  const fen = play(start, sequence.slice(0, index).map((m) => m.uci));
  const current = sequence[index - 1];
  const balance = current?.balance ?? 0;

  async function attempt(uci?: string) {
    if (busy || result) return;
    setError("");
    setReset((n) => n + 1);
    if (uci && !plan.options.some((m) => m.uci === uci)) {
      setError(t("lesson.plan.outside"));
      return;
    }
    setBusy(true);
    try {
      if (!uci) {
        await hint?.();
        setTip(true);
      } else {
        const answer = await choose(uci);
        setTarget(answer.accepted);
        setPly(1);
        setResult(answer);
        revealBoard();
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const board = (
    <TrainBoard fen={fen} orientation={plan.side} movable={!busy && !result && setup === null}
      lastMove={current?.uci ?? (setup === null && !result ? plan.setup?.at(-1)?.uci : undefined)}
      shapes={arrow(sequence[index]?.uci, "line")} onMove={(uci) => void attempt(uci)} resetKey={reset} label={plan.prompt} />
  );
  const tally = t("lesson.plan.balance", { amount: balance > 0 ? `+${balance}` : balance });
  const nav = sequence.length ? (
    <span className="ls-playback">
      <button type="button" className="btn btn--quiet btn--icon" aria-label={t("line.prev")} disabled={!index}
        onClick={() => (setup === null ? setPly : setSetup)(index - 1)}><IconPrev /></button>
      <span>{current && <strong className="san">{figurine(current.san)} · </strong>}{setup === null ? tally : t("line.step", { i: index, n: sequence.length })}</span>
      <button type="button" className="btn btn--quiet btn--icon" aria-label={t("line.next")} disabled={index === sequence.length}
        onClick={() => (setup === null ? setPly : setSetup)(index + 1)}><IconNext /></button>
    </span>
  ) : null;
  return (
    <LessonFrame lesson={lesson} head={head} board={board} busy={busy}
      caption={nav ?? <LessonProse text={plan.prompt} />}>
      <p className="ls-prompt ls-plan-prompt"><LessonProse text={plan.prompt} /></p>
      {!result && setup === null && (
        <>
          <p className="pf-note">{t("lesson.plan.instruction")}</p>
          <div className="ls-choices">
            {plan.options.map((m) => (
              <button key={m.uci} type="button" className="btn btn--quiet san" disabled={busy} onClick={() => void attempt(m.uci)}>
                {figurine(m.san)}
              </button>
            ))}
          </div>
          {tip && <p className="ls-tip"><LessonProse text={plan.tip} /></p>}
          <div className="rv-practice__actions">
            {!tip && <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => void attempt()}>{t("lesson.goal.hint")}</button>}
            {from && !!plan.setup?.length && (
              <button type="button" className="btn btn--quiet" disabled={busy} onClick={() => setSetup(0)}>{t("lesson.plan.transition")}</button>
            )}
          </div>
        </>
      )}
      {setup !== null && (
        <>
          {nav}
          <Replay start={start} moves={sequence} index={index} onPick={setSetup} />
          <button type="button" className="btn btn--primary" onClick={() => setSetup(null)}>{t("lesson.plan.return")}</button>
        </>
      )}
      {result && (
        <>
          <strong>{t(result.accepted ? "lesson.plan.hit" : "lesson.plan.miss")}</strong>
          <div className="ls-modes" role="group" aria-label={t("lesson.plan.compare")}>
            {[true, false].map((which) => (
              <button key={String(which)} type="button" className="ls-mode" aria-pressed={target === which}
                onClick={() => { setTarget(which); setPly(1); revealBoard(); }}>
                {t(which === result.accepted ? "lesson.plan.yours" : "lesson.plan.other")}{" "}
                <span className="san">{figurine((which ? result.target : result.alternative)[0].san)}</span>
              </button>
            ))}
          </div>
          <Replay start={start} moves={moves} index={ply} onPick={setPly} />
          {nav}
          <LessonProse as="p" text={target ? result.explain : result.contrast} />
          {result.accepted ? next : (
            <button type="button" className="btn btn--primary" onClick={() => { setResult(null); setPly(0); revealBoard(); }}>
              {t("lesson.retry")}
            </button>
          )}
        </>
      )}
      {error && <p className="notice notice--error" role="alert">{error}</p>}
      {footer}
    </LessonFrame>
  );
}

function Replay({ start, moves, index, onPick }: { start: string; moves: PlanMove[]; index: number; onPick: (i: number) => void }) {
  return (
    <div className="ls-replay" role="group" aria-label={t("lesson.moves")}>
      <button type="button" className="btn btn--quiet" aria-current={index === 0} onClick={() => onPick(0)}>{t("lesson.rep.start")}</button>
      {numberedMoves(start, moves).map((m, i) => (
        <button type="button" key={i} className="btn btn--quiet san" aria-current={i + 1 === index}
          onClick={() => { onPick(i + 1); revealBoard(); }}>
          {m.prefix}{figurine(m.san)}
        </button>
      ))}
    </div>
  );
}
