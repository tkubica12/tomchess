import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { PuzzleMoveResult, PuzzleView } from "../api/types";
import { errorText } from "./common";
import { isRevealing, puzzleReducer, startRun, type PuzzleAction, type PuzzleRun } from "./model";

type Action = PuzzleAction | { type: "load"; puzzle: PuzzleView | null };

function reducer(run: PuzzleRun | null, action: Action): PuzzleRun | null {
  if (action.type === "load") return action.puzzle ? startRun(action.puzzle) : null;
  return run ? puzzleReducer(run, action) : run;
}

interface Options {
  /** Pause before the opponent's setup move, so the player sees where it came from. */
  setupMs: number;
  replyMs: number;
  send: (run: PuzzleRun, uci: string) => Promise<PuzzleMoveResult>;
  onResult?: (result: PuzzleMoveResult, run: PuzzleRun) => void;
  /** A refused request; returns true when the caller handled it (the move is just taken back otherwise). */
  onError?: (error: unknown) => boolean;
}

/** Plays one puzzle: setup animation, every move checked by the server, replies animated. */
export function usePuzzleRun(puzzle: PuzzleView | null, options: Options) {
  const [run, dispatch] = useReducer(reducer, null);
  const [resetKey, setResetKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const opts = useRef(options);
  opts.current = options;
  const current = useRef(run);
  current.current = run;

  useEffect(() => {
    dispatch({ type: "load", puzzle });
    setError(null);
  }, [puzzle]);

  const phase = run?.phase;
  const runId = run?.puzzle.id;

  useEffect(() => {
    if (phase !== "setup") return;
    const timer = window.setTimeout(() => dispatch({ type: "setupDone" }), opts.current.setupMs);
    return () => window.clearTimeout(timer);
  }, [phase, runId]);

  useEffect(() => {
    if (phase !== "reply") return;
    const timer = window.setTimeout(() => dispatch({ type: "replyDone" }), opts.current.replyMs);
    return () => window.clearTimeout(timer);
  }, [phase, runId]);

  const move = useCallback(async (uci: string) => {
    const before = current.current;
    if (!before || before.phase !== "await") return;
    current.current = { ...before, phase: "checking", pending: uci };
    dispatch({ type: "send", uci });
    setError(null);
    try {
      const result = await opts.current.send(before, uci);
      if (current.current?.puzzle.id !== before.puzzle.id) return;
      dispatch({ type: "result", result });
      opts.current.onResult?.(result, before);
    } catch (err) {
      if (current.current?.puzzle.id !== before.puzzle.id) return;
      dispatch({ type: "rejected" });
      setResetKey((k) => k + 1);
      if (!opts.current.onError?.(err)) setError(errorText(err));
    }
  }, []);

  /** Give up on the current move: ``ask`` fetches the solution from the server. One request at a time per position. */
  const reveal = useCallback(async (ask: (run: PuzzleRun) => Promise<PuzzleMoveResult>) => {
    const before = current.current;
    if (!before || before.phase !== "await") return;
    const asked = { ...before, phase: "checking" as const, pending: null };
    current.current = asked;
    dispatch({ type: "revealing" });
    setError(null);
    const same = () => current.current?.puzzle.id === before.puzzle.id && current.current !== null && isRevealing(current.current);
    try {
      const result = await ask(before);
      if (!same()) return;
      dispatch({ type: "revealed", result });
      opts.current.onResult?.(result, before);
    } catch (err) {
      if (!same()) return;
      dispatch({ type: "revealFailed" });
      setError(errorText(err));
    }
  }, []);

  return { run, move, reveal, resetKey, error };
}
