import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Color, SetupChoice } from "../api/types";
import { ApiError, api } from "../api/client";
import { useApp } from "../app/context";
import { Tempo } from "../app/Tempo";
import {
  IconBack,
  IconDownload,
  IconFirst,
  IconFlag,
  IconFlip,
  IconHalf,
  IconLast,
  IconNext,
  IconPause,
  IconPrev,
  IconUndo,
  IconX,
} from "../app/icons";
import { lastMoveKeys, legalDests, needsPromotion, positionsAfter, toUci, type Promotion } from "../lib/chess";
import { clockAt, isLowTime } from "../lib/clock";
import { linkProps, navigate, paths } from "../lib/router";
import { useNow } from "../lib/useNow";
import { t } from "../i18n";
import { Board } from "./Board";
import { MoveList } from "./MoveList";
import { ClockCard, PlayerStrip } from "./PlayerStrip";
import { PromotionPicker } from "./PromotionPicker";
import { useGame } from "./useGame";
import { GameOverCard } from "./GameOverCard";
import { CoachCard, restoreBoardView, type PromptView } from "./CoachCard";
import { useLiveCoach } from "./useLiveCoach";
import { badgeTarget, gradeBadge, gradeLook } from "./liveCoach";
import { hintShapes, previewOf, previewStatus, promptPosition, shownCheck } from "./promptView";
import { samePosition } from "../review/branch";
import { opponentHint, opponentName } from "../i18n/labels";

const other = (color: Color): Color => (color === "white" ? "black" : "white");

