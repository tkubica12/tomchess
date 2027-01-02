import type { DrawShape } from "chessground/draw";
import type {
  Color,
  LessonCourse,
  LessonDetail,
  LessonStep,
  LessonSummary,
  Repertoire,
  RepertoireLine,
  RepertoireNode,
  RunMove,
} from "../api/types";

export const INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

// ------------------------------------------------------------------------------------------------ overview

export type LessonState = "new" | "started" | "complete";

export function lessonState(lesson: Pick<LessonSummary, "done" | "total" | "complete" | "studied">): LessonState {
  if (lesson.complete) return "complete";
  return lesson.done > 0 || lesson.studied ? "started" : "new";
}

/** Share of a lesson done, 0–1 (a complete lesson is always full). */
export function lessonShare(lesson: Pick<LessonSummary, "done" | "total" | "complete" | "studied" | "mastered" | "decisions">): number {
  if (lesson.complete) return 1;
  if (lesson.decisions) return ((lesson.studied ?? 0) + (lesson.mastered ?? 0)) / (2 * lesson.decisions);
  if (lesson.total <= 0) return 0;
  return Math.min(1, Math.max(0, lesson.done / lesson.total));
}

/** The lesson to continue: the first one started but not finished, else the first not finished. */
export function nextLesson(courses: LessonCourse[]): LessonSummary | null {
  const all = courses.flatMap((course) => course.lessons);
  return all.find((l) => lessonState(l) === "started") ?? all.find((l) => !l.complete) ?? null;
}

export function courseProgress(course: LessonCourse): { done: number; total: number } {
  return { done: course.lessons.filter((l) => l.complete).length, total: course.lessons.length };
}

/** Merge a fresh summary from a move result into the loaded lesson. */
export function withSummary(detail: LessonDetail, summary: LessonSummary): LessonDetail {
  return { ...detail, ...summary };
}

export function withStep(detail: LessonDetail, step: LessonStep): LessonDetail {
  if (!detail.steps) return detail;
  return { ...detail, steps: detail.steps.map((s) => (s.id === step.id ? { ...s, ...step } : s)) };
}

/** A practised line played without a mistake raises its clean count. */
export function withCleanLine(detail: LessonDetail, lineId: string | null): LessonDetail {
  if (!detail.repertoire || !lineId) return detail;
  const lines = detail.repertoire.lines.map((line) => (line.id === lineId ? { ...line, clean: line.clean + 1 } : line));
  return { ...detail, repertoire: { ...detail.repertoire, lines } };
}

// ------------------------------------------------------------------------------------------------ steps

/** Where to start: the first unfinished step, or the first one when all are done. */
export function firstOpenStep(steps: LessonStep[]): number {
  const index = steps.findIndex((s) => !s.done);
  return index < 0 ? 0 : index;
}

/** After a reload: the step whose attempt this tab was playing, else the first unfinished one. */
export function resumeStep(steps: LessonStep[], hasRun: (stepId: string) => boolean): number {
  const index = steps.findIndex((s) => s.type === "goal" && hasRun(s.id));
  return index < 0 ? firstOpenStep(steps) : index;
}

/** The next unfinished step after ``current`` (wrapping), else simply the following one. */
export function nextStepIndex(steps: LessonStep[], current: number): number | null {
  for (let i = current + 1; i < steps.length; i++) if (!steps[i].done) return i;
  for (let i = 0; i < current; i++) if (!steps[i].done) return i;
  return current + 1 < steps.length ? current + 1 : null;
}

export type GoalTextKey = "mate" | "mateAny" | "promote" | "promoteAny" | "hold";

/** Goal summary as a catalogue key and its count ("Dej mat nejvýš v N tazích"). */
export function goalText(step: Pick<LessonStep, "goal" | "maxMoves" | "holdMoves">): { key: GoalTextKey; n: number } {
  if (step.goal === "hold") return { key: "hold", n: step.holdMoves ?? 0 };
  if (step.goal === "promote") return step.maxMoves ? { key: "promote", n: step.maxMoves } : { key: "promoteAny", n: 0 };
  return step.maxMoves ? { key: "mate", n: step.maxMoves } : { key: "mateAny", n: 0 };
}

// ------------------------------------------------------------------------------------------------ repertoire tree

export type NodeIndex = Map<string, RepertoireNode>;

export function indexNodes(rep: Repertoire): NodeIndex {
  return new Map(rep.nodes.map((node) => [node.id, node]));
}

/** The moves from the initial position to ``nodeId`` (inclusive), root first. */
export function pathTo(index: NodeIndex, nodeId: string | null): RepertoireNode[] {
  const out: RepertoireNode[] = [];
  const seen = new Set<string>();
  let current = nodeId ? index.get(nodeId) : undefined;
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    out.push(current);
    current = current.parent ? index.get(current.parent) : undefined;
  }
  return out.reverse();
}

