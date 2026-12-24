import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, NetworkError, api, isTransient } from "../api/client";
import type { GameState } from "../api/types";
import { startHeartbeat } from "../lib/activity";
import { play, sanOf } from "../lib/chess";
import { t, tCode } from "../i18n";

export interface PendingMove {
  uci: string;
  san: string;
  requestId: string;
  fen: string;
  /** performance.now() when the move was made; the player's clock is shown frozen there. */
  at: number;
}

export interface GameController {
  state: GameState | null;
  receivedAt: number;
  pending: PendingMove | null;
  reconnecting: boolean;
  loadError: "not_found" | "generic" | null;
  notice: string | null;
  busy: boolean;
  move: (uci: string) => void;
  resign: () => Promise<void>;
  claimDraw: () => Promise<void>;
  abort: () => Promise<void>;
  takeback: () => Promise<void>;
  pause: () => Promise<void>;
  retryBot: () => void;
  dismissNotice: () => void;
  /** Adopt a newer state returned by a side request (e.g. the coach switch). */
  applyState: (next: GameState) => void;
}

const BOT_POLL_SECONDS = 3;

/** Time the whole live-game request, including the response body, not PWA startup or review. */
async function withDeadline(lifetime: AbortSignal, ms: number, send: (signal: AbortSignal) => Promise<GameState>) {
  const deadline = new AbortController();
  const timer = window.setTimeout(() => deadline.abort(), ms);
  try {
    return await send(AbortSignal.any([lifetime, deadline.signal]));
  } catch (error) {
    if (lifetime.aborted) throw lifetime.reason;
    if (deadline.signal.aborted || (error instanceof ApiError && error.status === 408)) {
      throw new NetworkError("Request timed out");
    }
    // A dropped connection while reading the body rejects after fetch has resolved.
    if (error instanceof TypeError) throw new NetworkError(String(error));
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

function liveState(id: string, lifetime: AbortSignal, after?: number) {
  const wait = after === undefined ? 0 : BOT_POLL_SECONDS;
  return withDeadline(lifetime, wait * 1000 + 3000, (signal) => api.game(id, after, wait, signal));
}

function retryDelay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      window.clearTimeout(timer);
      window.removeEventListener("online", done);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = window.setTimeout(done, ms);
    window.addEventListener("online", done);
    signal.addEventListener("abort", done);
  });
}

function newRequestId(): string {
  return crypto.randomUUID().replace(/-/g, "");
}

/** Tabs of the same browser tell each other about a newer revision instead of polling. */
export const GAME_CHANNEL = "tomchess.game";

export interface RevisionNotice {
  id: string;
  revision: number;
}

/** Another tab saw a newer revision of this game: read the authoritative state (unless a move is on its way). */
export function staleAfter(notice: unknown, gameId: string, current: GameState | null, pending: boolean): boolean {
  const data = notice as Partial<RevisionNotice> | null;
  if (!data || data.id !== gameId || typeof data.revision !== "number" || pending) return false;
  return !current || data.revision > current.revision;
}

function waitingForBot(state: GameState | null, pending: PendingMove | null): boolean {
  return Boolean(state && state.status === "active" && state.turn !== state.humanColor && state.bot.status !== "error" && !pending);
}

/**
 * Client side of a server-authoritative game. The server owns moves, clocks and results;
 * the client shows an optimistic move while it is sent, retries the same requestId after a
 * network failure (moves are idempotent) and long-polls only while the bot is thinking so
 * an idle player lets the API scale to zero.
 */
