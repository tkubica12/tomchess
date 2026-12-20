import { describe, expect, it } from "vitest";
import { acceptComment, coachedAt, commentTarget, keepPlayed, moveLabel } from "./liveCoach";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const h = (uci: string) => ({ uci, by: "human" as const });
const b = (uci: string) => ({ uci, by: "bot" as const });
const nf3 = { ply: 2, uci: "g1f3", line: "e2e4 e7e5 g1f3" };

describe("live coach", () => {
  it("targets the newest human move once", () => {
    const moves = [h("e2e4"), b("e7e5"), h("g1f3")];
    expect(commentTarget(moves, [])).toEqual(nf3);
    expect(commentTarget(moves, [nf3])).toBeNull();
    // The bot's reply does not create a new target.
    expect(commentTarget([...moves, b("b8c6")], [nf3])).toBeNull();
    expect(commentTarget([b("e2e4")], [])).toBeNull();
  });

  it("asks again when a taken-back move is replaced at the same index", () => {
    expect(commentTarget([h("e2e4"), b("e7e5"), h("f1c4")], [nf3])).toEqual({ ply: 2, uci: "f1c4", line: "e2e4 e7e5 f1c4" });
  });

  it("treats the same move after a different reply as a new position", () => {
    const sicilian = [h("e2e4"), b("c7c5"), h("g1f3")];
    expect(commentTarget(sicilian, [nf3])).toEqual(coachedAt(sicilian, 2));
    expect(keepPlayed([{ ...nf3, text: "after 1…e5" }], sicilian)).toEqual([]);
    expect(acceptComment(sicilian, nf3, true)).toBe(false);
  });

  it("drops comments and stale answers for moves that were taken back", () => {
    const e4 = { ply: 0, uci: "e2e4", line: "e2e4" };
    const comments = [
      { ...nf3, text: "a" },
      { ...e4, text: "b" },
    ];
    const after = [h("e2e4"), b("e7e5")];
    expect(keepPlayed(comments, after)).toEqual([comments[1]]);
    const same = [h("e2e4"), b("e7e5"), h("g1f3")];
    expect(keepPlayed(comments, same)).toBe(comments);
    expect(acceptComment(after, nf3, true)).toBe(false);
    expect(acceptComment(same, nf3, true)).toBe(true);
    expect(acceptComment(same, nf3, false)).toBe(false);
  });

  it("numbers moves from the start position", () => {
    expect(moveLabel(START, 2, "Nf3")).toBe("2.\u00a0♘\uFE0Ef3");
    expect(moveLabel(START, 1, "e5")).toBe("1…\u00a0e5");
    expect(moveLabel("8/8/8/8/8/8/8/K6k b - - 0 12", 0, "Kg2")).toBe("12…\u00a0♔\uFE0Eg2");
  });
});