export function fenAt(index: NodeIndex, nodeId: string | null): string {
  return (nodeId && index.get(nodeId)?.fen) || INITIAL_FEN;
}

/** Who moves next at a node (White at the initial position). */
export function turnAt(index: NodeIndex, nodeId: string | null): Color {
  const node = nodeId ? index.get(nodeId) : undefined;
  if (!node) return "white";
  return node.mover === "white" ? "black" : "white";
}

export function childrenAt(rep: Repertoire, index: NodeIndex, nodeId: string | null): RepertoireNode[] {
  const ids = nodeId ? index.get(nodeId)?.children ?? [] : rep.roots;
  return ids.map((id) => index.get(id)).filter((n): n is RepertoireNode => Boolean(n));
}

/** The repertoire move at a position where the player is to move (null otherwise or at a line end). */
export function playerMoveAt(rep: Repertoire, index: NodeIndex, nodeId: string | null): RepertoireNode | null {
  if (turnAt(index, nodeId) !== rep.side) return null;
  return childrenAt(rep, index, nodeId)[0] ?? null;
}

export function childByUci(rep: Repertoire, index: NodeIndex, nodeId: string | null, uci: string): RepertoireNode | null {
  return childrenAt(rep, index, nodeId).find((child) => child.uci === uci) ?? null;
}

/**
 * The next move when stepping forward: along the focused line when the cursor is on it,
 * otherwise the first child (the repertoire move, or the main covered reply).
 */
export function stepForward(rep: Repertoire, index: NodeIndex, nodeId: string | null, line: RepertoireLine | null): RepertoireNode | null {
  if (line) {
    const at = nodeId === null ? -1 : line.nodes.indexOf(nodeId);
    if (nodeId === null || at >= 0) {
      const next = line.nodes[at + 1];
      const node = next ? index.get(next) : undefined;
      if (node) return node;
    }
  }
  return childrenAt(rep, index, nodeId)[0] ?? null;
}

export function stepBack(index: NodeIndex, nodeId: string | null): string | null {
  return nodeId ? index.get(nodeId)?.parent ?? null : null;
}

/** The nearest named opening on the path (the node's own, else its ancestors'). */
export function openingAt(index: NodeIndex, nodeId: string | null): RepertoireNode["opening"] {
  const path = pathTo(index, nodeId);
  for (let i = path.length - 1; i >= 0; i--) if (path[i].opening) return path[i].opening;
  return null;
}

/** Arrows from one square in one direction would lie on top of each other (e7–e6 under e7–e5): keep the first. */
export function withoutOverlaps(shapes: DrawShape[]): DrawShape[] {
  const seen = new Set<string>();
  return shapes.filter((shape) => {
    if (!shape.dest) return true;
    const dx = shape.dest.charCodeAt(0) - shape.orig.charCodeAt(0);
    const dy = shape.dest.charCodeAt(1) - shape.orig.charCodeAt(1);
    const g = gcd(Math.abs(dx), Math.abs(dy)) || 1;
    const key = `${shape.orig}:${dx / g},${dy / g}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function gcd(a: number, b: number): number {
  return b === 0 ? a : gcd(b, a % b);
}

export function lineEnd(line: RepertoireLine): string | null {
  return line.nodes[line.nodes.length - 1] ?? null;
}

/** The line to follow from a node: the focused one when it passes through, else the first that does. */
export function lineThrough(rep: Repertoire, nodeId: string | null, preferred: string | null): RepertoireLine | null {
  const through = rep.lines.filter((line) => nodeId === null || line.nodes.includes(nodeId));
  return through.find((line) => line.id === preferred) ?? through[0] ?? null;
}

export function cleanLines(rep: Repertoire): number {
  return rep.lines.filter((line) => line.clean > 0).length;
}

// ------------------------------------------------------------------------------------------------ runs

/** Move-number prefix for each move of a run: "1.", "1…" (only before White's move or the first move). */
export function numberedMoves(startFen: string, moves: Pick<RunMove, "san">[]): { prefix: string; san: string }[] {
  const parts = startFen.split(" ");
  let number = Number(parts[5]) || 1;
  let white = parts[1] !== "b";
  return moves.map((move, i) => {
    const prefix = white ? `${number}.` : i === 0 ? `${number}…` : "";
    if (!white) number += 1;
    white = !white;
    return { prefix, san: move.san };
  });
}

export function runPlayerMoves(moves: Pick<RunMove, "by">[]): number {
  return moves.filter((m) => m.by === "player").length;
}

/** sessionStorage key of the running attempt, so a reload resumes it. */
export function runKey(lessonId: string, stepId: string | null): string {
  return `tomchess.lessonRun.${lessonId}.${stepId ?? "practice"}`;
}

/** Whether this tab remembers an attempt for the step (null = the practice line). */
export function hasSavedRun(lessonId: string, stepId: string | null): boolean {
  try {
    return window.sessionStorage.getItem(runKey(lessonId, stepId)) !== null;
  } catch {
    return false;
  }
}
