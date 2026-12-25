import type { MotifCode, PositionCategory, PositionResult } from "../api/types";
import { t } from "../i18n";
import { motifName } from "./common";

/** The theme of the position of the day, said only after the attempt ("oběť", "tvoje slabina: vidlička"). */
export function positionCategoryName(category: PositionCategory, weakness?: MotifCode | null): string {
  if (category === "weakness" && weakness) return t("position.cat.weaknessOf", { motif: motifName(weakness) });
  return t(`position.cat.${category}`);
}

export function positionResultText(result: PositionResult): string {
  return t(`position.result.${result}`);
}

/** Maia's probability as a whole percentage for "about 48 % of players your strength". */
export function temptingShare(prob: number): number {
  return Math.max(1, Math.min(99, Math.round(prob * 100)));
}
