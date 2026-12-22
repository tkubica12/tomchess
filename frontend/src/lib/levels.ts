import type { AppConfig } from "../api/types";

/** The enabled level for a saved id; a retired id follows the server's replacement map. */
export function availableLevelId(config: AppConfig | null | undefined, id: string | undefined): string | undefined {
  const levels = config?.levels ?? [];
  const known = (value: string | undefined) => value !== undefined && levels.some((l) => l.id === value);
  if (known(id)) return id;
  const replacement = id ? config?.replacedLevels?.[id] : undefined;
  return known(replacement) ? replacement : undefined;
}
