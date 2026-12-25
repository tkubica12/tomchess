import { useEffect, useState, type CSSProperties } from "react";
import type { DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import { ApiError, NetworkError, api } from "../api/client";
import type { DrillCard, MotifCode, TrainingState } from "../api/types";
import { startHeartbeat } from "../lib/activity";
import { play, sanOf } from "../lib/chess";
import { navigate, paths } from "../lib/router";
import { t, tCode, tMaybe, tPlural } from "../i18n";
import { daysUntil, inPlan, nextDailyItem, type PlanItem } from "./model";

export const tabStyle = (color: string) =>
  ({ "--tab-color": `var(--tab-${color})`, "--tab-color-ink": `var(--tab-${color}-ink)` }) as CSSProperties;

/** A short Czech sentence for a failed request. */
export function errorText(error: unknown): string {
  if (error instanceof NetworkError) return t("error.network");
  if (error instanceof ApiError) return tCode("error", error.code, "error.generic");
  return t("error.generic");
}

export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null;
}

/** Keep the API awake while the player solves (one beat a minute, only when visible and active). */
export function useTrainingHeartbeat(): void {
  useEffect(() => startHeartbeat("training", "training", () => true), []);
}

export function arrow(uci: string | null | undefined, brush: string): DrawShape[] {
  if (!uci || uci.length < 4) return [];
  return [{ orig: uci.slice(0, 2) as Key, dest: uci.slice(2, 4) as Key, brush }];
}

export function safePlay(fen: string, ucis: string[]): string | null {
  try {
    return play(fen, ucis);
  } catch {
    return null;
  }
}

export function sansFor(fen: string, ucis: string[]): string[] {
  const sans: string[] = [];
  let current = fen;
  try {
    for (const uci of ucis) {
      sans.push(sanOf(current, uci));
      current = play(current, [uci]);
    }
  } catch {
    // An illegal tail is simply not named.
  }
  return sans;
}

export const themeName = (theme: string) => tMaybe(`theme.${theme}`, theme);

/** Puzzle themes worth showing a player: database tags without a name (e.g. "master") are left out. */
export const namedThemes = (themes: string[]) => themes.filter((theme) => tMaybe(`theme.${theme}`, "") !== "");

export const motifName = (code: MotifCode) => tMaybe(`motif.${code}`, code);

export const badgeName = (code: string) => tMaybe(`badge.${code}.name`, code);

/** "Vrátí se za 3 dny" for a card still being learnt. */
export function againText(card: DrillCard, now = Date.now()): string {
  const days = daysUntil(card.due, now);
  return days === 0 ? t("training.again.today") : tPlural("training.again", days);
}

export function planPath(item: PlanItem): string {
  return item.kind === "drill" ? paths.drill(item.id) : paths.puzzle(item.id);
}

/**
 * After an exercise: the next unfinished item of today's plan when this one belonged to it,
 * otherwise back to the training page.
 */
export async function goNext(finishedId: string): Promise<void> {
  let state: TrainingState;
  try {
    state = await api.training();
  } catch {
    navigate(paths.training());
    return;
  }
  const next = inPlan(state.daily, finishedId) ? nextDailyItem(state.daily, finishedId) : null;
  navigate(next ? planPath(next) : paths.training());
}

/** `Date.now()` refreshed on an interval while `enabled`. */
export function useWallClock(enabled: boolean, interval = 100): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(timer);
  }, [enabled, interval]);
  return now;
}
