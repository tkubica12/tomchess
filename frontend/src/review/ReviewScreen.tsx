import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import { api } from "../api/client";
import type { AnalysedPosition, BranchReply, CoachAnswer, Color, Eval, Hint, KeyMoment, MoveRecord, TryResult, Variant } from "../api/types";
import { useApp } from "../app/context";
import { IconBack, IconBranch, IconFirst, IconFlip, IconLast, IconNext, IconPrev, IconReturn, IconX } from "../app/icons";
import { Board } from "../game/Board";
import type { PromptView } from "../game/CoachCard";
import { PromotionPicker } from "../game/PromotionPicker";
import { badgeTarget, gradeBadge, gradeLook } from "../game/liveCoach";
import { hintShapes, promptPosition } from "../game/promptView";
import { useCoachFeed } from "../game/useLiveCoach";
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
import { AltCard, type AltStatus } from "./AltCard";
import { AskCard, type AskContext } from "./AskCard";
import { ClassGlyph } from "./ClassGlyph";
import { tMove } from "./CoachProse";
import { EvalBar, PositionFacts } from "./EvalBar";
import { EvalGraph, type GraphMarker } from "./EvalGraph";
import { KeyMomentsCard } from "./KeyMomentsCard";
import { MoveCard } from "./MoveCard";
import { PracticeCard, type PracticePhase } from "./PracticeCard";
import { ReviewMoveList } from "./ReviewMoveList";
import { Dots, SummaryCard } from "./SummaryCard";
import {
  altSeen,
  branchRecords,
  leaveGame,
  loadAlt,
  loadCoachComments,
  MAX_BRANCH_MOVES,
  markAltSeen,
  moverAt,
  outcomeOf,
  saveAlt,
  saveCoachComments,
  sansOf,
  takeBack,
  type AltGame,
} from "./altGame";
import { branchPlay, branchSeek, lineAnchor, movePrefix, plyOfFen, samePosition } from "./branch";
import { MARKED } from "./classes";
import { expectedPoints } from "./evalFormat";
import { TONE_BRUSH, type Anchor, type BranchKind, type ShownVariant, type Tone } from "./model";
import { hintShapes as practiceHintShapes } from "../training/HintBox";
import { announceXp } from "../training/xp";
import { errorCode, useReview } from "./useReview";
import { useBranchBot } from "./useBranchBot";
import { evalFor, useLiveEval, type LiveEval } from "./useLiveEval";
import { opponentName, variantLabel } from "../i18n/labels";

interface Practice {
  ply: number;
  kind: KeyMoment["kind"] | null;
  phase: PracticePhase;
  uci: string | null;
  result: TryResult | null;
  error: string | null;
  /** Hints taken for this move; kept across tries of the same move. */
  hints: Hint[];
}

type Mode =
  | { kind: "game" }
  /** ``back``: the alternative game a line was opened from, to return to. */
  | { kind: "variant"; shown: ShownVariant; index: number; back?: AltGame }
  | { kind: "alt"; alt: AltGame }
  | { kind: "practice"; practice: Practice };

const GAME: Mode = { kind: "game" };
const BRANCH_KINDS = new Set<Tone>(["mine", "better", "human", "refutation"]);
const NO_MOVES: string[] = [];
const NO_RECORDS: MoveRecord[] = [];

const other = (color: Color): Color => (color === "white" ? "black" : "white");
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));
const startsWith = (line: readonly string[], prefix: readonly string[]) => prefix.every((uci, i) => line[i] === uci);

function safePlay(fen: string, ucis: string[]): string | null {
  try {
    return play(fen, ucis);
  } catch {
    return null;
  }
}

function arrow(uci: string | undefined, brush: string): DrawShape[] {
  if (!uci || uci.length < 4) return [];
  return [{ orig: uci.slice(0, 2) as Key, dest: uci.slice(2, 4) as Key, brush }];
}

const stored = (position: AnalysedPosition | undefined): LiveEval | null =>
  position ? { eval: position.eval, lines: position.lines, gameOver: null } : null;

/** "12. ♘f3" from the position before the move. */
const moveName = (fenBefore: string, san: string) => `${movePrefix(fenBefore)}\u00a0${figurine(san)}`;

