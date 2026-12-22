import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { GameState, LiveComment } from "../api/types";
import { t } from "../i18n";
import { coachedAt, commentTarget, gradesWanted, keepPlayed, latestHumanPly, stillPlayed, type Asked, type CoachedMove } from "./liveCoach";

export interface ShownComment extends CoachedMove {
  comment: LiveComment;
}

/** What the player has opened of the newest comment's prompt. */
export interface Revealed {
  hint: boolean;
  solution: boolean;
}

export interface LiveCoach {
  enabled: boolean;
  toggling: boolean;
  thinking: CoachedMove | null;
  comments: ShownComment[];
  error: string | null;
  setEnabled: (on: boolean) => void;
  revealed: Revealed;
  reveal: (part: keyof Revealed) => void;
}

const KEEP = 3;
const SILENT = new Set(["coach_comments_off", "not_training", "game_not_active", "invalid_ply"]);
const HIDDEN: Revealed = { hint: false, solution: false };

function errorText(error: unknown): string | null {
  if (error instanceof ApiError) {
    if (error.code && SILENT.has(error.code)) return null;
    if (error.code === "coach_unavailable") return t("live.unavailable");
    if (error.code === "coach_limit") return t("live.limit");
  }
  return t("live.error");
}

/**
 * A quick grade after each of the player's moves in a training game, with a short comment while the switch
 * is on. Never touches the move flow.
 */
export function useLiveCoach(state: GameState | null, applyState: (next: GameState) => void): LiveCoach {
  const training = gradesWanted(state);
  const [override, setOverride] = useState<boolean | null>(null);
  const [toggling, setToggling] = useState(false);
  const [comments, setComments] = useState<ShownComment[]>([]);
  const [thinking, setThinking] = useState<CoachedMove | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opened, setOpened] = useState<{ line: string } & Revealed>({ line: "", ...HIDDEN });
  const handled = useRef<Asked[] | null>(null);
  const inflight = useRef<AbortController | null>(null);
  // Confirmations run on beside the next move's grade: a new move does not cancel them.
  const confirming = useRef(new Set<AbortController>());
  const latest = useRef(state?.moves ?? []);

  const enabled = Boolean(training && (override ?? state?.coachComments));
  latest.current = state?.moves ?? [];
  // While the switch is saving, the server may still answer with the old setting: ask for text only after.
  const full = enabled && !toggling;

  const stop = () => {
    inflight.current?.abort();
    inflight.current = null;
    setThinking(null);
  };

  // A quick grade the review's deeper search could still change is confirmed by it and replaced in place, so a
  // training grade never turns from good to bad (or back) in the review. Failures keep the quick grade.
  const confirm = (gameId: string, target: CoachedMove) => {
    const controller = new AbortController();
    confirming.current.add(controller);
    api
      .liveComment(gameId, target.ply, controller.signal, true)
      .then((comment) => {
        if (controller.signal.aborted || (comment.uci && comment.uci !== target.uci)) return;
        if (!stillPlayed(latest.current, target)) return;
        setComments((list) => list.map((c) => (c.ply === target.ply && c.uci === target.uci ? { ...c, comment } : c)));
      })
      .catch(() => undefined)
      .finally(() => confirming.current.delete(controller));
  };

  useEffect(() => {
    if (!state || !training) return;
    const moves = state.moves;
    // A move that was already on the board when the page opened is not news.
    if (handled.current === null) {
      const ply = latestHumanPly(moves);
      handled.current = ply >= 0 ? [coachedAt(moves, ply)] : [];
    }
    handled.current = keepPlayed(handled.current, moves);
    setComments((list) => keepPlayed(list, moves));

    const target = commentTarget(moves, handled.current, full);
    if (!target) return;
    handled.current = [...handled.current.filter((h) => h.line !== target.line), { ...target, full }];
    inflight.current?.abort();
    const controller = new AbortController();
    inflight.current = controller;
    setThinking(target);
    setError(null);
    api
      .liveComment(state.id, target.ply, controller.signal)
      .then((comment) => {
        if (controller.signal.aborted || (comment.uci && comment.uci !== target.uci)) return;
        if (!stillPlayed(latest.current, target)) return;
        setComments((list) => [{ ...target, comment }, ...list.filter((c) => c.ply !== target.ply)].slice(0, KEEP));
        if (comment.cls && comment.final === false) confirm(state.id, target);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setError(errorText(err));
      })
      .finally(() => {
        if (inflight.current !== controller) return;
        inflight.current = null;
        setThinking(null);
      });
  }, [state?.id, state?.moves, training, full]);

  // A takeback can remove the move being graded: stop waiting for it.
  useEffect(() => {
    if (thinking && state && !stillPlayed(state.moves, thinking)) stop();
  }, [state?.moves, thinking]);

  useEffect(
    () => () => {
      inflight.current?.abort();
      confirming.current.forEach((controller) => controller.abort());
    },
    [],
  );

  const setEnabled = useCallback(
    (on: boolean) => {
      if (!state) return;
      setOverride(on);
      setToggling(true);
      setError(null);
      api
        .setCoachComments(state.id, on)
        .then((next) => {
          applyState(next);
          setOverride(null);
        })
        .catch(() => {
          setOverride(null);
          setError(t("live.toggleError"));
        })
        .finally(() => setToggling(false));
    },
    [state?.id, applyState],
  );

  const newest = comments[0]?.line ?? "";
  const revealed = opened.line === newest && newest ? { hint: opened.hint, solution: opened.solution } : HIDDEN;
  const reveal = useCallback(
    (part: keyof Revealed) =>
      setOpened((now) => {
        const base = now.line === newest ? now : { line: newest, ...HIDDEN };
        return part === "hint" ? { ...base, hint: true } : { ...base, solution: true };
      }),
    [newest],
  );

  return { enabled, toggling, thinking, comments, error, setEnabled, revealed, reveal };
}
