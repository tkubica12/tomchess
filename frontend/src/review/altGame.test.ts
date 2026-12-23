import { afterEach, describe, expect, it } from "vitest";
import { positionsAfter } from "../lib/chess";
import { branchRecords, leaveGame, loadAlt, outcomeOf, saveAlt, takeBack, type AltGame } from "./altGame";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const GAME = ["e2e4", "e7e5", "g1f3", "b8c6"];
const FENS = positionsAfter(START, GAME);

describe("alternative game", () => {
  afterEach(() => window.localStorage.clear());

  it("leaves the game where the line first differs, and not at all when it only replays it", () => {
    expect(leaveGame(GAME, 1, ["e7e5", "f1c4", "g8f6"])).toEqual({ ply: 2, moves: ["f1c4", "g8f6"] });
    expect(leaveGame(GAME, 0, ["d2d4"])).toEqual({ ply: 0, moves: ["d2d4"] });
    expect(leaveGame(GAME, 2, ["g1f3", "b8c6"])).toEqual({ ply: 4, moves: [] });
  });

  it("gives the player's colour to the player and the other side's moves to the bot, a what-if move too", () => {
    const branch = { moves: ["b8c6", "f1b5", "a7a6"], sans: ["Nc6", "Bb5", "a6"] };
    // From the position after 1. e4 e5 2. Nf3 Black is to move: the player (White) asks "what if Nc6?".
    expect(branchRecords(FENS[3], branch, "white").map((m) => m.by)).toEqual(["bot", "human", "bot"]);
    expect(branchRecords(FENS[3], branch, "black").map((m) => m.by)).toEqual(["human", "bot", "human"]);
  });

  it("takes back the bot's answer with the player's move, or one move when the player moves both sides", () => {
    const branch = { moves: ["d2d4", "d7d5", "c2c4", "e7e6"], sans: ["d4", "d5", "c4", "e6"], cursor: 2 };
    expect(takeBack(branch, START, "white", true)).toEqual({ moves: ["d2d4", "d7d5"], sans: ["d4", "d5"], cursor: 2 });
    expect(takeBack(branch, START, "white", false)).toEqual({ moves: ["d2d4", "d7d5", "c2c4"], sans: ["d4", "d5", "c4"], cursor: 3 });
    // Only the opponent's what-if move: taking back returns to the game's position.
    expect(takeBack({ moves: ["b8c6"], sans: ["Nc6"], cursor: 1 }, FENS[3], "white", true)).toEqual({ moves: [], sans: [], cursor: 0 });
  });

  it("knows a finished position", () => {
    expect(outcomeOf("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")).toEqual({ kind: "mate", winner: "black" });
    expect(outcomeOf("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")).toEqual({ kind: "stalemate" });
    expect(outcomeOf("8/8/4k3/8/8/4K3/8/8 w - - 0 1")).toEqual({ kind: "material" });
    expect(outcomeOf(FENS[2])).toBeNull();
  });

  it("counts repetitions across the fork and distinguishes automatic from claimable draws", () => {
    const fens = positionsAfter(START, Array(4).fill(["g1f3", "g8f6", "f3g1", "f6g8"]).flat());
    expect(outcomeOf(fens[12], fens.slice(0, 12))).toBeNull();
    expect(outcomeOf(fens[16], fens.slice(0, 16))).toEqual({ kind: "draw", reason: "fivefold_repetition" });
    expect(outcomeOf(START.replace(" 0 1", " 149 80"))).toBeNull();
    expect(outcomeOf(START.replace(" 0 1", " 150 80"))).toEqual({ kind: "draw", reason: "seventyfive_moves" });
  });

  it("keeps the last alternative game for this game, and drops one that no longer fits it", () => {
    const alt: AltGame = {
      anchorPly: 2,
      branch: { moves: ["f1c4", "g8f6"], sans: ["Bc4", "Nf6"], cursor: 1 },
      respond: false,
      serial: 7,
    };
    saveAlt("g1", alt);
    expect(loadAlt("g1", FENS)).toEqual(alt);
    expect(loadAlt("g2", FENS)).toBeNull();
    // The same moves after another game's opening are not legal: nothing to continue.
    expect(loadAlt("g1", positionsAfter(START, ["d2d4", "d7d5"]))).toBeNull();
    saveAlt("g1", { ...alt, branch: { moves: [], sans: [], cursor: 0 } });
    expect(loadAlt("g1", FENS)).toBeNull();
  });
});
