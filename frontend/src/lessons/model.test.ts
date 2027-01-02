import { describe, expect, it } from "vitest";
import type { LessonCourse, LessonStep, LessonSummary, Repertoire, RepertoireNode } from "../api/types";
import {
  INITIAL_FEN,
  childByUci,
  firstOpenStep,
  fenAt,
  goalText,
  indexNodes,
  lessonShare,
  lessonState,
  lineThrough,
  nextLesson,
  nextStepIndex,
  numberedMoves,
  openingAt,
  pathTo,
  playerMoveAt,
  resumeStep,
  stepForward,
  turnAt,
  withoutOverlaps,
} from "./model";

function node(id: string, parent: string | null, san: string, uci: string, mover: "white" | "black", children: string[], opening: RepertoireNode["opening"] = null): RepertoireNode {
  return { id, parent, san, uci, fen: `fen-${id}`, purpose: `why ${san}`, mover, opening, children };
}

// 1.e4 e5 (1…c5) 2.Nf3 Nc6 — White repertoire with two covered replies.
const REP: Repertoire = {
  seen: [], known: [], aided: [], resume: null, clean: { open: 1 },
  side: "white",
  roots: ["e4"],
  nodes: [
    node("e4", null, "e4", "e2e4", "white", ["e5", "c5"], { eco: "B00", name: "King's Pawn Game" }),
    node("e5", "e4", "e5", "e7e5", "black", ["nf3"]),
    node("c5", "e4", "c5", "c7c5", "black", ["nf3b"], { eco: "B20", name: "Sicilian Defense" }),
    node("nf3", "e5", "Nf3", "g1f3", "white", ["nc6"]),
    node("nc6", "nf3", "Nc6", "b8c6", "black", []),
    node("nf3b", "c5", "Nf3", "g1f3", "white", []),
  ],
  lines: [
    { id: "open", title: "Otevřená hra", nodes: ["e4", "e5", "nf3", "nc6"], clean: 1, chapters: [], decisions: ["e4", "nf3"], plans: [] },
    { id: "sic", title: "Sicilská", nodes: ["e4", "c5", "nf3b"], clean: 0, chapters: [], decisions: ["e4", "nf3b"], plans: [] },
  ],
};
const IDX = indexNodes(REP);

const summary = (id: string, done: number, total: number, complete = false): LessonSummary => ({
  id, course: "mates", kind: "steps", title: id, summary: "", side: null, done, total, complete,
});

it("resumes a partially studied opening before any clean line and distinguishes unaided moves", () => {
  const started = { ...summary("opening", 0, 8), studied: 3, mastered: 1, decisions: 10 };
  expect(lessonState(started)).toBe("started");
  expect(lessonShare(started)).toBe(0.2);
  expect(nextLesson([{ id: "openings", title: "", summary: "", lessons: [summary("new", 0, 5), started] }])).toBe(started);
});

describe("repertoire tree", () => {
  it("walks from the root to a node and reads the position", () => {
    expect(pathTo(IDX, "nc6").map((n) => n.id)).toEqual(["e4", "e5", "nf3", "nc6"]);
    expect(pathTo(IDX, null)).toEqual([]);
    expect(fenAt(IDX, null)).toBe(INITIAL_FEN);
    expect(fenAt(IDX, "e5")).toBe("fen-e5");
  });

  it("knows whose turn it is and which move is the player's", () => {
    expect(turnAt(IDX, null)).toBe("white");
    expect(turnAt(IDX, "e4")).toBe("black");
    expect(playerMoveAt(REP, IDX, null)?.id).toBe("e4");
    expect(playerMoveAt(REP, IDX, "e4")).toBeNull();
    expect(playerMoveAt(REP, IDX, "c5")?.id).toBe("nf3b");
    expect(playerMoveAt(REP, IDX, "nf3b")).toBeNull();
  });

  it("matches board moves to covered replies", () => {
    expect(childByUci(REP, IDX, "e4", "c7c5")?.id).toBe("c5");
    expect(childByUci(REP, IDX, "e4", "d7d5")).toBeNull();
  });

  it("steps forward along the focused line, else the main reply", () => {
    const sic = REP.lines[1];
    expect(stepForward(REP, IDX, "e4", sic)?.id).toBe("c5");
    expect(stepForward(REP, IDX, "e4", null)?.id).toBe("e5");
    expect(stepForward(REP, IDX, null, sic)?.id).toBe("e4");
    expect(stepForward(REP, IDX, "nc6", null)).toBeNull();
  });

  it("finds the nearest opening name and the line through a node", () => {
    expect(openingAt(IDX, "nf3b")).toEqual({ eco: "B20", name: "Sicilian Defense" });
    expect(openingAt(IDX, "nc6")?.eco).toBe("B00");
    expect(lineThrough(REP, "e4", "sic")?.id).toBe("sic");
    expect(lineThrough(REP, "nc6", "sic")?.id).toBe("open");
  });
});

