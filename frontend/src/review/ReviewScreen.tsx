import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import { api } from "../api/client";
import type { AnalysedPosition, Color, Eval, KeyMoment, TryResult, Variant } from "../api/types";
import { useApp } from "../app/context";
import { IconBack, IconFirst, IconFlip, IconLast, IconNext, IconPrev, IconSearch, IconX } from "../app/icons";
import { Board } from "../game/Board";
import { PromotionPicker } from "../game/PromotionPicker";
import {
  figurine,
  isCheck,
  lastMoveKeys,
  legalDests,
  needsPromotion,
  play,
  positionsAfter,
  sanOf,
  toUci,
  turnOf,
  type Promotion,
} from "../lib/chess";
import { linkProps, navigate, paths } from "../lib/router";
import { formatDate, t, tCode } from "../i18n";
import { AnalysisPanel } from "./AnalysisPanel";
import { AskCard, type AskContext } from "./AskCard";
import { ClassGlyph } from "./ClassGlyph";
import { EvalBar, WdlLine } from "./EvalBar";
import { EvalGraph, type GraphMarker } from "./EvalGraph";
import { KeyMomentsCard } from "./KeyMomentsCard";
import { MoveCard } from "./MoveCard";
import { PracticeCard, type PracticePhase } from "./PracticeCard";
import { ReviewMoveList } from "./ReviewMoveList";
import { Dots, SummaryCard } from "./SummaryCard";
import { branchPlay, branchSeek, emptyBranch, movePrefix, plyOfFen, samePosition, type Branch } from "./branch";
import { MARKED } from "./classes";
import { expectedPoints, percent } from "./evalFormat";
import { TONE_BRUSH, type Anchor, type BranchKind, type CoachEntry, type ShownVariant, type Tone } from "./model";
import { announceXp } from "../training/xp";
import { errorCode, useReview } from "./useReview";
import { evalFor, useLiveEval, type LiveEval } from "./useLiveEval";
import { opponentName, variantLabel } from "../i18n/labels";

interface Practice {
  ply: number;
  kind: KeyMoment["kind"] | null;
  phase: PracticePhase;
  uci: string | null;
  result: TryResult | null;
  error: string | null;
}

type Mode =
  | { kind: "game" }
  | { kind: "variant"; shown: ShownVariant; index: number }
  | { kind: "analysis"; anchorPly: number; branch: Branch }
  | { kind: "practice"; practice: Practice };

const GAME: Mode = { kind: "game" };
const BRANCH_KINDS = new Set<Tone>(["mine", "better", "human", "refutation"]);

const other = (color: Color): Color => (color === "white" ? "black" : "white");
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

function safePlay(fen: string, ucis: string[]): string | null {
  try {
    return play(fen, ucis);
  } catch {
    return null;
  }
}

function sansFor(fen: string, ucis: string[]): string[] {
  const sans: string[] = [];
  let current = fen;
  try {
    for (const uci of ucis) {
      sans.push(sanOf(current, uci));
      current = play(current, [uci]);
    }
  } catch {
    // An illegal tail is simply not named.
  }
  return sans;
}

function arrow(uci: string | undefined, brush: string): DrawShape[] {
  if (!uci || uci.length < 4) return [];
  return [{ orig: uci.slice(0, 2) as Key, dest: uci.slice(2, 4) as Key, brush }];
}

const stored = (position: AnalysedPosition | undefined): LiveEval | null =>
  position ? { eval: position.eval, lines: position.lines, gameOver: null } : null;

/** "12. ♘f3" from the position before the move. */
const moveName = (fenBefore: string, san: string) => `${movePrefix(fenBefore)}\u00a0${figurine(san)}`;

