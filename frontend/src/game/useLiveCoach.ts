import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { GameState, LiveComment, MoveRecord } from "../api/types";
import { t } from "../i18n";
import { afterConfirm, coachedAt, commentTarget, gradesWanted, keepPlayed, latestHumanPly, stillPlayed, type Asked, type CoachedMove } from "./liveCoach";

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

/** A game the coach grades move by move: a training game, or an alternative game played from a review. */
export interface CoachSource {
  /** The game the grades belong to; another one starts afresh. */
  id: string | null;
  moves: Pick<MoveRecord, "uci" | "by">[];
  /** Grades are wanted now. */
  active: boolean;
  /** The comments switch as saved. */
  comments: boolean;
  /** Moves already on the board when the game opened are not news (a training game reopened). */
  skipExisting: boolean;
  fetch: (ply: number, signal: AbortSignal, confirm: boolean) => Promise<LiveComment>;
  saveComments: (on: boolean) => Promise<void>;
}

const KEEP = 3;
/** One more try of a failed confirmation, a little later. */
const RETRY_MS = 4000;
const SILENT = new Set(["coach_comments_off", "not_training", "game_not_active", "invalid_ply"]);
const HIDDEN: Revealed = { hint: false, solution: false };
const NO_MOVES: MoveRecord[] = [];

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
  const id = state?.id ?? null;
  return useCoachFeed({
    id,
    moves: state?.moves ?? NO_MOVES,
    active: gradesWanted(state),
    comments: Boolean(state?.coachComments),
    skipExisting: true,
    fetch: (ply, signal, confirm) => api.liveComment(id ?? "", ply, signal, confirm),
    saveComments: async (on) => applyState(await api.setCoachComments(id ?? "", on)),
  });
}

/** The live coach of any graded game (see :type:`CoachSource`). */
export function useCoachFeed(source: CoachSource): LiveCoach {
  const { id, moves, active } = source;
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
  const retries = useRef(new Set<number>());
  const latest = useRef(moves);
  const current = useRef(source);
  const shownFor = useRef(id);

  current.current = source;
  latest.current = moves;
  const enabled = Boolean(active && (override ?? source.comments));
  // While the switch is saving, the server may still answer with the old setting: ask for text only after.
  const full = enabled && !toggling;

  const stop = () => {
    inflight.current?.abort();
    inflight.current = null;
    setThinking(null);
  };

  // Another game: nothing said about the previous one carries over.
  useEffect(() => {
    if (shownFor.current === id) return;
    shownFor.current = id;
    handled.current = null;
    stop();
    confirming.current.forEach((controller) => controller.abort());
    confirming.current.clear();
    retries.current.forEach((timer) => window.clearTimeout(timer));
    retries.current.clear();
    setComments([]);
    setError(null);
    setOpened({ line: "", ...HIDDEN });
  }, [id]);

  // A quick grade is an estimate: the review's own search confirms it in the background and the answer replaces it
  // in place. Its values are saved with the game and the review reuses them, so the confirmed grade is the review's.
  // A confirmation that fails (or is not saved) keeps the estimate, never final, and is asked once more later.
  const confirm = (target: CoachedMove, retry = true) => {
    const controller = new AbortController();
    const owner = shownFor.current;
    confirming.current.add(controller);
    const settle = (next: LiveComment | null) =>
      setComments((list) =>
        list.map((c) => (c.ply === target.ply && c.uci === target.uci && c.line === target.line ? { ...c, comment: afterConfirm(c.comment, next) } : c)),
      );
    const again = () => {
      if (!retry) return;
      const timer = window.setTimeout(() => {
        retries.current.delete(timer);
        if (shownFor.current === owner && stillPlayed(latest.current, target)) confirm(target, false);
      }, RETRY_MS);
      retries.current.add(timer);
    };
    current.current
      .fetch(target.ply, controller.signal, true)
      .then((comment) => {
        if (controller.signal.aborted || (comment.uci && comment.uci !== target.uci)) return;
        if (!stillPlayed(latest.current, target)) return;
        settle(comment);
        if (comment.final === false || comment.unconfirmed) again();
      })
      .catch(() => {
        if (controller.signal.aborted || !stillPlayed(latest.current, target)) return;
        settle(null);
        again();
      })
      .finally(() => confirming.current.delete(controller));
  };

  useEffect(() => {
    if (!id || !active) return;
    // A move that was already on the board when the page opened is not news.
    if (handled.current === null) {
      const ply = source.skipExisting ? latestHumanPly(moves) : -1;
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
    current.current
      .fetch(target.ply, controller.signal, false)
      .then((comment) => {
        if (controller.signal.aborted || (comment.uci && comment.uci !== target.uci)) return;
        if (!stillPlayed(latest.current, target)) return;
        setComments((list) => [{ ...target, comment }, ...list.filter((c) => c.ply !== target.ply)].slice(0, KEEP));
        if (comment.cls && comment.final === false) confirm(target);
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
    // ``source`` is read through a ref: only the game, its moves and the switch decide what to ask.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, moves, active, full]);

  // A takeback can remove the move being graded: stop waiting for it.
  useEffect(() => {
    if (thinking && !stillPlayed(moves, thinking)) stop();
  }, [moves, thinking]);

  useEffect(
    () => () => {
      inflight.current?.abort();
      confirming.current.forEach((controller) => controller.abort());
      retries.current.forEach((timer) => window.clearTimeout(timer));
    },
    [],
  );

  const setEnabled = useCallback(
    (on: boolean) => {
      if (!id) return;
      setOverride(on);
      setToggling(true);
      setError(null);
      current.current
        .saveComments(on)
        .then(() => setOverride(null))
        .catch(() => {
          setOverride(null);
          setError(t("live.toggleError"));
        })
        .finally(() => setToggling(false));
    },
    [id],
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
