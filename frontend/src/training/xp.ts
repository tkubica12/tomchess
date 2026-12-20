import type { XpGain } from "../api/types";

type Listener = (gain: XpGain) => void;

const listeners = new Set<Listener>();

/** Tell the XP toast about an award; empty awards (repeated events) stay silent. */
export function announceXp(gain: XpGain | null | undefined): void {
  if (!gain || (gain.amount <= 0 && !gain.levelUp && gain.badges.length === 0)) return;
  listeners.forEach((listener) => listener(gain));
}

export function onXp(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