describe("lesson progress", () => {
  it("derives state and share", () => {
    expect(lessonState(summary("a", 0, 3))).toBe("new");
    expect(lessonState(summary("a", 1, 3))).toBe("started");
    expect(lessonState(summary("a", 3, 3, true))).toBe("complete");
    expect(lessonShare(summary("a", 1, 4))).toBe(0.25);
    expect(lessonShare(summary("a", 0, 0))).toBe(0);
    expect(lessonShare(summary("a", 2, 4, true))).toBe(1);
  });

  it("continues a started lesson before a new one", () => {
    const courses: LessonCourse[] = [
      { id: "openings", title: "", summary: "", lessons: [summary("done", 2, 2, true), summary("fresh", 0, 2)] },
      { id: "mates", title: "", summary: "", lessons: [summary("half", 1, 3)] },
    ];
    expect(nextLesson(courses)?.id).toBe("half");
    expect(nextLesson([{ ...courses[0], lessons: [summary("done", 2, 2, true)] }])).toBeNull();
  });

  it("picks the next open step", () => {
    const step = (id: string, done: boolean) => ({ id, type: "find", title: "", prompt: "", done }) as LessonStep;
    const steps = [step("a", true), step("b", false), step("c", true), step("d", false)];
    expect(firstOpenStep(steps)).toBe(1);
    expect(nextStepIndex(steps, 1)).toBe(3);
    expect(nextStepIndex(steps, 3)).toBe(1);
    const all = steps.map((s) => ({ ...s, done: true }));
    expect(firstOpenStep(all)).toBe(0);
    expect(nextStepIndex(all, 2)).toBe(3);
    expect(nextStepIndex(all, 3)).toBeNull();
  });

  it("returns to the step whose attempt was running", () => {
    const step = (id: string, type: LessonStep["type"], done: boolean) => ({ id, type, title: "", prompt: "", done }) as LessonStep;
    const steps = [step("sixth", "goal", true), step("tempo", "goal", false), step("defend", "goal", false)];
    expect(resumeStep(steps, (id) => id === "defend")).toBe(2);
    expect(resumeStep(steps, () => false)).toBe(1);
  });

  it("summarises goals", () => {
    expect(goalText({ goal: "mate", maxMoves: 10 })).toEqual({ key: "mate", n: 10 });
    expect(goalText({ goal: "promote" })).toEqual({ key: "promoteAny", n: 0 });
    expect(goalText({ goal: "hold", holdMoves: 12 })).toEqual({ key: "hold", n: 12 });
  });
});

describe("run moves", () => {
  it("numbers moves from the start position", () => {
    expect(numberedMoves(INITIAL_FEN, [{ san: "e4" }, { san: "e5" }, { san: "Nf3" }]).map((m) => m.prefix)).toEqual(["1.", "", "2."]);
    expect(numberedMoves("8/8/8/8/8/8/8/8 b - - 0 7", [{ san: "Kd6" }, { san: "Qc5" }]).map((m) => m.prefix)).toEqual(["7…", "8."]);
  });
});

describe("withoutOverlaps", () => {
  it("keeps one arrow per square and direction, so e7–e6 does not hide under e7–e5", () => {
    const shapes = [
      { orig: "e7", dest: "e5", brush: "line" },
      { orig: "e7", dest: "e6", brush: "human" },
      { orig: "c7", dest: "c5", brush: "human" },
      { orig: "g8", dest: "f6", brush: "human" },
      { orig: "e7", dest: "d6", brush: "human" },
    ] as const;
    expect(withoutOverlaps([...shapes]).map((s) => `${s.orig}${s.dest}`)).toEqual(["e7e5", "c7c5", "g8f6", "e7d6"]);
  });
});
