import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { DrillCard, DrillExplanation, DrillResult, Hint, Variant } from "../api/types";
import { useApp } from "../app/context";
import { ClassGlyph } from "../review/ClassGlyph";
import { tMove } from "../review/CoachProse";
import { Dots } from "../review/SummaryCard";
import { classLabelKey } from "../review/classes";
import { figurine, sanOf } from "../lib/chess";
import { IconEye } from "../app/icons";
import { linkProps, paths } from "../lib/router";
import { formatDate, t } from "../i18n";
import { againText, arrow, errorText, goNext, safePlay, tabStyle, useTrainingHeartbeat } from "./common";
import { DrillExplain, DrillExplainWait, explainBranch, lineBrush, type ExplainRole } from "./DrillExplain";
import { HintBox, hintShapes } from "./HintBox";
import { LineSteps } from "./LineSteps";
import { SolveFrame } from "./SolveFrame";
import { BoardPlaceholder, TrainBoard } from "./TrainBoard";
import { announceXp } from "./xp";

type Load = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; card: DrillCard };
type Attempt = { kind: "idle"; error?: string } | { kind: "checking"; uci: string } | { kind: "done"; uci: string; result: DrillResult };
type Branch = ExplainRole;
type Explain = { kind: "idle" } | { kind: "loading" } | { kind: "error" } | { kind: "ready"; data: DrillExplanation };

