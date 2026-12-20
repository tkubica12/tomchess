import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, NetworkError, api, isTransient } from "../api/client";
import type { AnalysisResponse, CoachReview } from "../api/types";
import { startHeartbeat } from "../lib/activity";
import { announceXp } from "../training/xp";

export const POLL_MS = 3000;

/** Whether the server is still working on the review (engine pass or coach texts). */
export function stillWorking(data: AnalysisResponse | null): boolean {
  if (!data) return false;
  if (data.status === "queued" || data.status === "running") return true;
  return data.status === "done" && data.analysis?.coach.status === "pending";
}

/**
 * Load the review and keep it fresh: poll every few seconds while the engine or the coach is
 * still working (only while the page is visible) and keep the API awake with heartbeats.
 */
export function useReview(gameId: string) {
  const [data, setData] = useState<AnalysisResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);
  const dataRef = useRef<AnalysisResponse | null>(null);
  dataRef.current = data;

  useEffect(() => {
    let stopped = false;
    let timer = 0;
    let controller: AbortController | null = null;
    let failures = 0;

    const fetchOnce = async (): Promise<AnalysisResponse> => {
      controller = new AbortController();
      try {
        return await api.analysis(gameId, controller.signal);
      } catch (err) {
        // The analysis endpoint may refuse before the job exists; replay the game meanwhile.
        if (err instanceof ApiError && err.code === "analysis_not_ready") {
          const game = await api.game(gameId);
          return { status: "queued", game, analysis: null };
        }
        throw err;
      }
    };

    const schedule = (ms: number) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(tick, ms);
    };

    const tick = async () => {
      if (stopped) return;
      if (dataRef.current && document.visibilityState !== "visible") return; // resumed by visibilitychange
      try {
        const next = await fetchOnce();
        if (stopped) return;
        failures = 0;
        announceXp(next.xp);
        setData(next);
        setError(null);
        if (stillWorking(next)) schedule(POLL_MS);
      } catch (err) {
        if (stopped || (err instanceof DOMException && err.name === "AbortError")) return;
        failures += 1;
        if (!dataRef.current) setError(err);
        if (isTransient(err) && failures < 6) schedule(POLL_MS * failures);
        else if (dataRef.current && stillWorking(dataRef.current)) schedule(POLL_MS * 4);
      }
    };

    const onVisible = () => {
      if (document.visibilityState === "visible" && stillWorking(dataRef.current)) schedule(200);
    };

    void tick();
    document.addEventListener("visibilitychange", onVisible);
    const stopBeat = startHeartbeat("analysis", gameId, () => dataRef.current?.game.status !== "active");
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", onVisible);
      stopBeat();
    };
  }, [gameId, attempt]);

  const retry = useCallback(() => {
    setError(null);
    setAttempt((n) => n + 1);
  }, []);

  /** Apply a fresh coach state (after "try again") and resume polling while it is pending. */
  const setCoach = useCallback((coach: CoachReview) => {
    setData((current) => (current?.analysis ? { ...current, analysis: { ...current.analysis, coach } } : current));
    if (coach.status === "pending") setAttempt((n) => n + 1);
  }, []);

  return { data, error, retry, setCoach };
}

export function errorCode(error: unknown): string {
  if (error instanceof ApiError) return error.code;
  if (error instanceof NetworkError) return "network";
  return "generic";
}
