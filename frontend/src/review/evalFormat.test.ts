import { describe, expect, it } from "vitest";
import { evalWords, expectedPoints, formatAccuracy, formatEval, materialBalance, percent, outlook } from "./evalFormat";
import { play } from "../lib/chess";

const ev = (cp: number | null, mate: number | null, wdl: [number, number, number] = [333, 334, 333]) => ({ cp, mate, wdl });

describe("formatEval", () => {
  it("writes pawns with a Czech decimal comma and a real minus", () => {
    expect(formatEval(ev(120, null))).toBe("+1,2");
    expect(formatEval(ev(-34, null))).toBe("\u22120,3");
    expect(formatEval(ev(1525, null))).toBe("+15,3");
  });

  it("drops the sign when the score rounds to zero", () => {
    expect(formatEval(ev(4, null))).toBe("0,0");
    expect(formatEval(ev(-4, null))).toBe("0,0");
    expect(formatEval(ev(null, null))).toBe("0,0");
  });

  it("writes mates from White's view", () => {
    expect(formatEval(ev(null, 3))).toBe("M3");
    expect(formatEval(ev(null, -2))).toBe("\u2212M2");
    expect(formatEval(ev(null, 0, [1000, 0, 0]))).toBe("1–0");
    expect(formatEval(ev(null, 0, [0, 0, 1000]))).toBe("0–1");
  });
});

describe("evalWords", () => {
  it("names who stands better at 0.3, 1 and 3 pawns", () => {
    expect(evalWords(ev(30, null))).toBe("Vyrovnaná pozice");
    expect(evalWords(ev(-74, null))).toBe("Mírně lépe stojí černý");
    expect(evalWords(ev(101, null))).toBe("Lépe stojí bílý");
    expect(evalWords(ev(-301, null))).toBe("Černý má rozhodující výhodu");
  });

  it("names a forced mate and a mate on the board", () => {
    expect(evalWords(ev(null, 2))).toBe("Bílý má vynucený mat");
    expect(evalWords(ev(null, 0, [0, 0, 1000]))).toBe("Mat");
  });
});

describe("expectedPoints", () => {
  it("follows the Lichess win curve from centipawns, not the steeper engine WDL", () => {
    expect(expectedPoints(ev(0, null, [600, 300, 100]))).toBeCloseTo(0.5);
    expect(expectedPoints(ev(100, null, [400, 590, 10]))).toBeCloseTo(0.591, 3);
    expect(expectedPoints(ev(-5000, null, [0, 0, 1000]))).toBeCloseTo(0.0246, 3);
  });

  it("clamps mates to a decided result", () => {
    expect(expectedPoints(ev(null, 4, [900, 100, 0]))).toBe(1);
    expect(expectedPoints(ev(null, -1, [0, 0, 1000]))).toBe(0);
    expect(expectedPoints(ev(null, 0, [0, 0, 1000]))).toBe(0);
  });
});

describe("material and outlook", () => {
  it("keeps the player's perspective for the original board, a branch, a promotion and the result", () => {
    const start = "rnbqkb1r/1p3ppp/p3pn2/2pp4/3PP3/2NB1N2/PPP2PPP/R1BQK2R b KQkq - 0 6";
    const take = play(start, ["d5e4"]);
    expect(materialBalance(take, "black")).toBe(1);
    expect(materialBalance(take, "white")).toBe(-1);
    expect(materialBalance(play(start, ["c5c4"]), "black")).toBe(0);
    expect(materialBalance(play("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", ["a7a8q"]), "white")).toBe(9);
    expect(outlook(ev(null, 0, [0, 0, 1000]), "white")).toBe(0);
    expect(outlook(ev(null, 0, [0, 0, 1000]), "black")).toBe(1);
    expect(outlook(ev(0, null, [0, 1000, 0]), "black")).toBe(0.5);
  });

  it("follows the evaluation curve through Black's missed fork, not the win component", () => {
    const before = ev(-261, null, [0, 0, 1000]);
    const after = ev(750, null, [1000, 0, 0]);
    expect(percent(outlook(before, "black"))).toBe("72\u00a0%");
    expect(percent(outlook(after, "black"))).toBe("6\u00a0%");
    expect(outlook(after, "black")).toBe(1 - expectedPoints(after));
  });
});

describe("percent and accuracy", () => {
  it("uses Czech typography", () => {
    expect(percent(0.618)).toBe("62\u00a0%");
    expect(formatAccuracy(87.44)).toBe("87,4");
    expect(formatAccuracy(null)).toBe("–");
  });
});
