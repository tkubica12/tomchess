import { describe, expect, it } from "vitest";
import type { AppConfig } from "../api/types";
import { availableLevelId, quickStart } from "./levels";

const level = (id: string) => ({ id, engine: "maia" as const, label: id, description: "" });
const config = {
  levels: [level("maia-400"), level("maia-800")],
  defaultLevel: "maia-800",
  ladderVersion: "test",
  replacedLevels: { "maia-200": "maia-400", "maia-1000": "maia-800", "gone": "missing" },
  timeControls: ["10+5"],
  defaultTimeControl: "10+5",
} as AppConfig;

describe("availableLevelId", () => {
  it("keeps an enabled level and maps a retired one to its replacement", () => {
    expect(availableLevelId(config, "maia-400")).toBe("maia-400");
    expect(availableLevelId(config, "maia-1000")).toBe("maia-800");
  });

  it("returns nothing for unknown ids, replacements that are not offered or a missing config", () => {
    expect(availableLevelId(config, "maia-9999")).toBeUndefined();
    expect(availableLevelId(config, "gone")).toBeUndefined();
    expect(availableLevelId(config, undefined)).toBeUndefined();
    expect(availableLevelId(null, "maia-400")).toBeUndefined();
  });
});

describe("quickStart", () => {
  it("always offers a rated 10+5 game with a random colour at the last rated level", () => {
    const last = { mode: "rated" as const, color: "black" as const, levelId: "maia-400", timeControl: "15+10" };
    expect(quickStart(config, last)).toEqual({ mode: "rated", color: "random", levelId: "maia-400", timeControl: "10+5" });
    expect(quickStart(config, { ...last, levelId: "maia-200" }).levelId).toBe("maia-400");
  });

  it("falls back to the default level without a usable rated setup", () => {
    expect(quickStart(config, null)).toEqual({ mode: "rated", color: "random", levelId: "maia-800", timeControl: "10+5" });
    expect(quickStart(config, { mode: "rated", color: "white", levelId: "maia-9999", timeControl: "10+5" }).levelId).toBe("maia-800");
  });
});
