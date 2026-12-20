import { cs, type MessageKey } from "./cs";

const catalogue: Record<MessageKey, string> = cs;

export const locale = "cs-CZ";

/** Czech typography: a one-letter preposition or conjunction never ends a line. */
export function bindShortWords(text: string): string {
  return text.replace(/(^|[\s(„])([vszkouaiVSZKOUAI])\s/g, "$1$2\u00a0");
}

export function t(key: MessageKey, params?: Record<string, string | number>): string {
  const template = bindShortWords(catalogue[key] ?? key);
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? `{${name}}`));
}

/** Translate a server-provided code when the catalogue knows it. */
export function tCode(prefix: "error" | "reason", code: string | null | undefined, fallback: MessageKey): string {
  const key = `${prefix}.${code}` as MessageKey;
  return code && key in catalogue ? bindShortWords(catalogue[key]) : t(fallback);
}

/** A catalogue entry for a key built at run time, or `fallback` (e.g. an unknown puzzle theme). */
export function tMaybe(key: string, fallback: string): string {
  return key in catalogue ? bindShortWords(catalogue[key as MessageKey]) : fallback;
}

type PluralBase =
  | "games.moves"
  | "profile.rating.games"
  | "profile.sample.all"
  | "profile.sample.games"
  | "profile.sample.analysed"
  | "training.days"
  | "training.rating.games"
  | "training.again";

/** Czech has three plural forms: 1, 2–4 and the rest. */
export function tPlural(base: PluralBase, n: number): string {
  const form = n === 1 ? "one" : n >= 2 && n <= 4 ? "few" : "many";
  return t(`${base}.${form}` as MessageKey, { n });
}

const dateFormat = new Intl.DateTimeFormat(locale, { day: "numeric", month: "numeric", year: "numeric" });
const timeFormat = new Intl.DateTimeFormat(locale, { hour: "numeric", minute: "2-digit" });

export function formatDate(ms: number): string {
  return dateFormat.format(new Date(ms));
}

export function formatDateTime(ms: number): string {
  return `${dateFormat.format(new Date(ms))}, ${timeFormat.format(new Date(ms))}`;
}

export type { MessageKey };
