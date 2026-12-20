import { describe, expect, it } from "vitest";
import { clockAt, formatClock, isLowTime } from "./clock";
import { figurine, needsPromotion, play, positionsAfter, sanOf, toUci } from "./chess";

describe("clock", () => {
  const snapshot = { whiteMs: 600_000, blackMs: 300_000, running: "white" as const, serverNow: 0 };

  it("extrapolates only the running side from the moment the snapshot arrived", () => {
    const view = clockAt(snapshot, 1_000, 6_000);
    expect(view).toEqual({ white: 595_000, black: 300_000, running: "white" });
  });

  it("never shows negative time and stops at zero", () => {
    expect(clockAt(snapshot, 0, 700_000)?.white).toBe(0);
  });

  it("pins both clocks while a move is being sent", () => {
    expect(clockAt(snapshot, 0, 50_000, true)).toEqual({ white: 600_000, black: 300_000, running: null });
  });

  it("formats like a tournament clock", () => {
    expect(formatClock(600_000)).toBe("10:00");
    expect(formatClock(65_400)).toBe("1:05");
    expect(formatClock(9_870)).toBe("0:09.8");
    expect(formatClock(3_725_000)).toBe("1:02:05");
  });

  it("warns at ten percent of the base time but at most thirty seconds", () => {
    expect(isLowTime(30_000, 600_000)).toBe(true);
    expect(isLowTime(31_000, 600_000)).toBe(false);
    expect(isLowTime(18_000, 180_000)).toBe(true);
  });
});

describe("chess helpers", () => {
  const castlingFen = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1";

  it("turns a king dropped on its rook into standard castling UCI", () => {
    expect(toUci(castlingFen, "e1", "h1")).toBe("e1g1");
    expect(toUci(castlingFen, "e1", "a1")).toBe("e1c1");
    expect(toUci(castlingFen, "e1", "g1")).toBe("e1g1");
  });

  it("plays castling given in standard UCI", () => {
    expect(play(castlingFen, ["e1g1"]).split(" ")[0]).toBe("r3k2r/8/8/8/8/8/8/R4RK1");
  });

  it("detects promotions for both colours", () => {
    expect(needsPromotion("8/P7/8/8/8/8/8/k6K w - - 0 1", "a7", "a8")).toBe(true);
    expect(needsPromotion("k6K/8/8/8/8/8/p7/8 b - - 0 1", "a2", "a1")).toBe(true);
    expect(needsPromotion("8/P7/8/8/8/8/8/k6K w - - 0 1", "h1", "h2")).toBe(false);
    expect(toUci("8/P7/8/8/8/8/8/k6K w - - 0 1", "a7", "a8", "n")).toBe("a7a8n");
  });

  it("rejects illegal moves instead of showing them optimistically", () => {
    expect(() => play("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", ["e2e5"])).toThrow();
  });

  it("names optimistic moves in SAN and replays history", () => {
    const start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    expect(sanOf(start, "g1f3")).toBe("Nf3");
    expect(positionsAfter(start, ["e2e4", "e7e5"])).toHaveLength(3);
  });

  it("writes figurines for pieces and promotions only", () => {
    expect(figurine("Nbd7")).toBe("♘\uFE0Ebd7");
    expect(figurine("exd8=Q+")).toBe("exd8=♕\uFE0E+");
    expect(figurine("O-O")).toBe("O-O");
  });
});
