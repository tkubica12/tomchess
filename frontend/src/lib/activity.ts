import { api } from "../api/client";

export const HEARTBEAT_INTERVAL_MS = 60_000;
export const ACTIVITY_WINDOW_MS = 5 * 60_000;

let lastInteraction = Date.now();
let installed = false;

/** Remember the last real interaction so heartbeats stop when the player walks away. */
export function installActivityTracking(): void {
  if (installed) return;
  installed = true;
  const mark = () => {
    lastInteraction = Date.now();
  };
  for (const type of ["pointerdown", "keydown", "touchstart", "wheel"] as const) {
    window.addEventListener(type, mark, { passive: true, capture: true });
  }
}

export function markActivity(): void {
  lastInteraction = Date.now();
}

export function shouldBeat(now: number, visible: boolean, last = lastInteraction): boolean {
  return visible && now - last < ACTIVITY_WINDOW_MS;
}

/**
 * Keep the scale-to-zero API awake while the player is really busy with a game, review or
 * lesson: one beat per minute, only while the page is visible and there was an interaction
 * in the last five minutes. Returns a stop function.
 */
export function startHeartbeat(kind: "game" | "analysis" | "lesson" | "training", id: string, isActive: () => boolean): () => void {
  let stopped = false;
  const beat = async () => {
    if (stopped || !isActive()) return;
    if (!shouldBeat(Date.now(), document.visibilityState === "visible")) return;
    try {
      const res = await api.heartbeat(kind, id);
      if (!res.continue) stop();
    } catch {
      // A missed beat only shortens the idle window; the next one retries.
    }
  };
  const timer = window.setInterval(beat, HEARTBEAT_INTERVAL_MS);
  const stop = () => {
    stopped = true;
    window.clearInterval(timer);
  };
  return stop;
}
