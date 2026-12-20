import { cs, type MessageKey } from "./cs";
import { en } from "./en";

export type Language = "cs" | "en";

/** Czech is the default for everyone; English is a per-account choice in Settings. */
export const DEFAULT_LANGUAGE: Language = "cs";
export const LANGUAGES: readonly Language[] = ["cs", "en"];

const catalogues: Record<Language, Record<MessageKey, string>> = { cs, en };
const locales: Record<Language, string> = { cs: "cs-CZ", en: "en-GB" };

let language: Language = DEFAULT_LANGUAGE;
let catalogue: Record<MessageKey, string> = cs;
let dateFormat = makeDateFormat(locales.cs);
let timeFormat = makeTimeFormat(locales.cs);

function makeDateFormat(tag: string) {
  return new Intl.DateTimeFormat(tag, { day: "numeric", month: "numeric", year: "numeric" });
}

function makeTimeFormat(tag: string) {
  return new Intl.DateTimeFormat(tag, { hour: "numeric", minute: "2-digit" });
}

export function isLanguage(value: unknown): value is Language {
  return value === "cs" || value === "en";
}

/** Switch the UI language; the caller re-renders the tree. Also sets the document language, description and manifest. */
export function setLanguage(next: Language | null | undefined): void {
  const lang = isLanguage(next) ? next : DEFAULT_LANGUAGE;
  language = lang;
  catalogue = catalogues[lang];
  dateFormat = makeDateFormat(locales[lang]);
  timeFormat = makeTimeFormat(locales[lang]);
  if (typeof document === "undefined") return;
  document.documentElement.lang = lang;
  document.querySelector('meta[name="description"]')?.setAttribute("content", catalogue["app.description"]);
  // The build emits manifest-en.webmanifest next to the Czech one, so an English install gets English metadata.
  const manifest = document.querySelector('link[rel="manifest"]');
  const href = manifest?.getAttribute("href");
  if (manifest && href) {
    manifest.setAttribute("href", href.replace(/manifest(?:-en)?\.webmanifest$/, lang === "en" ? "manifest-en.webmanifest" : "manifest.webmanifest"));
  }
}

export function getLanguage(): Language {
  return language;
}

/** BCP 47 tag of the active language, for Intl and toLocale* calls. */
export function getLocale(): string {
  return locales[language];
}

/** A number with fixed decimals: "94,9" in Czech, "94.9" in English. */
export function formatDecimal(value: number, digits = 1): string {
  const text = value.toFixed(digits);
  return language === "cs" ? text.replace(".", ",") : text;
}

/** A whole percentage: "62 %" with a non-breaking space in Czech, "62%" in English. */
export function formatPercent(n: number): string {
  return language === "cs" ? `${n}\u00a0%` : `${n}%`;
}

/** Czech typography: a one-letter preposition or conjunction never ends a line. */
export function bindShortWords(text: string): string {
  return text.replace(/(^|[\s(„])([vszkouaiVSZKOUAI])\s/g, "$1$2\u00a0");
}

function typeset(text: string): string {
  return language === "cs" ? bindShortWords(text) : text;
}

export function t(key: MessageKey, params?: Record<string, string | number>): string {
  const template = typeset(catalogue[key] ?? key);
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? `{${name}}`));
}

/** Translate a server-provided code when the catalogue knows it. */
export function tCode(prefix: "error" | "reason", code: string | null | undefined, fallback: MessageKey): string {
  const key = `${prefix}.${code}` as MessageKey;
  return code && key in catalogue ? typeset(catalogue[key]) : t(fallback);
}

/** A catalogue entry for a key built at run time, or `fallback` (e.g. an unknown puzzle theme). */
export function tMaybe(key: string, fallback: string): string {
  return key in catalogue ? typeset(catalogue[key as MessageKey]) : fallback;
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

/** Czech has three plural forms (1, 2–4, the rest); English uses "one" and "many". */
export function tPlural(base: PluralBase, n: number): string {
  const form = n === 1 ? "one" : language === "cs" && n >= 2 && n <= 4 ? "few" : "many";
  return t(`${base}.${form}` as MessageKey, { n });
}

export function formatDate(ms: number): string {
  return dateFormat.format(new Date(ms));
}

export function formatDateTime(ms: number): string {
  return `${dateFormat.format(new Date(ms))}, ${timeFormat.format(new Date(ms))}`;
}

export type { MessageKey };
