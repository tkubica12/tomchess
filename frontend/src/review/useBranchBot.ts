import { useEffect, useRef, useState } from "react";
import { ApiError, api, isTransient } from "../api/client";
import type { BranchReply } from "../api/types";
import { useApp } from "../app/context";

/** What the opponent of an alternative game is doing. */
export type BotPhase = "idle" | "thinking" | "waking" | "error";

/** Waits before asking again while the server wakes up or a replica restarts. */
const RETRY_MS = [1500, 4000];
/** An answer never lands faster than a person could see the player's own move. */
const MIN_THINK_MS = 450;

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      window.clearTimeout(timer);
      resolve();
    });
  });

interface Options {
  gameId: string;
  /** Game position the line starts from (moves of the game played before it). */
  anchorPly: number;
  moves: string[];
  /** The opponent is to move at the end of the line and should answer. */
  want: boolean;
  /** The answer to ``moves``; the caller keeps it only when the line is still the same. */
  onReply: (moves: string[], reply: BranchReply) => void;
}

/**
 * The opponent of an alternative game: the game's own bot answers the end of the line through the API (nothing is
 * stored). A sleeping server is woken first, a passing failure is asked again, and a lasting one waits for a retry.
 */
export function useBranchBot({ gameId, anchorPly, moves, want, onReply }: Options): { phase: BotPhase; retry: () => void } {
  const app = useApp();
  const [phase, setPhase] = useState<BotPhase>("idle");
  const [attempt, setAttempt] = useState(0);
  const reply = useRef(onReply);
  const ready = useRef(app.ensureReady);
  reply.current = onReply;
  ready.current = app.ensureReady;
  const line = moves.join(" ");

  useEffect(() => {
    if (!want) {
      setPhase("idle");
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    const asked = line ? line.split(" ") : [];
    const started = Date.now();
    setPhase("thinking");
    void (async () => {
      if (!(await ready.current())) {
        if (!signal.aborted) setPhase("error");
        return;
      }
      for (let tries = 0; ; tries++) {
        try {
          const answer = await api.branchReply(gameId, { ply: anchorPly, moves: asked }, signal);
          await sleep(Math.max(0, MIN_THINK_MS - (Date.now() - started)), signal);
          if (signal.aborted) return;
          setPhase("idle");
          reply.current(asked, answer);
          return;
        } catch (error) {
          if (signal.aborted) return;
          // The position ended or it is the player's move after all: nothing to answer.
          if (error instanceof ApiError && (error.code === "game_over_position" || error.code === "not_bot_turn")) {
            setPhase("idle");
            return;
          }
          if (!isTransient(error) || tries >= RETRY_MS.length) {
            setPhase("error");
            return;
          }
          setPhase("waking");
          await sleep(RETRY_MS[tries], signal);
          if (signal.aborted) return;
        }
      }
    })();
    return () => controller.abort();
  }, [gameId, anchorPly, line, want, attempt]);

  return { phase: want ? phase : "idle", retry: () => setAttempt((n) => n + 1) };
}
