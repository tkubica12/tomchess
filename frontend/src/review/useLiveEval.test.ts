import { describe, expect, it } from "vitest";
import { evalFor, type LiveEval } from "./useLiveEval";

const result = (cp: number): LiveEval => ({ eval: { cp, mate: null, wdl: [500, 0, 500] }, lines: [], gameOver: null });

describe("evalFor", () => {
  it("never shows the previous position while the next one is computed", () => {
    const afterE4 = result(30);
    expect(evalFor({ result: afterE4, forKey: "0:e2e4" }, "0:e2e4", null)).toBe(afterE4);
    expect(evalFor({ result: afterE4, forKey: "0:e2e4" }, "0:e2e4 e7e5", null)).toBeNull();
    expect(evalFor({ result: afterE4, forKey: "0:e2e4 e7e5" }, "0:e2e4", null)).toBeNull();
    expect(evalFor({ result: null, forKey: null }, null, null)).toBeNull();
  });

  it("prefers the stored evaluation of a game position", () => {
    const stored = result(-10);
    expect(evalFor({ result: result(30), forKey: "4:" }, "5:", stored)).toBe(stored);
  });
});
