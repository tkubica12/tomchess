import type { ClockSnapshot, Color } from "../api/types";

export interface ClockView {
  white: number;
  black: number;
  running: Color | null;
}

/**
 * Remaining time derived from the latest server snapshot. The server never ticks; it
 * stores balances and the turn start, so the client only extrapolates the running side
 * from the moment the snapshot arrived. `frozen` pins both clocks while a move is sent.
 */
export function clockAt(snapshot: ClockSnapshot | null, receivedAt: number, now: number, frozen = false): ClockView | null {
  if (!snapshot) return null;
  const elapsed = frozen || !snapshot.running ? 0 : Math.max(0, now - receivedAt);
  return {
    white: Math.max(0, snapshot.whiteMs - (snapshot.running === "white" ? elapsed : 0)),
    black: Math.max(0, snapshot.blackMs - (snapshot.running === "black" ? elapsed : 0)),
    running: frozen ? null : snapshot.running,
  };
}

/** 10:00, 0:42, and tenths below ten seconds (0:07.3) like a tournament clock. */
export function formatClock(ms: number): string {
  const safe = Math.max(0, ms);
  if (safe < 10_000) {
    const tenths = Math.floor(safe / 100);
    return `0:0${Math.floor(tenths / 10)}.${tenths % 10}`;
  }
  const totalSeconds = Math.floor(safe / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const ss = String(seconds).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${ss}` : `${minutes}:${ss}`;
}

export function isLowTime(ms: number, initialMs: number): boolean {
  return ms <= Math.min(30_000, initialMs * 0.1);
}
