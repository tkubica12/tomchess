import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { EngineLine, Eval } from "../api/types";

export interface LiveEval {
  eval: Eval;
  lines: EngineLine[];
  gameOver: string | null;
}

export interface LiveEvalState {
  /** Latest evaluation, keyed so a render before the effect cannot show it for another position. */
  result: LiveEval | null;
  /** Key of the position ``result`` belongs to. */
  forKey: string | null;
  loading: boolean;
  error: string | null;
}

export const EVAL_DEBOUNCE_MS = 200;

/** The evaluation of the position ``key``: never the previous position's score or lines while a new one is computed. */
export function evalFor(state: Pick<LiveEvalState, "result" | "forKey">, key: string | null, stored: LiveEval | null): LiveEval | null {
  if (stored) return stored;
  return key !== null && state.forKey === key ? state.result : null;
}

/**
 * Engine evaluation for a position off the game path (branch played on the analysis board).
 * ``request`` null means no live evaluation is needed; ``stored`` short-circuits the server.
 * Debounced, aborted and sequence-checked so a stale answer never replaces a newer one.
 */
export function useLiveEval(
  gameId: string,
  request: { ply: number; moves: string[] } | null,
  stored: LiveEval | null,
): LiveEvalState {
  const [state, setState] = useState<LiveEvalState>({ result: null, forKey: null, loading: false, error: null });
  const seq = useRef(0);
  const key = request ? `${request.ply}:${request.moves.join(" ")}` : null;

  useEffect(() => {
    const mine = ++seq.current;
    if (!request || !key) {
      setState({ result: null, forKey: null, loading: false, error: null });
      return;
    }
    if (stored) {
      setState({ result: stored, forKey: key, loading: false, error: null });
      return;
    }
    setState({ result: null, forKey: key, loading: true, error: null });
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.evaluate(gameId, { ply: request.ply, moves: request.moves }, controller.signal);
        if (mine !== seq.current) return;
        setState({ result: { eval: res.eval, lines: res.lines, gameOver: res.gameOver }, forKey: key, loading: false, error: null });
      } catch (err) {
        if (mine !== seq.current || (err instanceof DOMException && err.name === "AbortError")) return;
        setState((s) => ({ ...s, loading: false, error: err instanceof ApiError ? err.code : "network" }));
      }
    }, EVAL_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // ``stored`` follows ``key``; comparing it by identity would refetch on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId, key, Boolean(stored)]);

  return state;
}