export function DrillScreen({ id }: { id: string }) {
  const app = useApp();
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [attempt, setAttempt] = useState<Attempt>({ kind: "idle" });
  /** One answer at a time: a move and "show the solution" never race each other. */
  const inFlight = useRef(false);
  const [branch, setBranch] = useState<Branch>("best");
  const [index, setIndex] = useState(0);
  const [resetKey, setResetKey] = useState(0);
  const [leaving, setLeaving] = useState(false);
  const [reload, setReload] = useState(0);
  const [hints, setHints] = useState<Hint[]>([]);
  const [explain, setExplain] = useState<Explain>({ kind: "idle" });

  useTrainingHeartbeat();

  useEffect(() => {
    let cancelled = false;
    setLoad({ kind: "loading" });
    setHints([]);
    api.drill(id).then(
      (card) => !cancelled && setLoad({ kind: "ready", card }),
      (error) => !cancelled && setLoad({ kind: "error", message: errorText(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [id, reload]);

  const card = load.kind === "ready" ? load.card : null;
  const done = attempt.kind === "done" ? attempt : null;

  // The explanation comes after the verdict, so a slow engine or coach never holds the verdict back.
  useEffect(() => {
    if (!card || !done) {
      setExplain({ kind: "idle" });
      return;
    }
    let cancelled = false;
    setExplain({ kind: "loading" });
    api.drillExplain(card.id, done.result.revealed ? null : done.uci).then(
      (data) => !cancelled && setExplain({ kind: "ready", data }),
      () => !cancelled && setExplain({ kind: "error" }),
    );
    return () => {
      cancelled = true;
    };
  }, [card, done]);

  const submit = async (uci: string) => {
    if (!card || attempt.kind !== "idle" || inFlight.current) return;
    inFlight.current = true;
    setAttempt({ kind: "checking", uci });
    if (!(await app.ensureReady())) {
      inFlight.current = false;
      setAttempt({ kind: "idle" });
      setResetKey((k) => k + 1);
      return;
    }
    try {
      const result = await api.drillAttempt(card.id, uci);
      announceXp(result.xp);
      setBranch(result.success ? "attempt" : "best");
      setIndex(0);
      setAttempt({ kind: "done", uci, result });
    } catch (error) {
      setAttempt({ kind: "idle", error: errorText(error) });
      setResetKey((k) => k + 1);
    } finally {
      inFlight.current = false;
    }
  };

  const next = async () => {
    setLeaving(true);
    await goNext(id);
  };

  const reveal = async () => {
    if (!card || attempt.kind !== "idle" || inFlight.current) return;
    inFlight.current = true;
    setAttempt({ kind: "checking", uci: "" });
    try {
      const result = await api.drillReveal(card.id);
      setBranch("best");
      setIndex(0);
      setAttempt({ kind: "done", uci: result.best.uci, result });
    } catch (error) {
      setAttempt({ kind: "idle", error: errorText(error) });
    } finally {
      inFlight.current = false;
    }
  };

  const result = attempt.kind === "done" ? attempt.result : null;
  const explained = explain.kind === "ready" ? explainBranch(explain.data, branch) : null;
  const shown: Variant | null = result ? (explained?.line ?? (branch === "best" ? result.bestLine : result.line)) : null;
  /** The explanation's line may be shorter than the verdict's line the player was stepping through. */
  const step = shown ? Math.min(index, shown.moves.length) : 0;

  // ---- what the board shows
  const view = useMemo(() => {
    if (!card) return null;
    if (attempt.kind === "checking") {
      if (!attempt.uci) return { fen: card.fen, lastMove: undefined, shapes: [] };
      return { fen: safePlay(card.fen, [attempt.uci]) ?? card.fen, lastMove: attempt.uci, shapes: [] };
    }
    if (attempt.kind === "done" && shown) {
      const fen = safePlay(shown.fen, shown.moves.slice(0, step)) ?? shown.fen;
      const fromStart = shown.fen.split(" ").slice(0, 4).join(" ") === card.fen.split(" ").slice(0, 4).join(" ");
      const lastMove = step > 0 ? shown.moves[step - 1] : fromStart ? undefined : attempt.uci;
      const nextBrush = explained ? lineBrush(explained) : branch === "best" ? "best" : attempt.result.success ? "line" : "blunder";
      // The try's arrow wears its tab's ink, so it can't be mistaken for the game move.
      const tryBrush = explain.kind === "ready" ? lineBrush(explainBranch(explain.data, "attempt")) : "mistake";
      // The game move's own line starts with its own arrow, not with the try against the best move.
      const shapes =
        step === 0 && fromStart && !attempt.result.success && !attempt.result.revealed && explained?.role !== "played"
          ? [...arrow(attempt.uci, tryBrush), ...arrow(attempt.result.best.uci, "best")]
          : arrow(shown.moves[step], nextBrush);
      return { fen, lastMove, shapes };
    }
    return { fen: card.fen, lastMove: undefined, shapes: [...arrow(card.played.uci, "played"), ...hintShapes(hints)] };
  }, [card, attempt, shown, step, explained, explain, branch, hints]);

  const meta = card ? (
    <>
      {t("drill.meta", { date: formatDate(card.gameAt) })}
      {card.source === "chesscom" && <span className="row__source train-source">{t("training.source.chesscom")}</span>}
    </>
  ) : (
    t("drill.loading")
  );

  const board =
    card && view ? (
      <TrainBoard
        fen={view.fen}
        orientation={card.color}
        movable={attempt.kind === "idle"}
        lastMove={view.lastMove}
        shapes={view.shapes}
        onMove={(uci) => void submit(uci)}
        resetKey={resetKey}
        label={t("drill.pill")}
      />
    ) : (
      <BoardPlaceholder />
    );

  return (
    <SolveFrame
      className="solve--drill"
      pill={t("drill.pill")}
      meta={meta}
      board={board}
      busy={load.kind === "loading"}
      side={
        <section className="card rv-card solve__card" aria-labelledby="drill-title" aria-live="polite">
          <span className="card__tab" style={tabStyle("train")}>
            {t("training.drills.tab")}
          </span>
          {load.kind === "loading" && <div className="solve__skel" aria-label={t("drill.loading")} />}
          {load.kind === "error" && (
            <div className="card__body solve__body">
              <h2 className="card__title" id="drill-title">
                {t("drill.pill")}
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
          {card && !result && (
            <DrillPrompt card={card} checking={attempt.kind === "checking"} error={attempt.kind === "idle" ? attempt.error : undefined}>
              <HintBox
                hints={hints}
                onHint={(hint) => setHints((list) => [...list, hint])}
                load={(level) => api.drillHint(card.id, level)}
                onReveal={() => void reveal()}
                disabled={attempt.kind !== "idle"}
                cost={t("hint.cost.xp")}
              />
            </DrillPrompt>
          )}
          {card && result && attempt.kind === "done" && (
            <DrillVerdict
              card={card}
              uci={attempt.uci}
              result={result}
              explain={explain}
              shown={shown ?? result.bestLine}
              branch={branch}
              index={step}
              onBranch={(b) => {
                setBranch(b);
                setIndex(0);
              }}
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

function DrillPrompt({ card, checking, error, children }: { card: DrillCard; checking: boolean; error?: string; children?: ReactNode }) {
  return (
    <div className="solve__body">
      <h2 className="card__title solve__title-line" id="drill-title">
        <ClassGlyph cls={card.cls} />
        {tMove("drill.prompt", figurine(card.played.san), { cls: t(classLabelKey(card.cls)) })}
      </h2>
      <p className="rv-practice__sub">{t("drill.side", { color: t(card.color === "white" ? "color.white" : "color.black") })}</p>
      {checking && (
        <p className="rv-wait">
          <Dots />
          {t("drill.checking")}
        </p>
      )}
      {error && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}
      {children}
    </div>
  );
}

interface VerdictProps {
  card: DrillCard;
  uci: string;
  result: DrillResult;
  explain: Explain;
  /** The line on the board: the explanation's line of ``branch`` once it is there, the verdict's line before. */
  shown: Variant;
  branch: Branch;
  index: number;
  onBranch: (branch: Branch) => void;
  onStep: (index: number) => void;
  onNext: () => void;
  leaving: boolean;
}

function DrillVerdict({ card, uci, result, explain, shown, branch, index, onBranch, onStep, onNext, leaving }: VerdictProps) {
  const tried = figurine(result.san || safeSan(card.fen, uci));
  const cls = t(classLabelKey(result.cls));
  const after = result.card;
  const revealed = Boolean(result.revealed);
  const heading = revealed ? t("drill.revealed") : result.success ? t("drill.success") : t("drill.miss");
  return (
    <div className="solve__body">
      <h2 className="sr-only" id="drill-title">
        {heading}
      </h2>
      {revealed ? (
        <div className="rv-verdict rv-verdict--shown">
          <span className="rv-verdict__glyph solve__mark" aria-hidden="true">
            <IconEye />
          </span>
          <span className="rv-verdict__text">{heading}</span>
          <span className="rv-verdict__sub">{tMove("drill.revealedText", figurine(result.best.san))}</span>
        </div>
      ) : (
        <div className={`rv-verdict${result.success ? " rv-verdict--yes" : ""}`}>
          <span className="rv-verdict__glyph">
            <ClassGlyph cls={result.cls} labelled />
          </span>
          <span className="rv-verdict__text">
            {heading}
            {result.hinted && <span className="hint-chip">{t("hint.used")}</span>}
          </span>
          <span className="rv-verdict__sub">{tMove(result.success ? "drill.successText" : "drill.missText", tried, { cls })}</span>
        </div>
      )}
      {!result.success && !revealed && explain.kind !== "ready" && (
        <p className="solve__best">{tMove("drill.best", figurine(result.best.san))}</p>
      )}
      {result.hinted && result.counted && <p className="rv-practice__sub">{t("drill.hintedText")}</p>}

      <div className="solve__facts">
        {after.status === "mastered" ? (
          <span className="stamp stamp--win solve__stamp">{t("drill.mastered")}</span>
        ) : (
          <span className="solve__again">{againText(after)}</span>
        )}
        {result.xp && result.xp.amount > 0 && <span className="solve__xp">{t("xp.gain", { n: result.xp.amount })}</span>}
      </div>
      {after.status === "mastered" && <p className="rv-practice__sub">{t("drill.masteredText")}</p>}
      {!result.counted && <p className="rv-practice__sub">{t("drill.practice")}</p>}

      {explain.kind === "ready" ? (
        <DrillExplain explanation={explain.data} role={branch} onRole={onBranch} index={index} onStep={onStep} />
      ) : (
        <>
          {explain.kind === "loading" && <DrillExplainWait />}
          {explain.kind === "error" && <p className="rv-practice__sub">{t("drill.explain.error")}</p>}
          {result.success || revealed ? (
            <p className="solve__subhead">{revealed ? t("drill.line.best") : t("drill.line.after")}</p>
          ) : (
            <div className="rv-branches__tabs solve__tabs" role="group" aria-label={t("drill.line.best")}>
              <button type="button" className="rv-branch rv-branch--better" aria-pressed={branch === "best"} onClick={() => onBranch("best")}>
                <span className="rv-branch__key" aria-hidden="true" />
                {t("drill.line.best")}
              </button>
              <button
                type="button"
                className="rv-branch rv-branch--refutation"
                aria-pressed={branch === "attempt"}
                onClick={() => onBranch("attempt")}
              >
                <span className="rv-branch__key" aria-hidden="true" />
                {t("drill.line.yours")}
              </button>
            </div>
          )}
          {shown.moves.length > 0 && <LineSteps variant={shown} index={index} onStep={onStep} max={shown.moves.length} />}
        </>
      )}

      <div className="rv-practice__actions solve__actions">
        <button type="button" className="btn btn--primary btn--wide" disabled={leaving} onClick={onNext}>
          {t("drill.next")}
        </button>
      </div>
    </div>
  );
}

function safeSan(fen: string, uci: string): string {
  try {
    return sanOf(fen, uci);
  } catch {
    return uci;
  }
}
