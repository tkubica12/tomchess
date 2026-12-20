import { describe, expect, it } from "vitest";
import type { GameState } from "../api/types";
import { staleAfter } from "./useGame";

const at = (revision: number) => ({ id: "g1", revision }) as GameState;

describe("revision notices between tabs", () => {
  it("re-reads the game only for a newer revision of the same game", () => {
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", at(7), false)).toBe(true);
    expect(staleAfter({ id: "g1", revision: 7 }, "g1", at(7), false)).toBe(false);
    expect(staleAfter({ id: "g2", revision: 9 }, "g1", at(7), false)).toBe(false);
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", null, false)).toBe(true);
  });

  it("does not interrupt a move on its way or trust a malformed notice", () => {
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", at(7), true)).toBe(false);
    expect(staleAfter("g1", "g1", at(7), false)).toBe(false);
    expect(staleAfter(null, "g1", at(7), false)).toBe(false);
  });
});
