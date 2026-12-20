import { describe, expect, it } from "vitest";
import { branchPlay, branchSeek, emptyBranch, movePrefix, numberedLine, plyOfFen } from "./branch";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

describe("branchPlay", () => {
  it("appends at the end of the line", () => {
    const b = branchPlay(branchPlay(emptyBranch, "e2e4", "e4"), "e7e5", "e5");
    expect(b).toEqual({ moves: ["e2e4", "e7e5"], sans: ["e4", "e5"], cursor: 2 });
  });

  it("follows the line when the same move is replayed", () => {
    const b = branchSeek({ moves: ["e2e4", "e7e5"], sans: ["e4", "e5"], cursor: 2 }, 1);
    expect(branchPlay(b, "e7e5", "e5")).toEqual({ moves: ["e2e4", "e7e5"], sans: ["e4", "e5"], cursor: 2 });
  });

  it("truncates when a different move is made at an earlier point", () => {
    const b = { moves: ["e2e4", "e7e5", "g1f3"], sans: ["e4", "e5", "Nf3"], cursor: 1 };
    expect(branchPlay(b, "c7c5", "c5")).toEqual({ moves: ["e2e4", "c7c5"], sans: ["e4", "c5"], cursor: 2 });
  });

  it("clamps seeking", () => {
    const b = { moves: ["e2e4"], sans: ["e4"], cursor: 1 };
    expect(branchSeek(b, 5).cursor).toBe(1);
    expect(branchSeek(b, -2).cursor).toBe(0);
  });
});

describe("positions and numbering", () => {
  it("finds a game position ignoring move counters, nearest first", () => {
    const fens = [START, "x w - - 0 1", START.replace(" 0 1", " 4 3"), "y b - - 0 1"];
    expect(plyOfFen(fens, START.replace(" 0 1", " 9 9"), 3)).toBe(2);
    expect(plyOfFen(fens, START, 0)).toBe(0);
    expect(plyOfFen(fens, "z w - - 0 1")).toBe(-1);
  });

  it("numbers moves from the FEN before them", () => {
    expect(movePrefix(START)).toBe("1.");
    expect(movePrefix("8/8/8/8/8/8/8/8 b - - 0 12")).toBe("12…");
    expect(numberedLine(START, ["e2e4", "e7e5", "g1f3"], ["e4", "e5", "Nf3"])).toEqual([
      { prefix: "1.", san: "e4" },
      { prefix: "", san: "e5" },
      { prefix: "2.", san: "Nf3" },
    ]);
    const black = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1";
    expect(numberedLine(black, ["e7e5"], ["e5"])).toEqual([{ prefix: "1…", san: "e5" }]);
  });
});