/** ``initialPly`` opens the review at that position (the move played from it is the one discussed). */
export function ReviewScreen({ gameId, initialPly }: { gameId: string; initialPly?: number }) {
  const app = useApp();
  const { data, error, retry, setCoach } = useReview(gameId);
  const game = data?.game ?? null;
  const analysis = data?.status === "done" ? data.analysis : null;

  const [plyState, setPly] = useState<number | null>(initialPly ?? null);
  const [mode, setMode] = useState<Mode>(GAME);
  const [flipped, setFlipped] = useState(false);
  const [promotion, setPromotion] = useState<{ orig: Key; dest: Key; fen: string } | null>(null);
  const [syncKey, setSyncKey] = useState(0);
  const [coachCache, setCoachCache] = useState<Record<number, CoachEntry>>({});
  const [retrying, setRetrying] = useState(false);
  const [queueing, setQueueing] = useState(false);
  const [queueError, setQueueError] = useState<string | null>(null);
  const trySeq = useRef(0);
  const stageRef = useRef<HTMLDivElement>(null);
  const languageAsked = useRef(false);

  useEffect(() => {
    if (game?.status === "active") navigate(paths.game(gameId), { replace: true });
  }, [game?.status, gameId]);

  const moves = game?.moves;
  const ucis = useMemo(() => moves?.map((m) => m.uci) ?? [], [moves]);
  const sans = useMemo(() => moves?.map((m) => m.san) ?? [], [moves]);
  const startFen = game?.startFen ?? "";
  const fens = useMemo(() => {
    if (!startFen) return [];
    try {
      return positionsAfter(startFen, ucis);
    } catch {
      return [startFen];
    }
  }, [startFen, ucis]);

  const total = ucis.length;
  const ply = clamp(plyState ?? total, 0, total);
  /** The move the side cards talk about: the one played from the shown position (or the last one). */
  const index = clamp(ply, 0, Math.max(0, total - 1));
  const positions = analysis?.positions;

  const anchorFor = useCallback(
    (fen: string, near: number): Anchor | null => {
      const at = plyOfFen(fens, fen, near);
      return at < 0 ? null : { ply: at, prefix: [] };
    },
    [fens],
  );

  // ---- what the board shows -------------------------------------------------------------
  let fen = fens[ply] ?? startFen;
  let lastUci: string | undefined = ply > 0 ? ucis[ply - 1] : undefined;
  let shapes: DrawShape[] = [];
  let movable: Color | "both" | undefined;
  /** Off-game position as game position ``ply`` plus ``moves``; drives the live evaluation. */
  let offGame: { ply: number; moves: string[] } | null = null;

  if (mode.kind === "game") {
    const a = analysis?.moves[ply];
    if (a && ply < total) {
      shapes = [...arrow(a.uci, MARKED.has(a.cls) ? a.cls : "played"), ...(a.best && a.best.uci !== a.uci ? arrow(a.best.uci, "best") : [])];
    }
  } else if (mode.kind === "variant") {
    const { variant, anchor, tone } = mode.shown;
    const shown = variant.moves.slice(0, mode.index);
    fen = safePlay(variant.fen, shown) ?? variant.fen;
    lastUci = mode.index > 0 ? variant.moves[mode.index - 1] : anchor ? anchor.prefix[anchor.prefix.length - 1] ?? ucis[anchor.ply - 1] : undefined;
    shapes = arrow(variant.moves[mode.index], TONE_BRUSH[tone]);
    if (anchor) offGame = { ply: anchor.ply, moves: [...anchor.prefix, ...shown] };
  } else if (mode.kind === "analysis") {
    const line = mode.branch.moves.slice(0, mode.branch.cursor);
    fen = safePlay(fens[mode.anchorPly] ?? startFen, line) ?? fen;
    lastUci = line.length > 0 ? line[line.length - 1] : ucis[mode.anchorPly - 1];
    movable = "both";
    offGame = { ply: mode.anchorPly, moves: line };
  } else {
    const p = mode.practice;
    if (p.uci && (p.phase === "checking" || p.phase === "verdict")) {
      fen = safePlay(fens[p.ply], [p.uci]) ?? fen;
      lastUci = p.uci;
      if (p.phase === "verdict") offGame = { ply: p.ply, moves: [p.uci] };
    } else if (p.phase === "await") {
      movable = turnOf(fen);
    }
  }

  const evalRequest = offGame as { ply: number; moves: string[] } | null;
  const storedEval =
    evalRequest && evalRequest.moves.every((uci, k) => ucis[evalRequest.ply + k] === uci) ? stored(positions?.[evalRequest.ply + evalRequest.moves.length]) : null;
  const live = useLiveEval(gameId, analysis ? evalRequest : null, storedEval);
  const liveKey = evalRequest ? `${evalRequest.ply}:${evalRequest.moves.join(" ")}` : null;
  const liveResult = evalFor(live, liveKey, storedEval);
  const liveBusy = !storedEval && live.loading;
  const shownEval: Eval | null =
    mode.kind === "game" || (mode.kind === "practice" && mode.practice.phase !== "verdict")
      ? positions?.[ply]?.eval ?? null
      : liveResult?.eval ?? null;
  if (mode.kind === "analysis" && liveResult && !liveBusy) shapes = arrow(liveResult.lines[0]?.uci, "line");

  const dests = useMemo(() => (movable ? legalDests(fen) : undefined), [movable, fen]);

  // ---- navigation -------------------------------------------------------------------------
  const revealStage = useCallback(() => {
    // On phones the stage dissolves into one column, so the board itself is the scroll target.
    const stage = stageRef.current?.querySelector<HTMLElement>(".review__boardwrap") ?? stageRef.current;
    if (!stage || !window.matchMedia("(max-width: 899.98px)").matches) return;
    const box = stage.getBoundingClientRect();
    if (box.top < -box.height / 3 || box.top > window.innerHeight * 0.5) {
      const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      stage.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" });
    }
  }, []);

  const goGame = useCallback(
    (target: number) => {
      trySeq.current += 1;
      setPromotion(null);
      setMode(GAME);
      setPly(clamp(target, 0, total));
    },
    [total],
  );

  const backToGame = () => {
    trySeq.current += 1;
    setPromotion(null);
    setMode(GAME);
  };

  const step = (delta: number | "first" | "last") => {
    if (mode.kind === "variant") {
      const n = mode.shown.variant.moves.length;
      const next = delta === "first" ? 0 : delta === "last" ? n : clamp(mode.index + delta, 0, n);
      setMode({ ...mode, index: next });
      return;
    }
    if (mode.kind === "analysis") {
      const n = mode.branch.moves.length;
      const next = delta === "first" ? 0 : delta === "last" ? n : mode.branch.cursor + delta;
      setPromotion(null);
      setMode({ ...mode, branch: branchSeek(mode.branch, next) });
      return;
    }
    goGame(delta === "first" ? 0 : delta === "last" ? total : ply + delta);
  };

  const canBack = mode.kind === "variant" ? mode.index > 0 : mode.kind === "analysis" ? mode.branch.cursor > 0 : ply > 0 || mode.kind === "practice";
  const canForward =
    mode.kind === "variant"
      ? mode.index < mode.shown.variant.moves.length
      : mode.kind === "analysis"
        ? mode.branch.cursor < mode.branch.moves.length
        : ply < total;

  const keyHandler = useRef<(event: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (event: KeyboardEvent) => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || promotion) return;
    const target = event.target as HTMLElement | null;
    if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
    if (event.key === "ArrowLeft") step(-1);
    else if (event.key === "ArrowRight") step(1);
    else if (event.key === "Home") step("first");
    else if (event.key === "End") step("last");
    else if (event.key === "Escape" && mode.kind !== "game") backToGame();
    else return;
    event.preventDefault();
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => keyHandler.current(event);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ---- side lines ---------------------------------------------------------------------------
  const showVariant = (variant: Variant, tone: Tone, anchor: Anchor | null, from: number | null) => {
    if (variant.moves.length === 0) return;
    trySeq.current += 1;
    setPromotion(null);
    setMode({ kind: "variant", shown: { variant, tone, anchor, from }, index: 1 });
    revealStage();
  };

  const activeVariantId = mode.kind === "variant" ? mode.shown.variant.id : null;

  const showCoachLine = (variant: Variant, near: number) => {
    if (activeVariantId === variant.id) return backToGame();
    showVariant(variant, "coach", anchorFor(variant.fen, near), null);
  };

  const enterAnalysis = () => {
    if (mode.kind === "variant" && mode.shown.anchor) {
      const { anchor, variant } = mode.shown;
      setMode({
        kind: "analysis",
        anchorPly: anchor.ply,
        branch: {
          moves: [...anchor.prefix, ...variant.moves],
          sans: [...sansFor(fens[anchor.ply], anchor.prefix), ...variant.san],
          cursor: anchor.prefix.length + mode.index,
        },
      });
    } else if (mode.kind === "practice" && mode.practice.uci && mode.practice.phase === "verdict") {
      const p = mode.practice;
      setMode({ kind: "analysis", anchorPly: p.ply, branch: { moves: [p.uci as string], sans: sansFor(fens[p.ply], [p.uci as string]), cursor: 1 } });
    } else {
      setMode({ kind: "analysis", anchorPly: ply, branch: emptyBranch });
    }
    trySeq.current += 1;
    setPromotion(null);
  };

  const openBranch = (anchorPly: number, line: string[]) => {
    trySeq.current += 1;
    setPromotion(null);
    setMode({ kind: "analysis", anchorPly, branch: { moves: line, sans: sansFor(fens[anchorPly], line), cursor: line.length } });
  };

  // ---- practice ("Zkusit znovu") ----------------------------------------------------------------
  const startPractice = (at: number, kind: KeyMoment["kind"] | null, phase: PracticePhase) => {
    trySeq.current += 1;
    setPromotion(null);
    setPly(at);
    setMode({ kind: "practice", practice: { ply: at, kind, phase, uci: null, result: null, error: null } });
    setSyncKey((k) => k + 1);
    revealStage();
  };

  const revealSolution = (at: number) => {
    const a = analysis?.moves[at];
    setPly(at);
    if (!a) return goGame(at);
    if (a.better && a.better.moves.length > 0) showVariant(a.better, "better", anchorFor(a.better.fen, at), at);
    else if (a.best)
      showVariant({ id: `best-${at}`, label: t("branch.better"), fen: fens[at], moves: [a.best.uci], san: [a.best.san] }, "better", { ply: at, prefix: [] }, at);
    else showVariant(a.mine, "mine", anchorFor(a.mine.fen, at), at);
  };

  const submitTry = (uci: string) => {
    if (mode.kind !== "practice") return;
    const at = mode.practice.ply;
    const seq = ++trySeq.current;
    setMode({ kind: "practice", practice: { ...mode.practice, phase: "checking", uci, result: null, error: null } });
    api
      .tryMove(gameId, { ply: at, uci })
      .then((result) => {
        announceXp(result.xp);
        if (seq !== trySeq.current) return;
        setMode((m) => (m.kind === "practice" && m.practice.ply === at ? { kind: "practice", practice: { ...m.practice, phase: "verdict", result } } : m));
      })
      .catch((err: unknown) => {
        if (seq !== trySeq.current) return;
        const message = tCode("error", errorCode(err), "error.generic");
        setMode((m) =>
          m.kind === "practice" && m.practice.ply === at
            ? { kind: "practice", practice: { ...m.practice, phase: "await", uci: null, error: message } }
            : m,
        );
        setSyncKey((k) => k + 1);
      });
  };

  const showWhy = (p: Practice) => {
    const line = p.result?.line;
    if (!line || line.moves.length === 0 || !p.uci) return;
    const after = safePlay(fens[p.ply], [p.uci]);
    const anchor = samePosition(line.fen, fens[p.ply])
      ? { ply: p.ply, prefix: [] }
      : after && samePosition(line.fen, after)
        ? { ply: p.ply, prefix: [p.uci] }
        : anchorFor(line.fen, p.ply);
    showVariant(line, "try", anchor, null);
  };

  // ---- board moves ----------------------------------------------------------------------------
  const playMove = (uci: string) => {
    if (mode.kind === "analysis") {
      let san = uci;
      try {
        san = sanOf(fen, uci);
      } catch {
        setSyncKey((k) => k + 1);
        return;
      }
      setMode({ ...mode, branch: branchPlay(mode.branch, uci, san) });
    } else if (mode.kind === "practice" && mode.practice.phase === "await") {
      submitTry(uci);
    }
  };

  const onBoardMove = (orig: Key, dest: Key) => {
    if (needsPromotion(fen, orig, dest)) {
      setPromotion({ orig, dest, fen });
      return;
    }
    playMove(toUci(fen, orig, dest));
  };

  const onPromote = (piece: Promotion) => {
    if (promotion) playMove(toUci(promotion.fen, promotion.orig, promotion.dest, piece));
    setPromotion(null);
  };

  const cancelPromotion = () => {
    setPromotion(null);
    setSyncKey((k) => k + 1);
  };

  // ---- coach -----------------------------------------------------------------------------------
  const explain = async (at: number, more: boolean) => {
    setCoachCache((c) => ({ ...c, [at]: { ...c[at], loading: more ? "more" : "short", error: undefined } }));
    try {
      const text = await api.explain(gameId, { ply: at, more });
      setCoachCache((c) => ({ ...c, [at]: { ...c[at], [more ? "more" : "short"]: text, loading: undefined } }));
    } catch (err) {
      const message = tCode("error", errorCode(err), "error.coach_unavailable");
      setCoachCache((c) => ({ ...c, [at]: { ...c[at], loading: undefined, error: message } }));
    }
  };

  const retryCoach = async () => {
    setRetrying(true);
    try {
      setCoach(await api.retryReview(gameId));
    } catch (err) {
      app.toast(tCode("error", errorCode(err), "error.coach_unavailable"));
      if (analysis?.coach.status === "missing") setCoach({ status: "error" });
    } finally {
      setRetrying(false);
    }
  };

  // A summary written before a language switch is fetched once in the new language, never in bulk.
  const coachStatus = analysis?.coach.status;
  useEffect(() => {
    if (coachStatus !== "missing" || languageAsked.current) return;
    languageAsked.current = true;
    void retryCoach();
  }, [coachStatus]);

  const queueAnalysis = async () => {
    setQueueing(true);
    setQueueError(null);
    try {
      await api.analyse(gameId);
      retry();
    } catch (err) {
      setQueueError(tCode("error", errorCode(err), "error.generic"));
    } finally {
      setQueueing(false);
    }
  };

  const downloadPgn = async () => {
    if (!game) return;
    try {
      const text = await api.pgn(game.id);
      const url = URL.createObjectURL(new Blob([text], { type: "application/x-chess-pgn" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `tomchess-${new Date(game.createdAt).toISOString().slice(0, 10)}.pgn`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      app.toast(t("error.generic"));
    }
  };

  // ---- graph -------------------------------------------------------------------------------------
  const values = useMemo(() => positions?.map((p) => expectedPoints(p.eval)) ?? [], [positions]);
  const markers = useMemo<GraphMarker[]>(
    () => analysis?.moves.flatMap((m, i) => (m.by === "human" && MARKED.has(m.cls) ? [{ ply: i, cls: m.cls }] : [])) ?? [],
    [analysis],
  );
  const positionLabel = (p: number) => (p === 0 ? t("review.start") : moveName(fens[p - 1] ?? startFen, sans[p - 1] ?? ""));

  // ---- question context -----------------------------------------------------------------------------
  const contextMove = (at: number, line: string[]): string | null => {
    if (line.length === 0) return at === 0 ? null : positionLabel(at);
    const before = safePlay(fens[at] ?? startFen, line.slice(0, -1));
    const last = line[line.length - 1];
    if (!before) return positionLabel(at);
    let san = last;
    try {
      san = sanOf(before, last);
    } catch {
      // keep UCI
    }
    return moveName(before, san);
  };
  const askAt: { ply: number; moves: string[] } =
    mode.kind === "variant" && mode.shown.anchor
      ? { ply: mode.shown.anchor.ply, moves: [...mode.shown.anchor.prefix, ...mode.shown.variant.moves.slice(0, mode.index)] }
      : mode.kind === "analysis"
        ? { ply: mode.anchorPly, moves: mode.branch.moves.slice(0, mode.branch.cursor) }
        : { ply, moves: [] };
  const askMove = contextMove(askAt.ply, askAt.moves);
  const askContext: AskContext = { ...askAt, move: askMove, label: askMove === null ? t("ask.atStart") : t("ask.at", { move: askMove }) };

  const jumpToContext = (context: AskContext) => {
    if (context.moves.length === 0) goGame(context.ply);
    else openBranch(context.ply, context.moves);
    revealStage();
  };

  const showAnswerLine = (variant: Variant, context: AskContext) => {
    if (activeVariantId === variant.id) return backToGame();
    const at = safePlay(fens[context.ply] ?? startFen, context.moves);
    const anchor = at && samePosition(variant.fen, at) ? { ply: context.ply, prefix: context.moves } : anchorFor(variant.fen, context.ply);
    showVariant(variant, "coach", anchor, null);
  };

  // ---- states without a game -----------------------------------------------------------------------------
  if (!data) {
    if (error) {
      return (
        <div className="page review-error">
          <div className="notice notice--error" role="alert">
            <span>{tCode("error", errorCode(error), "error.generic")}</span>
            <button type="button" className="btn btn--quiet" onClick={retry}>
              {t("review.retry")}
            </button>
          </div>
          <a className="btn btn--quiet" {...linkProps(paths.games())}>
            <IconBack />
            {t("review.back")}
          </a>
        </div>
      );
    }
    return <ReviewSkeleton />;
  }

  if (!game || game.status === "active") return <ReviewSkeleton />;

  // ---- render ------------------------------------------------------------------------------------------------
  const you = game.humanColor;
  const orientation: Color = flipped ? other(you) : you;
  const status = data.status;
  const working = status === "queued" || status === "running";
  const coachOn = Boolean(analysis && analysis.coach.status !== "disabled");
  const branchTone = mode.kind === "variant" && mode.shown.from === index && BRANCH_KINDS.has(mode.shown.tone) ? (mode.shown.tone as BranchKind) : null;

  const caption: ReactNode = (() => {
    if (mode.kind === "variant") {
      const { tone, variant } = mode.shown;
      const name =
        tone === "coach" ? (variant.label && variantLabel(variant)) || t("branch.coach") : tone === "try" ? t("branch.try") : tone === "refutation" && analysis?.moves[index]?.by === "bot" ? t("branch.punish") : t(`branch.${tone}`);
      return (
        <>
          <span className="review__caption-name">{name}</span>
          <span className="review__caption-step">{t("branch.step", { i: mode.index, n: variant.moves.length })}</span>
        </>
      );
    }
    if (mode.kind === "analysis") {
      return (
        <>
          <span className="review__caption-name">{t("review.analysis")}</span>
          <span className="review__caption-step">{t("branch.step", { i: mode.branch.cursor, n: mode.branch.moves.length })}</span>
        </>
      );
    }
    if (mode.kind === "practice" && mode.practice.phase !== "verdict") {
      return <span className="review__caption-name">{t("review.hidden")}</span>;
    }
    if (total === 0) return <span className="review__caption-name">{t("review.start")}</span>;
    if (ply === total) return <span className="review__caption-name">{t("review.end")}</span>;
    const cls = analysis?.moves[ply]?.cls;
    return (
      <>
        <span className="review__caption-move san">{moveName(fens[ply], sans[ply])}</span>
        {cls && <ClassGlyph cls={cls} labelled />}
      </>
    );
  })();

  const focusCard = (() => {
    if (mode.kind === "analysis") {
      return (
        <AnalysisPanel
          tab={t("review.moveTab", { n: movePrefix(fens[mode.anchorPly] ?? startFen).replace(/\.$/, "") })}
          gameId={game.id}
          anchorPly={mode.anchorPly}
          anchorMove={mode.anchorPly > 0 ? moveName(fens[mode.anchorPly - 1], sans[mode.anchorPly - 1]) : undefined}
          startFen={fens[mode.anchorPly] ?? startFen}
          fen={fen}
          branch={mode.branch}
          live={liveResult}
          loading={liveBusy}
          error={live.error}
          onSeek={(cursor) => setMode({ ...mode, branch: branchSeek(mode.branch, cursor) })}
          onBack={backToGame}
        />
      );
    }
    if (mode.kind === "practice") {
      const p = mode.practice;
      return (
        <PracticeCard
          fen={fens[p.ply] ?? startFen}
          kind={p.kind}
          phase={p.phase}
          result={p.result}
          error={p.error}
          onTry={() => startPractice(p.ply, p.kind, "await")}
          onReveal={() => revealSolution(p.ply)}
          onShowSolution={() => revealSolution(p.ply)}
          onShowWhy={p.result && !p.result.accepted && p.result.line?.moves.length ? () => showWhy(p) : null}
          onCancel={backToGame}
        />
      );
    }
    return (
      <MoveCard
        analysis={analysis}
        moves={game.moves}
        fens={fens}
        index={index}
        activeBranch={branchTone}
        activeVariantId={activeVariantId}
        branchStep={mode.kind === "variant" ? { index: mode.index, total: mode.shown.variant.moves.length } : null}
        coach={coachCache[index]}
        onBranch={(kind, variant) => showVariant(variant, kind, anchorFor(variant.fen, kind === "refutation" ? index + 1 : index), index)}
        onBack={backToGame}
        onExplain={(more) => void explain(index, more)}
        onShowCoachLine={(variant) => showCoachLine(variant, index)}
        onTry={() => startPractice(index, null, "await")}
      />
    );
  })();

  // One way back to the game: the focus card offers it in analysis, practice and branch lines.
  const toolsBack = mode.kind === "variant" && !branchTone;

  const statusCard = (() => {
    if (analysis) return null;
    if (working) {
      return (
        <section className="card rv-card rv-summary rv-status" aria-live="polite">
          <div className="card__head">
            <h2 className="card__title rv-status__title">
              <Dots />
              {t("review.preparingTitle")}
            </h2>
          </div>
          <p className="rv-status__text">{t("review.preparingText")}</p>
        </section>
      );
    }
    if (status === "none") {
      return (
        <section className="card rv-card rv-summary rv-status">
          <div className="card__head">
            <h2 className="card__title">{t("review.title")}</h2>
          </div>
          <p className="rv-status__text">{t("review.none")}</p>
          {queueError && (
            <p className="notice notice--error" role="alert">
              {queueError}
            </p>
          )}
          <div className="rv-status__actions">
            <button type="button" className="btn btn--primary" disabled={queueing} onClick={() => void queueAnalysis()}>
              {queueing ? t("review.analyseBusy") : t("review.analyseNow")}
            </button>
          </div>
        </section>
      );
    }
    const key = status === "skipped" ? "review.skipped" : status === "error" ? "review.failed" : "review.unavailable";
    return (
      <section className="card rv-card rv-summary rv-status">
        <div className="card__head">
          <h2 className="card__title">{t("review.title")}</h2>
        </div>
        <p className="rv-status__text">{t(key)}</p>
        {status === "error" && (
          <>
            {queueError && (
              <p className="notice notice--error" role="alert">
                {queueError}
              </p>
            )}
            <div className="rv-status__actions">
              <button type="button" className="btn btn--primary" disabled={queueing} onClick={() => void queueAnalysis()}>
                {queueing ? t("review.analyseBusy") : t("review.analyseAgain")}
              </button>
            </div>
          </>
        )}
      </section>
    );
  })();

  return (
    <div className={`review review--${mode.kind}`}>
      <header className="review__bar">
        <a className="btn btn--quiet btn--icon" aria-label={t("review.back")} {...linkProps(paths.games())}>
          <IconBack />
        </a>
        <div className="review__title">
          <h1 className="review__pill">{t("review.tab")}</h1>
          <span className="review__meta">
            {opponentName(game.opponent)} · {formatDate(game.endedAt ?? game.createdAt)}
          </span>
        </div>
        <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.flip")} onClick={() => setFlipped((f) => !f)}>
          <IconFlip />
        </button>
      </header>

      <div className="review__layout">
        <div className="review__stage" ref={stageRef}>
          <div className="review__boardwrap">
            <EvalBar ev={shownEval} orientation={orientation} busy={liveBusy} />
            <div className="review__board">
              <Board
                fen={fen}
                orientation={orientation}
                turnColor={turnOf(fen)}
                movableColor={movable}
                dests={dests}
                lastMove={lastMoveKeys(lastUci)}
                check={isCheck(fen)}
                onMove={onBoardMove}
                syncKey={syncKey}
                shapes={shapes}
                label={t("review.board")}
              />
              {promotion && <PromotionPicker color={turnOf(promotion.fen)} onPick={onPromote} onCancel={cancelPromotion} />}
            </div>
          </div>
          <WdlLine ev={shownEval} />

          <nav className="review__nav" aria-label={t("review.position")}>
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.first")} disabled={!canBack} onClick={() => step("first")}>
              <IconFirst />
            </button>
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.prev")} disabled={!canBack} onClick={() => step(-1)}>
              <IconPrev />
            </button>
            <p className="review__caption" aria-live="polite">
              {caption}
            </p>
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.next")} disabled={!canForward} onClick={() => step(1)}>
              <IconNext />
            </button>
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.last")} disabled={!canForward} onClick={() => step("last")}>
              <IconLast />
            </button>
          </nav>

          {analysis && (
            <EvalGraph
              values={values}
              markers={markers}
              current={ply}
              onSeek={goGame}
              describe={(p) => t("eval.graphValue", { move: positionLabel(p), p: percent(values[p] ?? 0.5) })}
              detached={mode.kind !== "game"}
            />
          )}

          {(analysis || toolsBack) && (
            <div className="review__tools">
              {analysis && mode.kind !== "analysis" && (
                <button type="button" className="btn btn--quiet" onClick={enterAnalysis}>
                  <IconSearch />
                  {t("review.analyse")}
                </button>
              )}
              {toolsBack && (
                <button type="button" className="btn btn--quiet" onClick={backToGame}>
                  <IconX />
                  {t("review.backToGame")}
                </button>
              )}
            </div>
          )}
        </div>

        <div className="review__side">
          <div className="review__focus">
            {focusCard}
            {coachOn && (
              <AskCard gameId={game.id} context={askContext} activeVariantId={activeVariantId} onJump={jumpToContext} onShowLine={showAnswerLine} />
            )}
          </div>
          <div className="review__overview">
            {statusCard}
            {analysis && (
              <SummaryCard
                game={game}
                analysis={analysis}
                retrying={retrying}
                onRetryCoach={() => void retryCoach()}
                onShowVariant={(variant) => showCoachLine(variant, ply)}
                activeVariant={activeVariantId}
                onDownload={() => void downloadPgn()}
              />
            )}
            {analysis && (
              <KeyMomentsCard
                analysis={analysis}
                activePly={mode.kind === "practice" ? mode.practice.ply : null}
                onOpen={(at) => startPractice(at, analysis.keyMoments.find((m) => m.ply === at)?.kind ?? null, "hidden")}
                onTry={(at) => startPractice(at, analysis.keyMoments.find((m) => m.ply === at)?.kind ?? null, "await")}
              />
            )}
            <section className="card rv-card rv-list" aria-labelledby="rv-list-title">
              <div className="card__head">
                <h2 id="rv-list-title" className="card__title">
                  {t("game.moves")}
                </h2>
              </div>
              <ReviewMoveList
                sans={sans}
                classes={sans.map((_, i) => analysis?.moves[i]?.cls ?? null)}
                startPly={startFen.split(" ")[1] === "b" ? 1 : 0}
                firstMoveNumber={Number(startFen.split(" ")[5] ?? 1) || 1}
                current={mode.kind === "practice" && mode.practice.phase !== "verdict" ? ply - 1 : total ? index : -1}
                onSelect={(i) => {
                  goGame(i);
                  revealStage();
                }}
              />
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Same frame as the loaded screen so nothing jumps when the data arrives. */
function ReviewSkeleton() {
  return (
    <div className="review review--loading" aria-busy="true">
      <header className="review__bar">
        <a className="btn btn--quiet btn--icon" aria-label={t("review.back")} {...linkProps(paths.games())}>
          <IconBack />
        </a>
        <div className="review__title">
          <h1 className="review__pill">{t("review.tab")}</h1>
          <span className="review__meta">{t("review.loading")}</span>
        </div>
        <span className="review__bar-spacer" aria-hidden="true" />
      </header>
      <div className="review__layout">
        <div className="review__stage">
          <div className="review__boardwrap">
            <div className="evalbar evalbar--white evalbar--empty" aria-hidden="true" />
            <div className="review__board">
              <div className="board board--placeholder" />
            </div>
          </div>
          <div className="wdl wdl--empty" aria-hidden="true" />
          <div className="review__nav" aria-hidden="true">
            <span className="review__caption" />
          </div>
        </div>
        <div className="review__side">
          <div className="review__focus">
            <div className="card rv-card rv-skel" />
          </div>
          <div className="review__overview">
            <div className="card rv-card rv-skel rv-skel--tall" />
          </div>
        </div>
      </div>
    </div>
  );
}
