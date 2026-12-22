import { describe, expect, it } from "vitest";
import { setLanguage, t } from "../i18n";
import { BAD, CLASS_ICON, CLASS_MARK, CLASS_ORDER, MARKED, classLabelKey } from "./classes";

describe("move classes", () => {
  it("ranks a missed win after the good moves and before the bad ones, marked but never bad", () => {
    expect(CLASS_ORDER.slice(CLASS_ORDER.indexOf("book"), CLASS_ORDER.indexOf("inaccuracy") + 1)).toEqual(["book", "more", "inaccuracy"]);
    expect(MARKED.has("more")).toBe(true);
    expect(BAD.has("more")).toBe(false);
  });

  it.each(["cs", "en"] as const)("gives every class a glyph and a %s name", (lang) => {
    setLanguage(lang);
    try {
      for (const cls of CLASS_ORDER) {
        expect(Boolean(CLASS_MARK[cls]) !== Boolean(CLASS_ICON[cls]), cls).toBe(true);
        expect(t(classLabelKey(cls)), cls).not.toBe(`cls.${cls}`);
      }
    } finally {
      setLanguage("cs");
    }
  });
});
