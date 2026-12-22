import { describe, expect, it } from "vitest";
import type { AppConfig } from "../api/types";
import { availableLevelId } from "./levels";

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