/** Deep links identify a zero-based move. The replay cursor counts moves already played. */
export function ReviewScreen({ gameId, initialPly }: { gameId: string; initialPly?: number }) {
  const app = useApp();
  const { data, error, retry, setCoach } = useReview(gameId);
  const game = data?.game ?? null;
  const analysis = data?.status === "done" ? data.analysis : null;

  const [plyState, setPly] = useState<number | null>(initialPly === undefined ? null : initialPly + 1);
  const [mode, setMode] = useState<Mode>(GAME);
  const [flipped, setFlipped] = useState(false);
  const [promotion, setPromotion] = useState<{ orig: Key; dest: Key; fen: string } | null>(null);
  const [syncKey, setSyncKey] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const [queueing, setQueueing] = useState(false);
  const [queueError, setQueueError] = useState<string | null>(null);
  const trySeq = useRef(0);
  const stageRef = useRef<HTMLDivElement>(null);
  const focusRef = useRef<HTMLDivElement>(null);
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
  const index = ply - 1;
  const positions = analysis?.positions;

  const anchorFor = useCallback(
    (fen: string, near: number): Anchor | null => {
      const at = plyOfFen(fens, fen, near);
      return at < 0 ? null : { ply: at, prefix: [] };
    },
    [fens],
  );

  // ---- the alternative game ------------------------------------------------------------------
  const you: Color = game?.humanColor ?? "white";
  const [lastAlt, setLastAlt] = useState<AltGame | null>(null);
  const [seen, setSeen] = useState(altSeen);
  const [altComments, setAltComments] = useState(loadCoachComments);
  const altLoaded = useRef<string | null>(null);

  // The last alternative game of this game waits to be continued until a new one starts, also after a reload.
  useEffect(() => {
    if (fens.length === 0 || altLoaded.current === gameId) return;
    altLoaded.current = gameId;
    setLastAlt(loadAlt(gameId, fens));
  }, [gameId, fens]);

  useEffect(() => {
    if (mode.kind !== "alt") return;
    setLastAlt(mode.alt);
    saveAlt(gameId, mode.alt);
  }, [mode, gameId]);

  // A long question thread can leave the desktop panel scrolled below the new game's controls.
  useEffect(() => {
    if (mode.kind === "alt" && focusRef.current) focusRef.current.scrollTop = 0;
  }, [mode.kind]);

  const alt = mode.kind === "alt" ? mode.alt : null;
  const altMoves = alt?.branch.moves ?? NO_MOVES;
  const altSans = alt?.branch.sans ?? NO_MOVES;
  const altStart = alt ? fens[alt.anchorPly] ?? startFen : startFen;
  const altFens = useMemo(() => {
    if (!altStart) return [];
    try {
      return positionsAfter(altStart, altMoves);
    } catch {
      return [altStart];
    }
  }, [altStart, altMoves]);
  const altTip = altFens[altFens.length - 1] ?? altStart;
  const altOver = useMemo(() => alt
    ? outcomeOf(altTip, [...fens.slice(0, alt.anchorPly), ...altFens.slice(0, -1)], alt.branch.gameOver)
    : null, [alt, altTip, fens, altFens]);

  // The game's own bot answers for the opponent at the end of the line.
  const atLimit = altMoves.length >= MAX_BRANCH_MOVES;
  const botWanted = Boolean(alt && analysis && alt.respond && altMoves.length && !atLimit && !altOver && turnOf(altTip) !== you);
  const onBotReply = useCallback((asked: string[], reply: BranchReply | { gameOver: string }) => {
    setMode((m) => {
      if (m.kind !== "alt") return m;
      const b = m.alt.branch;
      if (b.moves !== asked || b.gameOver) return m;
      if (!("uci" in reply)) return { kind: "alt", alt: { ...m.alt, branch: { ...b, gameOver: reply.gameOver } } };
      if (!m.alt.respond) return m;
      // Browsing an earlier move, the board stays there; at the end of the line it follows the answer.
      const atTip = b.cursor === b.moves.length;
      const branch = {
        moves: [...b.moves, reply.uci], sans: [...b.sans, reply.san], cursor: atTip ? b.cursor + 1 : b.cursor,
        gameOver: reply.gameOver ?? undefined,
      };
      return { kind: "alt", alt: { ...m.alt, branch } };
    });
  }, []);
  const bot = useBranchBot({ gameId, anchorPly: alt?.anchorPly ?? 0, moves: altMoves, want: botWanted, onReply: onBotReply });
  const botBusy = botWanted && bot.phase !== "error";

  // The live coach grades the player's moves as in a training game; the review's own values come first.
  const altRecords = useMemo(
    () => (altMoves.length > 0 ? branchRecords(altStart, { moves: altMoves, sans: altSans }, you) : NO_RECORDS),
    [altStart, altMoves, altSans, you],
  );
  const altCoach = useCoachFeed({
    id: alt ? `${gameId}:${alt.anchorPly}:${alt.serial}` : null,
    moves: altRecords,
    active: Boolean(alt && analysis),
    comments: altComments,
    skipExisting: false,
    fetch: (at, signal, confirm) =>
      api.branchComment(gameId, { ply: alt?.anchorPly ?? 0, moves: altMoves.slice(0, at + 2), at, comments: altComments, confirm }, signal),
    saveComments: async (on) => {
      saveCoachComments(on);
      setAltComments(on);
    },
  });
  const altGraded = alt ? badgeTarget(altRecords, altCoach.comments) : null;
  const altPrompt = altGraded && altCoach.enabled && gradeLook(altGraded.comment) !== "pending" ? altGraded.comment.prompt : undefined;
  const altSolution = altPrompt && altCoach.revealed.solution ? altPrompt.solution : undefined;
  const altHinted = altPrompt && altCoach.revealed.hint && !altCoach.revealed.solution ? altPrompt : undefined;

  // ---- what the board shows -------------------------------------------------------------
  let fen = fens[ply] ?? startFen;
  let lastUci: string | undefined = ply > 0 ? ucis[ply - 1] : undefined;
  let shapes: DrawShape[] = [];
  let movable: Color | undefined;
  /** Off-game position as game position ``ply`` plus ``moves``; drives the live evaluation. */
  let offGame: { ply: number; moves: string[] } | null = null;

  if (mode.kind === "game") {
    const a = analysis?.moves[index];
    if (a) {
      shapes = [...arrow(a.uci, "played"), ...(a.best && a.best.uci !== a.uci ? arrow(a.best.uci, "best") : [])];
    }
    // Any other move on the board starts an alternative game from here.
    if (analysis) movable = turnOf(fen);
  } else if (mode.kind === "variant") {
    const { variant, anchor, tone } = mode.shown;
    const shown = variant.moves.slice(0, mode.index);
    fen = safePlay(variant.fen, shown) ?? variant.fen;
    lastUci = mode.index > 0 ? variant.moves[mode.index - 1] : anchor ? anchor.prefix[anchor.prefix.length - 1] ?? ucis[anchor.ply - 1] : undefined;
    shapes = mode.index === 0 ? arrow(variant.moves[0], TONE_BRUSH[tone])
      : arrow(lastUci, tone === "refutation" && mode.index > 1 ? "line" : TONE_BRUSH[tone]);
    if (anchor) offGame = { ply: anchor.ply, moves: [...anchor.prefix, ...shown] };
    if (anchor && analysis) movable = turnOf(fen);
  } else if (mode.kind === "alt") {
    const { branch, anchorPly } = mode.alt;
    fen = altFens[branch.cursor] ?? altStart;
    lastUci = branch.cursor > 0 ? branch.moves[branch.cursor - 1] : ucis[anchorPly - 1];
    const atTip = branch.cursor === branch.moves.length;
    if (!atTip || (!botBusy && !altOver && !atLimit)) movable = turnOf(fen);
    offGame = { ply: anchorPly, moves: branch.moves.slice(0, branch.cursor) };
  } else {
    const p = mode.practice;
    fen = fens[p.ply];
    lastUci = ucis[p.ply - 1];
    if (p.uci && (p.phase === "checking" || p.phase === "verdict")) {
      fen = safePlay(fen, [p.uci]) ?? fen;
      lastUci = p.uci;
      if (p.phase === "verdict") offGame = { ply: p.ply, moves: [p.uci] };
      // From the move just tried the game can go on as an alternative game.
      if (p.phase === "verdict" && p.result && analysis) movable = turnOf(fen);
    } else if (p.phase === "await") {
      movable = turnOf(fen);
      shapes = practiceHintShapes(p.hints);
    }
  }

  const evalRequest = offGame as { ply: number; moves: string[] } | null;
  const storedEval =
    evalRequest && evalRequest.moves.every((uci, k) => ucis[evalRequest.ply + k] === uci) ? stored(positions?.[evalRequest.ply + evalRequest.moves.length]) : null;
  const live = useLiveEval(gameId, analysis ? evalRequest : null, storedEval);
  const liveKey = evalRequest ? `${evalRequest.ply}:${evalRequest.moves.join(" ")}` : null;
  const liveResult = evalFor(live, liveKey, storedEval);
  useEffect(() => {
    if (alt && alt.branch.cursor === altMoves.length && !altOver && liveResult?.gameOver) {
      onBotReply(altMoves, { gameOver: liveResult.gameOver });
    }
  }, [alt, altOver, altMoves, liveResult, onBotReply]);
  const liveBusy = Boolean(evalRequest && !storedEval && live.loading);
  const shownEval: Eval | null = mode.kind === "game" ? positions?.[ply]?.eval ?? null : liveResult?.eval ?? null;

  if (mode.kind === "alt") {
    const { branch, respond } = mode.alt;
    // Moving both sides, the engine shows its move; against the bot that would give the game away.
    const list: DrawShape[] = !respond && liveResult && !liveBusy ? arrow(liveResult.lines[0]?.uci, "line") : [];
    list.push(...hintShapes(altHinted, fen));
    const first = altSolution?.moves[0];
    if (altSolution && first && samePosition(altSolution.fen, fen)) list.push(...arrow(first, "best"));
    if (altGraded?.comment.cls && (branch.cursor === branch.moves.length || branch.cursor === altGraded.ply + 1)) {
      list.push(gradeBadge(altGraded.uci.slice(2, 4) as Key, altGraded.comment.cls, gradeLook(altGraded.comment)));
    }
    shapes = list;
  }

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
    // A line opened from an alternative game leads back into it.
    setMode(mode.kind === "variant" && mode.back ? { kind: "alt", alt: mode.back } : GAME);
  };

  const leaveAlt = () => {
    if (mode.kind !== "alt") return;
    goGame(mode.alt.anchorPly);
    revealStage();
  };

  const setAlt = (next: AltGame) => {
    trySeq.current += 1;
    setPromotion(null);
    setMode({ kind: "alt", alt: next });
  };

  const seekAlt = (cursor: number) => {
    if (mode.kind === "alt") setAlt({ ...mode.alt, branch: branchSeek(mode.alt.branch, cursor) });
  };

  const step = (delta: number | "first" | "last") => {
    if (mode.kind === "variant") {
      const n = mode.shown.variant.moves.length;
      const next = delta === "first" ? 0 : delta === "last" ? n : clamp(mode.index + delta, 0, n);
      setMode({ ...mode, index: next });
      return;
    }
    if (mode.kind === "alt") {
      const n = mode.alt.branch.moves.length;
      seekAlt(delta === "first" ? 0 : delta === "last" ? n : mode.alt.branch.cursor + delta);
      return;
    }
    const cursor = mode.kind === "practice" ? mode.practice.ply : ply;
    goGame(delta === "first" ? 0 : delta === "last" ? total : cursor + delta);
  };

  const canBack = mode.kind === "variant" ? mode.index > 0 : mode.kind === "alt" ? mode.alt.branch.cursor > 0 : ply > 0 || mode.kind === "practice";
  const canForward =
    mode.kind === "variant"
      ? mode.index < mode.shown.variant.moves.length
      : mode.kind === "alt"
        ? mode.alt.branch.cursor < mode.alt.branch.moves.length
        : ply < total || mode.kind === "practice";

  const keyHandler = useRef<(event: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (event: KeyboardEvent) => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || promotion) return;
    const target = event.target as HTMLElement | null;
    if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
    if (event.key === "ArrowLeft") step(-1);
    else if (event.key === "ArrowRight") step(1);
    else if (event.key === "Home") step("first");
    else if (event.key === "End") step("last");
    else if (event.key === "Escape" && mode.kind === "alt") leaveAlt();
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
  const showVariant = (variant: Variant, tone: Tone, anchor: Anchor | null, from: number | null, back?: AltGame) => {
    if (variant.moves.length === 0) return;
    if (anchor && anchor.prefix.length + variant.moves.length > MAX_BRANCH_MOVES) return app.toast(t("alt.limit"));
    trySeq.current += 1;
    setPromotion(null);
    // Leave a suggested move for the player to make. An opponent's what-if move is already on the board.
    const index = anchor && tone !== "mine" && turnOf(variant.fen) === you ? 0 : 1;
    setMode({ kind: "variant", shown: { variant, tone, anchor, from }, index, back });
    revealStage();
  };

  const activeVariant = mode.kind === "variant" ? mode.shown.variant : null;
  const activeVariantId = activeVariant?.id ?? null;

  const showCoachLine = (variant: Variant, near: number) => {
    if (activeVariant === variant) return backToGame();
    showVariant(variant, "coach", anchorFor(variant.fen, near), null);
  };

  /**
   * A move off the game's path, from game position ``at`` along ``line``, starts an alternative game where the line
   * leaves the game (a move the game played only steps on in the review). A line that goes on from where ``from`` has
   * got to stays that game: its grades and switches carry on.
   */
  const startAlt = (at: number, line: string[], from?: AltGame) => {
    const left = leaveGame(ucis, at, line);
    if (left.moves.length > MAX_BRANCH_MOVES) {
      setSyncKey((k) => k + 1);
      return app.toast(t("alt.limit"));
    }
    if (left.moves.length === 0) {
      goGame(left.ply);
      return;
    }
    const sans = sansOf(fens[left.ply] ?? startFen, left.moves);
    if (!sans) {
      setSyncKey((k) => k + 1);
      return;
    }
    const same = from && from.anchorPly === left.ply && startsWith(left.moves, from.branch.moves.slice(0, from.branch.cursor));
    setAlt({
      anchorPly: left.ply,
      branch: { moves: left.moves, sans, cursor: left.moves.length },
      respond: same ? from.respond : true,
      serial: same ? from.serial : Date.now(),
    });
    if (!seen) {
      markAltSeen();
      setSeen(true);
    }
  };

  const resumeAlt = (saved: AltGame, cursor = saved.branch.cursor) => {
    setAlt({ ...saved, branch: branchSeek(saved.branch, cursor) });
    revealStage();
  };

  // ---- practice ("Procvičit tah") ---------------------------------------------------------------
  const startPractice = (at: number, kind: KeyMoment["kind"] | null, phase: PracticePhase) => {
    trySeq.current += 1;
    setPromotion(null);
    setPly(at + 1);
    setMode((m) => ({
      kind: "practice",
      practice: { ply: at, kind, phase, uci: null, result: null, error: null, hints: m.kind === "practice" && m.practice.ply === at ? m.practice.hints : [] },
    }));
    setSyncKey((k) => k + 1);
    revealStage();
  };

  const revealSolution = (at: number) => {
    const a = analysis?.moves[at];
    setPly(at + 1);
    if (!a) return goGame(at + 1);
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
    if (mode.kind === "game") {
      startAlt(ply, [uci]);
    } else if (mode.kind === "variant") {
      const { anchor, variant } = mode.shown;
      if (!anchor) return;
      // Arrows step through a suggestion; playing it on the board is a move against the original game.
      startAlt(anchor.ply, [...anchor.prefix, ...variant.moves.slice(0, mode.index), uci], mode.back);
    } else if (mode.kind === "alt") {
      const a = mode.alt;
      // At the point where the line left the game, the game's own move rejoins the review.
      if (a.branch.cursor === 0 && ucis[a.anchorPly] === uci) {
        goGame(a.anchorPly + 1);
        return;
      }
      let san = uci;
      try {
        san = sanOf(fen, uci);
      } catch {
        setSyncKey((k) => k + 1);
        return;
      }
      setAlt({ ...a, branch: branchPlay(a.branch, uci, san) });
    } else if (mode.kind === "practice" && mode.practice.phase === "await") {
      submitTry(uci);
    } else if (mode.kind === "practice" && mode.practice.phase === "verdict" && mode.practice.uci) {
      startAlt(mode.practice.ply, [mode.practice.uci, uci]);
    }
  };

  const takeBackAlt = () => {
    if (mode.kind !== "alt") return;
    const a = mode.alt;
    setAlt({ ...a, branch: takeBack(a.branch, altStart, you, a.respond) });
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
  const retryCoach = async () => {
    setRetrying(true);
    try {
      setCoach(await api.retryReview(gameId));
    } catch (err) {
      app.toast(tCode("error", errorCode(err), "error.coach_unavailable"));
      if (analysis?.coach.status === "missing") setCoach({ ...analysis.coach, status: "error", preparing: [] });
    } finally {
      setRetrying(false);
    }
  };

  // Prepare only the game opened, including after a language or teaching-version change.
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
  const askAt = evalRequest ?? { ply, moves: [] };
  const askMove = contextMove(askAt.ply, askAt.moves);
  const askContext: AskContext = { ...askAt, move: askMove, label: askMove === null ? t("ask.atStart") : t("ask.at", { move: askMove }) };

  /** A question's position: in the game, in the alternative game it was asked in, or shown as a line to play on from. */
  const jumpToContext = (context: AskContext) => {
    const left = leaveGame(ucis, context.ply, context.moves);
    const saved = mode.kind === "alt" ? mode.alt : lastAlt;
    if (left.moves.length === 0) {
      goGame(left.ply);
    } else if (saved && saved.anchorPly === left.ply && startsWith(saved.branch.moves, left.moves)) {
      resumeAlt(saved, left.moves.length);
      return;
    } else {
      const variant: Variant = {
        id: `ask-at-${left.ply}-${left.moves.join("-")}`,
        label: t("review.position"),
        fen: fens[left.ply] ?? startFen,
        moves: left.moves,
        san: sansOf(fens[left.ply] ?? startFen, left.moves) ?? [],
      };
      trySeq.current += 1;
      setPromotion(null);
      setMode({ kind: "variant", shown: { variant, tone: "ask", anchor: { ply: left.ply, prefix: [] }, from: null }, index: left.moves.length });
    }
    revealStage();
  };

  const showAnswerLine = (variant: Variant, answer: CoachAnswer, asked: AskContext) => {
    // Variant IDs such as "ask-best" are local to one answer, not unique across the thread.
    if (activeVariant === variant) return backToGame();
    const anchor = lineAnchor(fens, variant.fen, answer) ?? lineAnchor(fens, variant.fen, asked) ?? anchorFor(variant.fen, answer.ply);
    if (!anchor) return app.toast(t("error.invalid_branch"));
    showVariant(variant, "ask", anchor, null, mode.kind === "alt" ? mode.alt : mode.kind === "variant" ? mode.back : undefined);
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
  const orientation: Color = flipped ? other(you) : you;
  const status = data.status;
  const working = status === "queued" || status === "running";
  const coachOn = Boolean(analysis && analysis.coach.status !== "disabled");
  const showingAnswer = mode.kind === "variant" && mode.shown.tone === "ask";
  const suggestion = mode.kind === "variant" && mode.index === 0 && mode.shown.tone !== "mine" && movable === you
    ? moveName(fen, mode.shown.variant.san[0]) : null;
  const branchTone = mode.kind === "variant" && mode.shown.from === index && BRANCH_KINDS.has(mode.shown.tone) ? (mode.shown.tone as BranchKind) : null;

  /** "after 12. ♘f3" (or the "what if" of an opponent's move) for an alternative game. */
  const altFrom = (a: AltGame): string => {
    const start = fens[a.anchorPly] ?? startFen;
    if (a.branch.moves.length > 0 && moverAt(start, 0) !== you) return t("alt.whatIf", { move: moveName(start, a.branch.sans[0]) });
    return a.anchorPly === 0 ? t("alt.fromStart") : t("alt.from", { move: moveName(fens[a.anchorPly - 1], sans[a.anchorPly - 1]) });
  };
  const altAnchorFrom = (a: AltGame): string =>
    a.anchorPly === 0 ? t("alt.fromStart") : t("alt.from", { move: moveName(fens[a.anchorPly - 1], sans[a.anchorPly - 1]) });

  const caption: ReactNode = (() => {
    if (mode.kind === "variant") {
      const { tone, variant } = mode.shown;
      const name = tone === "coach" || tone === "ask"
        ? (variant.label && variantLabel(variant)) || t("branch.coach")
        : tone === "refutation" && analysis?.moves[index]?.by === "bot" ? t("branch.punish") : t(`branch.${tone}`);
      return (
        <>
          <span className="review__caption-name">{suggestion && variant.id === "ask-move" ? suggestion : name}</span>
          <span className="review__caption-step">{t("branch.step", { i: mode.index, n: variant.moves.length })}</span>
        </>
      );
    }
    if (mode.kind === "alt") {
      const { branch } = mode.alt;
      const c = branch.cursor;
      return (
        <>
          {c === 0 ? (
            <span className="review__caption-name">{t("alt.branchPoint")}</span>
          ) : (
            <span className="review__caption-move san">{moveName(altFens[c - 1] ?? altStart, branch.sans[c - 1])}</span>
          )}
          {botBusy ? (
            <span className="review__caption-think">
              <Dots />
              <span className="sr-only">{t(bot.phase === "waking" ? "alt.waking" : "alt.thinking")}</span>
            </span>
          ) : (
            <span className="review__caption-step">{t("branch.step", { i: c, n: branch.moves.length })}</span>
          )}
        </>
      );
    }
    if (mode.kind === "practice") {
      return <span className="review__caption-name">{mode.practice.result ? figurine(mode.practice.result.san) : t("review.hidden")}</span>;
    }
    if (ply === 0) return <span className="review__caption-name">{t("review.start")}</span>;
    const cls = analysis?.moves[index]?.cls;
    return (
      <>
        <span className="review__caption-move san">{moveName(fens[index], sans[index])}</span>
        {cls && <ClassGlyph cls={cls} labelled />}
      </>
    );
  })();

  const altStatus = (a: AltGame): AltStatus => {
    if (a.branch.cursor < a.branch.moves.length) return { kind: "browsing" };
    if (altOver) {
      if (altOver.kind === "stalemate") return { kind: "over", text: t("alt.stalemate") };
      if (altOver.kind === "material") return { kind: "over", text: t("alt.material") };
      if (altOver.kind === "draw") {
        const reason = altOver.reason;
        const text = reason === "fivefold_repetition" || reason === "seventyfive_moves"
          ? `${t("result.draw")} · ${t(`reason.${reason}`)}` : t("result.draw");
        return { kind: "over", text };
      }
      const text = a.respond ? (altOver.winner === you ? t("alt.won") : t("alt.lost")) : t(altOver.winner === "white" ? "alt.whiteMates" : "alt.blackMates");
      return { kind: "over", text };
    }
    if (atLimit) return { kind: "over", text: t("alt.limit") };
    if (botWanted) return bot.phase === "error" ? { kind: "failed" } : bot.phase === "waking" ? { kind: "waking" } : { kind: "thinking" };
    if (a.respond && turnOf(altTip) === you) return { kind: "turn" };
    return { kind: "side", white: turnOf(altTip) === "white" };
  };

  // A prompt is about the position right before or after the graded move; the card can show it and come back.
  const altPromptAt = altGraded && altCoach.enabled ? promptPosition(altGraded.comment.prompt?.solution?.fen, altGraded.ply, altFens) : null;
  const altView: PromptView | null =
    alt && altPromptAt
      ? {
          after: altPromptAt.after,
          shown: alt.branch.cursor === altPromptAt.ply,
          live: alt.branch.cursor === alt.branch.moves.length,
          show: () => seekAlt(altPromptAt.ply),
          back: () => seekAlt(alt.branch.moves.length),
        }
      : null;

  const focusCard = (() => {
    if (showingAnswer) return null;
    if (mode.kind === "alt") {
      const a = mode.alt;
      return (
        <AltCard
          game={{ moves: altRecords, startFen: altStart }}
          branch={a.branch}
          from={altFrom(a)}
          opponent={data.branchOpponent ? opponentName(data.branchOpponent) : null}
          status={altStatus(a)}
          side={turnOf(altTip)}
          respond={a.respond}
          coach={altCoach}
          view={altView}
          canTakeBack={a.branch.moves.length > 0}
          live={liveResult}
          evaluating={liveBusy}
          evalError={live.error}
          fen={fen}
          onSeek={seekAlt}
          onTakeBack={takeBackAlt}
          onRetry={bot.retry}
          onRespond={(on) => setAlt({ ...a, respond: on })}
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
          onPlayOn={p.uci && p.phase === "verdict" && analysis ? () => startAlt(p.ply, [p.uci as string]) : null}
          hints={p.hints}
          onHint={(hint) =>
            setMode((m) => (m.kind === "practice" && m.practice.ply === p.ply ? { kind: "practice", practice: { ...m.practice, hints: [...m.practice.hints, hint] } } : m))
          }
          loadHint={(level) => api.tryHint(gameId, { ply: p.ply, level })}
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
        onBranch={(kind, variant) => showVariant(variant, kind, anchorFor(variant.fen, kind === "refutation" ? index + 1 : index), index)}
        onBack={backToGame}
        onShowCoachLine={(variant) => showCoachLine(variant, index)}
        onTry={() => startPractice(index, null, "await")}
      />
    );
  })();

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
            <PositionFacts
              fen={fen}
              player={you}
              ev={shownEval}
              busy={liveBusy}
              result={mode.kind === "game" && ply === total ? game.result : null}
            />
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
                blockTouchScroll={mode.kind === "alt" || mode.kind === "practice"}
              />
              {promotion && <PromotionPicker color={turnOf(promotion.fen)} onPick={onPromote} onCancel={cancelPromotion} />}
            </div>
          </div>

          <nav className={`review__nav${alt ? " review__nav--alt" : ""}`} aria-label={t(alt ? "alt.title" : "review.position")}>
            {alt && (
              <div className="review__altbar">
                <span className="review__alttag">
                  <IconBranch />
                  {t("alt.title")}
                </span>
                <span className="review__altfrom">{altAnchorFrom(alt)}</span>
                <button type="button" className="btn btn--quiet review__altback" onClick={leaveAlt}>
                  <IconReturn />
                  {t("alt.back")}
                </button>
              </div>
            )}
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.first")} disabled={!canBack} onClick={() => step("first")}>
              <IconFirst />
            </button>
            <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.prev")} disabled={!canBack} onClick={() => step(-1)}>
              <IconPrev />
            </button>
            {mode.kind === "variant" ? (
              <button type="button" className="review__caption review__return" onClick={backToGame} title={t(mode.back ? "alt.resume" : "review.backToGame")}>
                <IconX />
                <span className="sr-only">{t(mode.back ? "alt.resume" : "review.backToGame")}: </span>
                {caption}
              </button>
            ) : (
              <p className="review__caption" aria-live="polite">{caption}</p>
            )}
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
              current={mode.kind === "practice" ? mode.practice.ply : evalRequest?.ply ?? ply}
              onSeek={goGame}
              player={you}
              move={evalRequest ? contextMove(evalRequest.ply, evalRequest.moves) ?? t("review.start") : positionLabel(ply)}
              branch={mode.kind === "game" ? undefined : shownEval ? expectedPoints(shownEval) : null}
            />
          )}

          {suggestion ? (
            <div className="review__tools">
              <p className="review__hint"><IconBranch />{tMove("variant.play", suggestion)}</p>
            </div>
          ) : analysis && mode.kind === "game" && (lastAlt?.branch.moves.length || !seen) ? (
            <div className="review__tools">
              {lastAlt && lastAlt.branch.moves.length > 0 ? (
                <button type="button" className="btn btn--quiet review__resume" onClick={() => resumeAlt(lastAlt)}>
                  <IconBranch />
                  <span className="review__resume-text">
                    {t("alt.resume")}
                    <span className="review__resume-from">{altAnchorFrom(lastAlt)}</span>
                  </span>
                </button>
              ) : (
                <p className="review__hint">
                  <IconBranch />
                  {t("alt.hint")}
                </p>
              )}
            </div>
          ) : null}
        </div>

        <div className="review__side">
          <div className="review__focus" ref={focusRef}>
            {focusCard}
            {coachOn && (
              <AskCard gameId={game.id} context={askContext} activeVariant={activeVariant} hidden={mode.kind === "practice"} onJump={jumpToContext} onShowLine={showAnswerLine} />
            )}
          </div>
          <div className="review__overview">
            {statusCard}
            {analysis && !alt && !showingAnswer && mode.kind !== "practice" && (
              <SummaryCard
                game={game}
                analysis={analysis}
                retrying={retrying}
                onRetryCoach={() => void retryCoach()}
                onShowVariant={(variant) => showCoachLine(variant, ply)}
                activeVariant={activeVariantId}
                onDownload={() => void downloadPgn()}
                onShowMove={(move) => {
                  goGame(move + 1);
                  revealStage();
                }}
                activeMove={mode.kind === "game" ? index : null}
              />
            )}
            {analysis && !alt && !showingAnswer && (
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
                  {t(alt || mode.kind === "variant" ? "review.original" : "game.moves")}
                </h2>
              </div>
              <ReviewMoveList
                sans={sans}
                classes={sans.map((_, i) => analysis?.moves[i]?.cls ?? null)}
                startPly={startFen.split(" ")[1] === "b" ? 1 : 0}
                firstMoveNumber={Number(startFen.split(" ")[5] ?? 1) || 1}
                current={
                  mode.kind === "practice" && mode.practice.phase !== "verdict" ? mode.practice.ply - 1 : evalRequest ? evalRequest.ply - 1 : index
                }
                onSelect={(i) => {
                  goGame(i + 1);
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
