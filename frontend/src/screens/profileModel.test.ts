import { describe, expect, it } from "vitest";
import type { MotifStat, RatingState } from "../api/types";
import { defaultTimeClasses, primaryRating, rankMotifs, sparkPoints } from "./profileModel";

const motif = (code: MotifStat["code"], count: number, of: number, enough: boolean): MotifStat => ({
  code,
  kind: "allowed",
  rate: { count, of, rate: of ? count / of : null, enough },
  examples: [],
});

describe("profile model", () => {
  it("ranks reliable weaknesses by rate before thin samples, hiding zeros", () => {
    const ranked = rankMotifs([
      motif("allowed_fork", 2, 3, false),
      motif("hanging_piece", 6, 100, true),
      motif("allowed_mate", 9, 60, true),
      motif("lost_material", 0, 80, true),
    ]);
    expect(ranked.map((m) => m.code)).toEqual(["allowed_mate", "hanging_piece", "allowed_fork"]);
  });

  it("leads with the tempo that has most games", () => {
    const r = (timeClass: RatingState["timeClass"], games: number, rd: number): RatingState => ({
      timeClass, rating: 700, rd, provisional: false, games, history: [],
    });
    expect(primaryRating([r("blitz", 4, 90), r("rapid", 12, 120)])?.timeClass).toBe("rapid");
    expect(primaryRating([])).toBeNull();
  });

  it("scales chart points into the box and keeps a single value centred", () => {
    expect(sparkPoints([0, 10], 100, 20, 0)).toEqual([[0, 20], [100, 0]]);
    expect(sparkPoints([5], 100, 20)).toEqual([[50, 10]]);
  });

  it("preselects rapid and blitz, else whatever was found", () => {
    expect(defaultTimeClasses({ bullet: 3, blitz: 10, rapid: 4 })).toEqual(["rapid", "blitz"]);
    expect(defaultTimeClasses({ bullet: 3, daily: 0 })).toEqual(["bullet"]);
  });
});
