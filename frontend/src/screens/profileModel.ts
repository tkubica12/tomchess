import type { MotifStat, ProfileResponse, RatingState, Rate, TimeClass } from "../api/types";

/** The rating to lead with: the tempo with the most rated games (ties: the more certain one). */
export function primaryRating(ratings: RatingState[]): RatingState | null {
  if (ratings.length === 0) return null;
  return [...ratings].sort((a, b) => b.games - a.games || a.rd - b.rd)[0];
}

/** Weaknesses worth showing: reliable ones first by how often they happen, then the thin ones by count. */
export function rankMotifs(motifs: MotifStat[]): MotifStat[] {
  return motifs
    .filter((m) => m.rate.count > 0)
    .sort((a, b) => {
      if (a.rate.enough !== b.rate.enough) return a.rate.enough ? -1 : 1;
      if (a.rate.enough) return (b.rate.rate ?? 0) - (a.rate.rate ?? 0) || b.rate.count - a.rate.count;
      return b.rate.count - a.rate.count;
    });
}

/** True when there is nothing yet to build a profile from. */
export function isEmptyProfile(profile: ProfileResponse): boolean {
  return profile.ratings.length === 0 && profile.sample.games === 0;
}

/** Share as a whole percentage, or null when the sample is too small to say. */
export function ratePercent(rate: Rate): number | null {
  return rate.enough && rate.rate !== null ? Math.round(rate.rate * 100) : null;
}

/** Polyline points for a small chart, y grows downwards; a single value draws a flat line. */
export function sparkPoints(values: number[], width: number, height: number, pad = 2, range?: [number, number]): [number, number][] {
  if (values.length === 0) return [];
  const lo = range ? range[0] : Math.min(...values);
  const hi = range ? range[1] : Math.max(...values);
  const span = hi - lo || 1;
  const step = values.length > 1 ? (width - pad * 2) / (values.length - 1) : 0;
  return values.map((v, i) => {
    const x = values.length > 1 ? pad + i * step : width / 2;
    const y = hi === lo ? height / 2 : pad + (1 - (v - lo) / span) * (height - pad * 2);
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
  });
}

export const TIME_CLASS_ORDER: TimeClass[] = ["rapid", "blitz", "bullet", "classical", "daily", "untimed"];

/** Default import selection: rapid and blitz when present, otherwise everything found. */
export function defaultTimeClasses(found: Partial<Record<TimeClass, number>>): TimeClass[] {
  const present = TIME_CLASS_ORDER.filter((tc) => (found[tc] ?? 0) > 0);
  const preferred = present.filter((tc) => tc === "rapid" || tc === "blitz");
  return preferred.length > 0 ? preferred : present;
}
