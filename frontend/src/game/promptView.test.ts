import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "../i18n";
import { positionsAfter } from "../lib/chess";
import { hintShapes, previewOf, previewStatus, promptPosition, shownCheck } from "./promptView";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const plain = (text: string) => text.replace(/\u00a0/g, " ");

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

describe("the status of a position shown instead of the game's", () => {
  afterEach(() => setLanguage("cs"));
  // Training 1.e4 e5 2.Bc4 c6 3.Qh5 Nf6 4.Qh3 h6 5.Qe6+ dxe6: the player is White, the live game waits for White.
  const ucis = "e2e4 e7e5 f1c4 c7c6 d1h5 g8f6 h5h3 h7h6 h3e6 d7e6".split(" ");
  const moves = ucis.map((uci, i) => ({ uci, by: i % 2 === 0 ? ("human" as const) : ("bot" as const) }));
  const positions = positionsAfter(START, ucis);

  it.each([
    ["cs", "Ukázka po tvém tahu · šach, odpovídá černý", "Prohlížíš pozici před tvým tahem", "Prohlížíš dřívější pozici · na tahu bílý"],
    ["en", "Preview after your move · check, Black to reply", "Viewing the position before your move", "Viewing an earlier position · White to move"],
  ] as const)("says whose move it is on the board shown, with its check (%s)", (lang, after, before, earlier) => {
    setLanguage(lang);
    // After 5.Qe6+ Black is in check and must reply, though the live game says it is White's move.
    expect(shownCheck(positions[9])).toBe(true);
    expect(plain(previewStatus(positions[9], previewOf(9, moves)))).toBe(after);
    expect(plain(previewStatus(positions[8], previewOf(8, moves)))).toBe(before);
    expect(plain(previewStatus(positions[4], previewOf(4, moves)))).toBe(earlier);
  });

  it("marks the hint's squares only on the prompt's board, and draws no arrow for it", () => {
    const prompt = {
      question: "?",
      hint: "Podívej se na pěšce na f7.",
      hintSquares: ["f7"],
      solution: { text: "", moves: ["h3e6"], san: ["Qe6+"], fen: positions[8] },
    };
    expect(hintShapes(prompt, positions[8])).toEqual([{ orig: "f7", brush: "hint" }]);
    expect(hintShapes(prompt, positions[9])).toEqual([]);
    expect(hintShapes({ ...prompt, hintSquares: [] }, positions[8])).toEqual([]);
    expect(hintShapes(undefined, positions[8])).toEqual([]);
  });
});
