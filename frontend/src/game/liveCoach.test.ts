import { describe, expect, it } from "vitest";
import { afterConfirm, badgeTarget, coachedAt, commentTarget, gradeBadge, gradeLook, gradesWanted, keepPlayed, moveLabel, stillPlayed } from "./liveCoach";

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
    expect(stillPlayed(sicilian, nf3)).toBe(false);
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
    expect(stillPlayed(after, nf3)).toBe(false);
    expect(stillPlayed(same, nf3)).toBe(true);
  });

  it("asks again for the text of a move graded while comments were off", () => {
    const moves = [h("e2e4"), b("e7e5"), h("g1f3")];
    const gradeOnly = [{ ...nf3, full: false }];
    expect(commentTarget(moves, gradeOnly, false)).toBeNull();
    expect(commentTarget(moves, gradeOnly, true)).toEqual(nf3);
    expect(commentTarget(moves, [{ ...nf3, full: true }], true)).toBeNull();
    // A move asked with comments on is not asked again after switching them off.
    expect(commentTarget(moves, [{ ...nf3, full: true }], false)).toBeNull();
  });

  it("grades only active training games, whatever the switch", () => {
    expect(gradesWanted({ mode: "training", status: "active" })).toBe(true);
    expect(gradesWanted({ mode: "rated", status: "active" })).toBe(false);
    expect(gradesWanted({ mode: "training", status: "finished" })).toBe(false);
    expect(gradesWanted(null)).toBe(false);
  });

  it("keeps the badge on the latest human move until the next one or a takeback", () => {
    const e4 = { ply: 0, uci: "e2e4", line: "e2e4" };
    const graded = [{ ...nf3, cls: "best" }, { ...e4, cls: "book" }];
    const moves = [h("e2e4"), b("e7e5"), h("g1f3")];
    expect(badgeTarget(moves, graded)).toBe(graded[0]);
    // The bot's reply leaves the badge in place.
    expect(badgeTarget([...moves, b("b8c6")], graded)).toBe(graded[0]);
    // The next move waits for its own grade; the old one does not move onto it.
    expect(badgeTarget([...moves, b("b8c6"), h("f1b5")], graded)).toBeNull();
    expect(badgeTarget([h("e2e4"), b("e7e5")], graded)).toBeNull();
    expect(badgeTarget(moves, [])).toBeNull();
  });

  it("draws the badge on the square with the class mark or icon", () => {
    const blunder = gradeBadge("f3", "blunder");
    expect(blunder.orig).toBe("f3");
    expect(blunder.customSvg?.html).toContain("grade-badge grade-badge--blunder\"");
    expect(blunder.customSvg?.html).toContain(">??</text>");
    const more = gradeBadge("h7", "more", "preliminary").customSvg?.html ?? "";
    expect(more).toContain("grade-badge--more grade-badge--preliminary");
    expect(more).toContain("<path");
    expect(more).not.toContain("<text");
    // Too close to call: a neutral "…", no class and no colour verdict.
    const pending = gradeBadge("h7", "inaccuracy", "pending").customSvg?.html ?? "";
    expect(pending).toContain("grade-badge grade-badge--pending\"");
    expect(pending).toContain(">…</text>");
    expect(pending).not.toContain("inaccuracy");
  });

  it("keeps an estimate an estimate until a confirmation comes", () => {
    const base = { ply: 4, uci: "d1h5", san: "Qh5", text: "", tier: "engine" as const };
    const quick = { ...base, cls: "excellent" as const, final: false, preliminary: true, pending: false };
    const checking = { ...base, cls: "inaccuracy" as const, final: false, preliminary: false, pending: true };
    expect(gradeLook(quick)).toBe("preliminary");
    expect(gradeLook(checking)).toBe("pending");
    expect(gradeLook({ final: true })).toBe("final");
    expect(gradeLook({ tentative: true })).toBe("pending");

    // A failed confirmation (no answer) or one the server could not save stays non-final, with its old look.
    expect(afterConfirm(quick, null)).toMatchObject({ final: false, unconfirmed: true, cls: "excellent" });
    expect(gradeLook(afterConfirm(quick, null))).toBe("preliminary");
    expect(gradeLook(afterConfirm(checking, null))).toBe("pending");
    const unsaved = { ...quick, unconfirmed: true };
    expect(gradeLook(afterConfirm(quick, unsaved))).toBe("preliminary");
    // A confirmed answer replaces the estimate.
    const confirmed = { ...base, cls: "good" as const, final: true, preliminary: false, pending: false };
    expect(afterConfirm(quick, confirmed)).toBe(confirmed);
    expect(gradeLook(afterConfirm(checking, confirmed))).toBe("final");
  });

  it("numbers moves from the start position", () => {
    expect(moveLabel(START, 2, "Nf3")).toBe("2.\u00a0♘\uFE0Ef3");
    expect(moveLabel(START, 1, "e5")).toBe("1…\u00a0e5");
    expect(moveLabel("8/8/8/8/8/8/8/K6k b - - 0 12", 0, "Kg2")).toBe("12…\u00a0♔\uFE0Eg2");
  });
});
