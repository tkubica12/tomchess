import { describe, expect, it } from "vitest";
import { positionsAfter } from "../lib/chess";
import { promptPosition } from "./promptView";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

describe("promptPosition", () => {
  it("finds a reply prompt's position after the graded move once the bot has moved the piece on", () => {
    // 1.d4 d5 2.c4 g6 3.Nc3 c6 4.Nf3 f5 5.Bg5 Bh6 6.e3 Bxg5 7.Bd3 Bf6: the hint is about the bishop on g5, which
    // stood there right after 7.Bd3 but is on f6 on the live board.
    const ucis = "d2d4 d7d5 c2c4 g7g6 b1c3 c7c6 g1f3 f7f5 c1g5 f8h6 e2e3 h6g5 f1d3 g5f6".split(" ");
    const positions = positionsAfter(START, ucis);
    const at = promptPosition(positions[13], 12, positions);
    expect(at).toEqual({ ply: 13, after: true });
    expect(at?.ply).not.toBe(positions.length - 1);
  });

  it("finds a missed-mate prompt's position before the graded move", () => {
    // 1.e4 e5 2.Bc4 c6 3.Qh5 Nf6 4.Qh3 h6: the mate 4.Qxf7# was there before 4.Qh3, with the queen still on h5.
    const ucis = "e2e4 e7e5 f1c4 c7c6 d1h5 g8f6 h5h3 h7h6".split(" ");
    const positions = positionsAfter(START, ucis);
    expect(promptPosition(positions[6], 6, positions)).toEqual({ ply: 6, after: false });
  });

  it("ignores a prompt about another position, or none", () => {
    const positions = positionsAfter(START, ["e2e4", "e7e5"]);
    expect(promptPosition(positions[0], 1, positions)).toBeNull();
    expect(promptPosition(undefined, 0, positions)).toBeNull();
  });
});