export function GameScreen({ gameId }: { gameId: string }) {
  const app = useApp();
  const game = useGame(gameId);
  const { state, pending } = game;
  const [flipped, setFlipped] = useState(false);
  const [viewPly, setViewPly] = useState<number | null>(null);
  const [promotion, setPromotion] = useState<{ orig: Key; dest: Key } | null>(null);
  const [syncKey, setSyncKey] = useState(0);
  const [confirmResign, setConfirmResign] = useState(false);
  const [activeElsewhere, setActiveElsewhere] = useState<string | null>(null);
  const coach = useLiveCoach(state, game.applyState);

  const ucis = useMemo(() => state?.moves.map((m) => m.uci) ?? [], [state?.moves]);
  const positions = useMemo(() => (state ? positionsAfter(state.startFen, ucis) : []), [state?.startFen, ucis]);
  const sans = useMemo(() => {
    const list = state?.moves.map((m) => m.san) ?? [];
    return pending ? [...list, pending.san] : list;
  }, [state?.moves, pending]);

  const live = viewPly === null || (state !== null && viewPly >= ucis.length);
  const active = state?.status === "active";
  const myColor = state?.humanColor ?? "white";
  const liveFen = pending?.fen ?? state?.fen ?? "";
  const shownFen = live ? liveFen : positions[viewPly ?? 0] ?? liveFen;
  const shownTurn: Color = shownFen.split(" ")[1] === "b" ? "black" : "white";
  const lastUci = live ? pending?.uci ?? ucis[ucis.length - 1] : viewPly ? ucis[viewPly - 1] : undefined;
  const myTurn = Boolean(state && active && state.turn === myColor && !pending);
  const dests = useMemo(() => (state && myTurn && live ? legalDests(state.fen) : undefined), [state, myTurn, live]);

  // The grade of the player's latest move sits on its square; a revealed hint marks the squares it names and a
  // revealed solution shows its first move.
  const training = Boolean(state && active && state.mode === "training" && !pending);
  const graded = training && state ? badgeTarget(state.moves, coach.comments) : null;
  const prompt = graded && coach.enabled && gradeLook(graded.comment) !== "pending" ? graded.comment.prompt : undefined;
  const solution = prompt && coach.revealed.solution ? prompt.solution : undefined;
  const hinted = prompt && coach.revealed.hint && !coach.revealed.solution ? prompt : undefined;
  const shapes = useMemo(() => {
    const list: DrawShape[] = [...hintShapes(hinted, shownFen)];
    const first = solution?.moves[0];
    if (solution && first && samePosition(solution.fen, shownFen)) {
      list.push({ orig: first.slice(0, 2) as Key, dest: first.slice(2, 4) as Key, brush: "best" });
    }
    if (graded?.comment.cls && (live || (viewPly !== null && viewPly === graded.ply + 1))) {
      list.push(gradeBadge(graded.uci.slice(2, 4) as Key, graded.comment.cls, gradeLook(graded.comment)));
    }
    return list;
  }, [graded, solution, hinted, shownFen, live, viewPly]);

  const now = useNow(Boolean(state?.clock?.running) && active && !pending);
  const clock = state ? clockAt(state.clock, game.receivedAt, pending ? pending.at : now) : null;
  const running = pending ? null : clock?.running ?? null;

  useEffect(() => {
    setViewPly(null);
  }, [ucis.length]);

  // Imported chess.com games were played elsewhere: their page is the review.
  useEffect(() => {
    if (state?.mode === "imported") navigate(paths.review(state.id), { replace: true });
  }, [state?.mode, state?.id]);

  const go = useCallback(
    (ply: number) => {
      const max = ucis.length;
      const next = Math.max(0, Math.min(max, ply));
      setViewPly(next >= max ? null : next);
    },
    [ucis.length],
  );

  // A prompt is about the position right before or right after the player's move, and the bot may have
  // replied since: the card can show that position (with the solution's arrow) and come back to the game.
  const promptAt = useMemo(
    () => (graded && coach.enabled ? promptPosition(graded.comment.prompt?.solution?.fen, graded.ply, positions) : null),
    [graded, coach.enabled, positions],
  );
  const shownPly = live ? ucis.length : viewPly ?? 0;
  const promptView: PromptView | null = promptAt && {
    after: promptAt.after,
    shown: shownPly === promptAt.ply,
    live,
    show: () => go(promptAt.ply),
    back: () => go(ucis.length),
  };

  // While a hint or solution is open or the prompt's earlier position is shown, a phone keeps the board in view as the
  // card scrolls, and a wide screen gives the card the score sheet's room (screens.css, profile.css). When that ends,
  // the phone puts the board back in view from wherever the card had scrolled the page.
  const promptOpen = Boolean(prompt && (coach.revealed.hint || coach.revealed.solution || (promptView?.shown && !live)));
  const mainRef = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(promptOpen);
  useLayoutEffect(() => {
    if (wasOpen.current && !promptOpen) restoreBoardView(mainRef.current);
    wasOpen.current = promptOpen;
  }, [promptOpen]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || promotion) return;
      const current = viewPly ?? ucis.length;
      if (event.key === "ArrowLeft") go(current - 1);
      else if (event.key === "ArrowRight") go(current + 1);
      else if (event.key === "Home") go(0);
      else if (event.key === "End") go(ucis.length);
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, viewPly, ucis.length, promotion]);

  if (game.loadError) {
    return (
      <div className="page">
        <div className="notice notice--error" role="alert">
          {game.loadError === "not_found" ? t("error.not_found") : t("error.generic")}
        </div>
        <a className="btn btn--quiet" {...linkProps(paths.home())}>
          {t("game.home")}
        </a>
      </div>
    );
  }

  if (!state) {
    return (
      <div className="game game--loading" aria-busy="true">
        <div className="game__main">
          <div className="board board--placeholder" />
        </div>
      </div>
    );
  }

  const orientation: Color = flipped ? other(myColor) : myColor;
  const topColor = other(orientation);
  const bottomColor = orientation;
  const botColor = other(myColor);
  const tc = state.timeControl;
  const msFor = (color: Color) => (clock ? (color === "white" ? clock.white : clock.black) : null);
  const nameFor = (color: Color) => (color === botColor ? opponentName(state.opponent) : app.me.user.name || t("game.you"));
  const lowFor = (color: Color) => {
    const ms = msFor(color);
    return ms !== null && tc !== null && isLowTime(ms, tc.initialMs) && active;
  };

  const strip = (color: Color) => {
    const isBot = color === botColor;
    const ms = msFor(color);
    return (
      <PlayerStrip
        color={color}
        isYou={!isBot}
        name={nameFor(color)}
        detail={isBot ? opponentHint(state.opponent) : t(color === "white" ? "game.playsWhite" : "game.playsBlack")}
        ms={ms}
        running={running === color}
        low={lowFor(color)}
        thinking={isBot && active && state.turn === botColor && state.bot.status === "thinking"}
      />
    );
  };

  const sideClock = (color: Color, where: "top" | "bottom") => {
    const ms = msFor(color);
    if (ms === null) return null;
    return (
      <ClockCard
        className={`game__clock game__clock--${where}`}
        name={nameFor(color)}
        ms={ms}
        running={running === color}
        low={lowFor(color)}
      />
    );
  };

  const onBoardMove = (orig: Key, dest: Key) => {
    if (!state || !myTurn) return;
    if (needsPromotion(state.fen, orig, dest)) {
      setPromotion({ orig, dest });
      return;
    }
    game.move(toUci(state.fen, orig, dest));
  };

  const onPromote = (piece: Promotion) => {
    if (promotion && state) game.move(toUci(state.fen, promotion.orig, promotion.dest, piece));
    setPromotion(null);
  };

  const cancelPromotion = () => {
    setPromotion(null);
    setSyncKey((key) => key + 1);
  };

  const status = (() => {
    if (game.reconnecting) return t("game.reconnecting");
    if (pending) return t("game.sending");
    if (!active) return "";
    // Another position on the board (a hint, a solution, the score sheet): its own side to move and check.
    if (!live) return previewStatus(shownFen, previewOf(shownPly, state.moves));
    if (state.paused) return t("game.paused");
    if (state.turn === myColor) return state.check ? `${t("game.check")} · ${t("game.yourTurn")}` : t("game.yourTurn");
    return t("game.theirTurn");
  })();

  const downloadPgn = async () => {
    try {
      const text = await api.pgn(state.id);
      const url = URL.createObjectURL(new Blob([text], { type: "application/x-chess-pgn" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `tomchess-${new Date(state.createdAt).toISOString().slice(0, 10)}.pgn`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      app.toast(t("error.generic"));
    }
  };

  const startAgain = async (choice: SetupChoice) => {
    if (!(await app.ensureReady())) return;
    try {
      const created = await api.newGame(choice);
      navigate(paths.game(created.id));
    } catch (error) {
      // Another game is still running: say so and offer the way back into it, nothing is ended for the player.
      if (error instanceof ApiError && error.code === "active_game_exists" && typeof error.body.gameId === "string") {
        setActiveElsewhere(error.body.gameId);
        return;
      }
      navigate(paths.setup());
    }
  };

  const modeLabel = t(`game.mode.${state.mode}`);

  return (
    <div className={`game${active ? " game--active" : " game--over"}${promptOpen ? " game--prompt" : ""}`}>
      <header className="game__bar">
        <a className="btn btn--quiet btn--icon" aria-label={t("game.home")} {...linkProps(paths.home())}>
          <IconBack />
        </a>
        <div className="game__title">
          <span className={`game__mode game__mode--${state.mode}`}>{modeLabel}</span>
          <span className="game__tc">{tc ? <Tempo label={tc.label} /> : t("game.untimed")}</span>
        </div>
        <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.flip")} onClick={() => setFlipped((f) => !f)}>
          <IconFlip />
        </button>
      </header>

      <div className="game__main" ref={mainRef}>
        {strip(topColor)}
        <div className="game__board">
          <Board
            fen={shownFen}
            orientation={orientation}
            turnColor={shownTurn}
            movableColor={active && live && !pending ? myColor : undefined}
            dests={dests}
            lastMove={lastMoveKeys(lastUci)}
            check={live ? state.check && !pending : shownCheck(shownFen)}
            premove={active && live}
            onMove={onBoardMove}
            syncKey={syncKey}
            label={t("game.moves")}
            shapes={shapes}
          />
          {promotion && <PromotionPicker color={myColor} onPick={onPromote} onCancel={cancelPromotion} />}
        </div>
        {strip(bottomColor)}
      </div>

      <aside className="game__side">
        {sideClock(topColor, "top")}

        {!active && (
          <GameOverCard
            state={state}
            activeGameId={activeElsewhere}
            onRematch={() =>
              startAgain({
                mode: state.mode === "training" ? "training" : "rated",
                color: state.humanColor,
                levelId: state.opponent.id,
                timeControl: tc ? tc.label : "untimed",
              })
            }
          />
        )}

        <p className="game__status" role="status" aria-live="polite">
          {game.reconnecting && <span className="spinner" aria-hidden="true" />}
          {status}
        </p>

        {active && state.bot.status === "error" && (
          <div className="notice notice--error" role="alert">
            <span>{t("game.botError")}</span>
            <button type="button" className="btn btn--quiet" onClick={game.retryBot}>
              {t("game.botRetry")}
            </button>
          </div>
        )}

        {active && state.mode === "training" && <CoachCard state={state} coach={coach} view={promptView} />}

        {active && state.drawClaim && state.turn === myColor && (
          <div className="notice">
            <span>{t(`game.drawClaim.${state.drawClaim}`)}</span>
            <button type="button" className="btn btn--quiet" onClick={game.claimDraw} disabled={game.busy}>
              <IconHalf />
              {t("game.drawClaim")}
            </button>
          </div>
        )}

        <section className="card score" aria-label={t("game.moves")}>
          <div className="card__head">
            <h2 className="card__title">{t("game.moves")}</h2>
            <div className="score__nav">
              <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.first")} onClick={() => go(0)}>
                <IconFirst />
              </button>
              <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.prev")} onClick={() => go((viewPly ?? ucis.length) - 1)}>
                <IconPrev />
              </button>
              <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.next")} onClick={() => go((viewPly ?? ucis.length) + 1)}>
                <IconNext />
              </button>
              <button type="button" className="btn btn--quiet btn--icon" aria-label={t("game.last")} onClick={() => go(ucis.length)}>
                <IconLast />
              </button>
            </div>
          </div>
          <MoveList
            sans={sans}
            startPly={state.startFen.split(" ")[1] === "b" ? 1 : 0}
            firstMoveNumber={Number(state.startFen.split(" ")[5] ?? 1) || 1}
            current={viewPly ?? sans.length}
            pendingIndex={pending ? sans.length - 1 : undefined}
            onSelect={go}
          />
        </section>

        {active && (
          <div className="game__actions" role="group" aria-label={t("game.actions")}>
            {confirmResign ? (
              <div className="confirm">
                <span className="confirm__q">{t("game.resignConfirm")}</span>
                <button
                  type="button"
                  className="btn btn--danger"
                  disabled={game.busy}
                  onClick={async () => {
                    await game.resign();
                    setConfirmResign(false);
                  }}
                >
                  {t("game.resignYes")}
                </button>
                <button type="button" className="btn btn--quiet" onClick={() => setConfirmResign(false)}>
                  {t("game.cancel")}
                </button>
              </div>
            ) : (
              <>
                {state.canAbort ? (
                  <button type="button" className="btn btn--quiet" onClick={game.abort} disabled={game.busy}>
                    <IconX />
                    {t("game.abort")}
                  </button>
                ) : (
                  <button type="button" className="btn btn--quiet" onClick={() => setConfirmResign(true)}>
                    <IconFlag />
                    {t("game.resign")}
                  </button>
                )}
                {state.canTakeback && (
                  <button type="button" className="btn btn--quiet" onClick={game.takeback} disabled={game.busy || Boolean(pending)}>
                    <IconUndo />
                    {t("game.takeback")}
                  </button>
                )}
                {!tc && !state.paused && (
                  <button type="button" className="btn btn--quiet" onClick={game.pause} disabled={game.busy}>
                    <IconPause />
                    {t("game.pause")}
                  </button>
                )}
              </>
            )}
          </div>
        )}

        {!active && (
          <button type="button" className="btn btn--quiet game__pgn" onClick={downloadPgn}>
            <IconDownload />
            {t("game.pgnLong")}
          </button>
        )}

        {sideClock(bottomColor, "bottom")}
      </aside>

      {game.notice && (
        <div className="toast notice" role="alert" onClick={game.dismissNotice}>
          {game.notice}
        </div>
      )}
    </div>
  );
}