export function useGame(gameId: string, initial?: GameState | null): GameController {
  const [state, setState] = useState<GameState | null>(initial ?? null);
  const [receivedAt, setReceivedAt] = useState(() => performance.now());
  const [pending, setPending] = useState<PendingMove | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [loadError, setLoadError] = useState<GameController["loadError"]>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const stateRef = useRef(state);
  const pendingRef = useRef(pending);
  const wakeRef = useRef<() => void>(() => undefined);
  const lifetime = useRef<AbortSignal | null>(null);
  const channel = useRef<BroadcastChannel | null>(null);

  const apply = useCallback((next: GameState) => {
    const current = stateRef.current;
    if (current && current.id === next.id && next.revision < current.revision) return;
    if (!current || current.id !== next.id || next.revision > current.revision) {
      channel.current?.postMessage({ id: next.id, revision: next.revision } satisfies RevisionNotice);
    }
    stateRef.current = next;
    setState(next);
    setReceivedAt(performance.now());
    wakeRef.current();
  }, []);

  const setPendingMove = (value: PendingMove | null) => {
    pendingRef.current = value;
    setPending(value);
    wakeRef.current();
  };

  const refresh = useCallback(async () => {
    const signal = lifetime.current;
    if (!signal || signal.aborted || pendingRef.current) return;
    try {
      const next = await liveState(gameId, signal);
      if (signal.aborted || pendingRef.current) return;
      apply(next);
      setReconnecting(false);
    } catch (error) {
      if (!signal.aborted && !pendingRef.current && isTransient(error)) setReconnecting(true);
    }
  }, [apply, gameId]);

  // Long-poll loop: runs only while the bot is to move; otherwise it sleeps until woken.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    lifetime.current = signal;
    const nap = () =>
      new Promise<void>((resolve) => {
        wakeRef.current = () => {
          wakeRef.current = () => undefined;
          resolve();
        };
      });

    const loop = async () => {
      let backoff = 1000;
      let first = !stateRef.current || stateRef.current.id !== gameId;
      while (!signal.aborted) {
        const current = stateRef.current;
        if (!first && !waitingForBot(current, pendingRef.current)) {
          await nap();
          continue;
        }
        try {
          const next = await liveState(gameId, signal, first ? undefined : current?.revision);
          if (signal.aborted || pendingRef.current) continue;
          first = false;
          backoff = 1000;
          setReconnecting(false);
          apply(next);
        } catch (error) {
          if (signal.aborted) return;
          if (pendingRef.current) continue;
          if (error instanceof ApiError && error.status === 404) {
            setLoadError("not_found");
            return;
          }
          if (error instanceof ApiError && error.status === 401) return;
          if (!isTransient(error) && first) {
            setLoadError("generic");
            return;
          }
          setReconnecting(true);
          await retryDelay(backoff, signal);
          backoff = Math.min(backoff * 2, 15_000);
        }
      }
    };
    void loop();
    return () => {
      controller.abort();
      wakeRef.current();
    };
  }, [apply, gameId]);

  // Coming back to the tab or window (or from another device) re-reads the authoritative state.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible" && !pendingRef.current) void refresh();
    };
    const onOnline = () => void refresh();
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    window.addEventListener("pageshow", onVisible);
    window.addEventListener("online", onOnline);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
      window.removeEventListener("pageshow", onVisible);
      window.removeEventListener("online", onOnline);
    };
  }, [refresh]);

  // Two windows side by side are both visible: a move in one is announced to the other.
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const ch = new BroadcastChannel(GAME_CHANNEL);
    channel.current = ch;
    ch.onmessage = (event: MessageEvent) => {
      if (staleAfter(event.data, gameId, stateRef.current, Boolean(pendingRef.current))) void refresh();
    };
    return () => {
      ch.close();
      channel.current = null;
    };
  }, [gameId, refresh]);

  // The server settles a flag fall lazily, so ask for the state when the player's time is up.
  useEffect(() => {
    if (!state || state.status !== "active" || !state.clock || !state.clock.running || pending) return;
    if (state.clock.running !== state.humanColor || state.paused) return;
    const remaining = state.clock.running === "white" ? state.clock.whiteMs : state.clock.blackMs;
    const timer = window.setTimeout(() => void refresh(), Math.max(0, remaining) + 400);
    return () => window.clearTimeout(timer);
  }, [state, pending, refresh]);

  const active = state?.status === "active";
  const paused = Boolean(state?.paused);
  useEffect(() => {
    if (!active || paused) return;
    return startHeartbeat("game", gameId, () => stateRef.current?.status === "active" && !stateRef.current.paused);
  }, [active, paused, gameId]);

  const rejected = (error: unknown) => {
    if (error instanceof ApiError) {
      if (error.state) apply(error.state);
      setNotice(tCode("error", error.code, "error.generic"));
    } else {
      setNotice(t("error.generic"));
    }
  };

  const move = useCallback(
    (uci: string) => {
      const current = stateRef.current;
      const signal = lifetime.current;
      if (!current || current.status !== "active" || pendingRef.current || !signal || signal.aborted) return;
      const at = performance.now();
      let fen: string;
      let san: string;
      try {
        san = sanOf(current.fen, uci);
        fen = play(current.fen, [uci]);
      } catch {
        setNotice(t("error.illegal_move"));
        return;
      }
      const request = { requestId: newRequestId(), expectedRevision: current.revision, uci };
      setNotice(null);
      setPendingMove({ uci, san, requestId: request.requestId, fen, at });
      void (async () => {
        let backoff = 250;
        let timeout = 2000;
        while (!signal.aborted) {
          try {
            const next = await withDeadline(signal, timeout, (attempt) => api.move(gameId, request, attempt));
            if (signal.aborted) return;
            setReconnecting(false);
            setPendingMove(null);
            apply(next);
            return;
          } catch (error) {
            if (signal.aborted) return;
            if (isTransient(error)) {
              setReconnecting(true);
              // Don't keep aborting a slow but working connection at the same deadline.
              timeout = Math.min(timeout * 2, 15_000);
              await retryDelay(backoff, signal);
              backoff = Math.min(backoff * 2, 10_000);
              continue;
            }
            setReconnecting(false);
            setPendingMove(null);
            rejected(error);
            return;
          }
        }
      })();
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [apply, gameId],
  );

  const action = (run: () => Promise<GameState>) => async () => {
    setBusy(true);
    try {
      apply(await run());
      setNotice(null);
    } catch (error) {
      rejected(error);
    } finally {
      setBusy(false);
    }
  };

  const resignRequest = useRef<string | null>(null);
  const resign = action(() => {
    resignRequest.current ??= newRequestId();
    return api.resign(gameId, resignRequest.current);
  });
  const claimDraw = action(() => api.claimDraw(gameId));
  const abort = action(() => api.abort(gameId));
  const takeback = action(() => api.takeback(gameId, stateRef.current?.revision ?? 0));
  const pause = action(() => api.pause(gameId));

  const retryBot = useCallback(() => {
    const current = stateRef.current;
    const signal = lifetime.current;
    if (!current || !signal || signal.aborted) return;
    void (async () => {
      try {
        apply(await liveState(gameId, signal, current.revision));
        setReconnecting(false);
      } catch (error) {
        if (isTransient(error)) setReconnecting(true);
      }
    })();
  }, [apply, gameId]);

  return useMemo(
    () => ({
      state,
      receivedAt,
      pending,
      reconnecting,
      loadError,
      notice,
      busy,
      move,
      resign,
      claimDraw,
      abort,
      takeback,
      pause,
      retryBot,
      dismissNotice: () => setNotice(null),
      applyState: apply,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [state, receivedAt, pending, reconnecting, loadError, notice, busy, move, retryBot],
  );
}
