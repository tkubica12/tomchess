import { afterEach, describe, expect, it } from "vitest";
import { cs, type MessageKey } from "./cs";
import { en } from "./en";
import { formatDate, formatDecimal, formatPercent, setLanguage, t, tPlural } from ".";

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("i18n", () => {
  afterEach(() => setLanguage("cs"));

  it("gives every English text the placeholders of its Czech original", () => {
    for (const key of Object.keys(cs) as MessageKey[]) {
      expect([key, placeholders(en[key])]).toEqual([key, placeholders(cs[key])]);
      expect(en[key].trim(), key).not.toBe("");
    }
  });

  it("switches plurals, dates, Czech line binding and the document language", () => {
    const day = Date.UTC(2026, 11, 20, 12);
    expect(tPlural("games.moves", 3)).toBe("3 tahy");
    expect(t("app.tagline")).toContain("s\u00a0trenérem");
    expect(formatDate(day)).toMatch(/20\.\s?12\.\s?2026/);
    expect([formatDecimal(94.94), formatPercent(62)]).toEqual(["94,9", "62\u00a0%"]);

    setLanguage("en");
    expect(document.documentElement.lang).toBe("en");
    expect([tPlural("games.moves", 1), tPlural("games.moves", 3)]).toEqual(["1 move", "3 moves"]);
    expect(t("app.description")).not.toContain("\u00a0");
    expect(formatDate(day)).toBe("20/12/2026");
    expect([formatDecimal(94.94), formatPercent(62)]).toEqual(["94.9", "62%"]);
  });
});
