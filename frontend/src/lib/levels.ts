import type { AppConfig, SetupChoice } from "../api/types";

/** The enabled level for a saved id; a retired id follows the server's replacement map. */
export function availableLevelId(config: AppConfig | null | undefined, id: string | undefined): string | undefined {
  const levels = config?.levels ?? [];
  const known = (value: string | undefined) => value !== undefined && levels.some((l) => l.id === value);
  if (known(id)) return id;
  const replacement = id ? config?.replacedLevels?.[id] : undefined;
  return known(replacement) ? replacement : undefined;
}

/** A rated 10+5 game with a random colour; the first full setup and every quick start use it. */
export function defaultSetup(levelId: string | undefined): SetupChoice {
  return { mode: "rated", color: "random", levelId: levelId ?? "maia-800", timeControl: "10+5" };
}

/** The home quick start keeps only the level of the last rated setup, otherwise the default level. */
export function quickStart(config: AppConfig | null | undefined, last: SetupChoice | null | undefined): SetupChoice {
  const lastLevel = last?.mode === "rated" ? availableLevelId(config, last.levelId) : undefined;
  return defaultSetup(lastLevel ?? config?.defaultLevel);
}