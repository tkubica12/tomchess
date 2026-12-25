import type { Level, Variant } from "../api/types";
import { t, tMaybe, type MessageKey } from ".";

const VARIANT_SUFFIX: [string, MessageKey][] = [
  ["-better", "variant.better"],
  ["-refutation", "variant.refutation"],
  ["-human", "variant.human"],
  ["-mine", "variant.mine"],
  ["-best", "variant.best"],
  ["-alternative", "variant.alternative"],
  ["-played", "variant.played"],
  ["-tempting", "variant.tempting"],
];

/** A variant's caption in the UI language; stored analyses carry Czech labels, the id says what the line is. */
export function variantLabel(variant: Pick<Variant, "id" | "label" | "san">): string {
  if (variant.id === "ask-best") return t("variant.best");
  if (variant.id.startsWith("ask-line-")) return t("variant.checked");
  if (variant.id.startsWith("ask-take-")) return t("variant.capture");
  if (variant.id === "ask-move") return variant.san[0] ? t("variant.after", { move: variant.san[0] }) : variant.label;
  const known = VARIANT_SUFFIX.find(([suffix]) => variant.id.endsWith(suffix));
  if (known) return t(known[1]);
  if (/^(try|drill|lesson)-/.test(variant.id)) return t("variant.yours");
  return variant.label;
}

/** An opponent level's name in the UI language (games store the Czech label of their time). */
export function opponentName(level: Pick<Level, "id" | "label">): string {
  return tMaybe(`opponent.${level.id}`, level.label);
}

export function opponentHint(level: Pick<Level, "id" | "description">): string {
  return tMaybe(`opponent.${level.id}.hint`, level.description ?? "");
}
