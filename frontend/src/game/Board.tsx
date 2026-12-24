import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Chessground } from "chessground";
import type { Api } from "chessground/api";
import type { Config } from "chessground/config";
import type { DrawBrush, DrawBrushes, DrawShape } from "chessground/draw";
import type { Key } from "chessground/types";
import type { Color } from "../api/types";
import { t, tMaybe } from "../i18n";
import { ARROWS, cellOf, startSquare, stepCursor } from "./boardKeys";

/** Arrow inks for review shapes: tuned to read on the slate squares in both themes. */
export const BOARD_BRUSHES: Record<string, DrawBrush> = {
  best: { key: "tb", color: "#1f9d55", opacity: 0.85, lineWidth: 11 },
  /** A hint's circle round the square it names: a bright ring over a dark halo, so it reads on both square colours. */
  hint: { key: "tk", color: "#3d8ef0", opacity: 1, lineWidth: 9 },
  hintHalo: { key: "tkh", color: "#0b1622", opacity: 0.55, lineWidth: 15 },
  line: { key: "tl", color: "#2f6fbf", opacity: 0.8, lineWidth: 11 },
  human: { key: "th", color: "#7b4fc2", opacity: 0.8, lineWidth: 11 },
  played: { key: "tp", color: "#3a4655", opacity: 0.7, lineWidth: 10 },
  brilliant: { key: "c1", color: "#0e8f9e", opacity: 0.9, lineWidth: 11 },
  great: { key: "c2", color: "#2f6fbf", opacity: 0.9, lineWidth: 11 },
  inaccuracy: { key: "c3", color: "#d79a00", opacity: 0.9, lineWidth: 11 },
  mistake: { key: "c4", color: "#e0661b", opacity: 0.9, lineWidth: 11 },
  blunder: { key: "c5", color: "#d33a2c", opacity: 0.92, lineWidth: 11 },
  miss: { key: "c6", color: "#b23c7e", opacity: 0.9, lineWidth: 11 },
  more: { key: "c7", color: "#7d44c9", opacity: 0.9, lineWidth: 11 },
};

const reducedMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

export interface BoardProps {
  fen: string;
  orientation: Color;
  turnColor: Color;
  /** Side the player may move ("both" on an analysis board); undefined for a view-only board. */
  movableColor?: Color | "both";
  dests?: Map<Key, Key[]>;
  lastMove?: [Key, Key];
  check?: boolean;
  premove?: boolean;
  onMove?: (orig: Key, dest: Key) => void;
  /** Changing this forces the board back to the given props (e.g. a cancelled promotion). */
  syncKey?: number;
  mini?: boolean;
  label?: string;
  /** Engine arrows and marks drawn over the board (brush names from BOARD_BRUSHES). */
  shapes?: DrawShape[];
  /**
   * Whether a touch anywhere on a movable board is kept from scrolling the page (default). Off, only touching a piece
   * (or a selected one's target) plays; a swipe over empty squares still scrolls, for a board read more than played.
   */
  blockTouchScroll?: boolean;
}

export function Board(props: BoardProps) {
  const element = useRef<HTMLDivElement>(null);
  const api = useRef<Api | null>(null);
  const onMove = useRef(props.onMove);
  onMove.current = props.onMove;
  /**
   * Chessground binds pointer listeners only while interactive: document listeners when the instance
   * is created, board listeners on every full redraw. A board that starts view-only is therefore
   * rebuilt when it first becomes movable, and redrawn if it was redrawn while view-only.
   */
  const wasInteractive = useRef(false);
  const documentBound = useRef(false);
  const boardBound = useRef(false);
  /** Keyboard play (UI-6): one tab stop, arrows move a cursor, Enter or Space picks up and puts down a piece. */
  const keyboard = Boolean(props.onMove) && !props.mini;
  const hintId = useId();
  const [cursor, setCursor] = useState<Key | null>(null);
  const [said, setSaid] = useState("");

  const config = (): Config => {
    const interactive = Boolean(props.movableColor) && !props.mini;
    return {
      fen: props.fen,
      orientation: props.orientation,
      turnColor: props.turnColor,
      lastMove: props.lastMove,
      check: props.check ? props.turnColor : false,
      viewOnly: !interactive,
      coordinates: !props.mini,
      animation: { enabled: !props.mini && !reducedMotion(), duration: 180 },
      highlight: { lastMove: true, check: true },
      movable: {
        free: false,
        color: interactive ? props.movableColor : undefined,
        dests: props.turnColor === props.movableColor || props.movableColor === "both" ? props.dests ?? new Map() : new Map(),
        showDests: true,
        events: { after: (orig, dest) => onMove.current?.(orig, dest) },
      },
      premovable: { enabled: interactive && Boolean(props.premove), showDests: true, castle: true },
      draggable: { enabled: interactive, showGhost: true, distance: 3 },
      selectable: { enabled: interactive },
      drawable: { enabled: !props.mini, visible: true, brushes: BOARD_BRUSHES as DrawBrushes, autoShapes: props.shapes ?? [] },
      blockTouchScroll: interactive && (props.blockTouchScroll ?? true),
    };
  };

  const create = (initial: Config) => {
    if (!element.current) return;
    api.current?.destroy();
    wasInteractive.current = documentBound.current = boardBound.current = !initial.viewOnly;
    api.current = Chessground(element.current, initial);
  };

  useEffect(() => {
    if (!element.current) return;
    create(config());
    // Redraw on the next frame: redrawing inside the observer callback can resize the board again.
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        api.current?.redrawAll();
        boardBound.current = wasInteractive.current;
      });
    });
    observer.observe(element.current);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      api.current?.destroy();
      api.current = null;
    };
    // Created on mount; later prop changes go through set() or the rebuild above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const shapesKey = JSON.stringify(props.shapes ?? []);

  useEffect(() => {
    if (!api.current) return;
    const next = config();
    const interactive = !next.viewOnly;
    if (interactive && !documentBound.current) {
      create(next);
    } else {
      api.current.set(next);
      wasInteractive.current = interactive;
      if (interactive && !boardBound.current) {
        api.current.redrawAll();
        boardBound.current = true;
      }
    }
    const cg = api.current;
    if (cg && props.premove && props.movableColor && props.turnColor === props.movableColor) {
      cg.playPremove();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.fen, props.orientation, props.turnColor, props.movableColor, props.dests, props.lastMove?.[0], props.lastMove?.[1], props.check, props.premove, props.syncKey, shapesKey]);

  useEffect(() => {
    if (!props.movableColor) api.current?.cancelPremove();
  }, [props.movableColor]);

  const describe = (key: Key): string => {
    const cg = api.current;
    const piece = cg?.state.pieces.get(key);
    const what = piece ? tMaybe(`board.piece.${piece.color}.${piece.role}`, piece.role) : t("board.empty");
    return cg?.state.selected === key ? `${key}, ${what}, ${t("board.picked")}` : `${key}, ${what}`;
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const cg = api.current;
    if (!keyboard || !cg || event.target !== event.currentTarget || event.altKey || event.ctrlKey || event.metaKey) return;
    const at = cursor ?? startSquare(props.orientation);
    const step = ARROWS[event.key];
    if (step) {
      const next = cursor ? stepCursor(at, step, props.orientation) : at;
      setCursor(next);
      setSaid(describe(next));
    } else if (event.key === "Enter" || event.key === " ") {
      setCursor(at);
      if (cg.state.selected === at) cg.selectSquare(null);
      else cg.selectSquare(at, true);
      setSaid(describe(at));
    } else if (event.key === "Escape" && cg.state.selected) {
      cg.selectSquare(null);
      setSaid(describe(at));
    } else {
      return;
    }
    // The board keeps its arrows: screens use them for the move history only outside the board.
    event.preventDefault();
    event.stopPropagation();
  };

  const cell = keyboard && cursor ? cellOf(cursor, props.orientation) : null;

  return (
    <div
      className={props.mini ? "board board--mini" : "board"}
      role={props.mini ? "img" : "group"}
      aria-label={props.label}
      tabIndex={keyboard ? 0 : undefined}
      aria-describedby={keyboard ? hintId : undefined}
      onKeyDown={keyboard ? onKeyDown : undefined}
    >
      <div ref={element} />
      {cell && (
        <span
          className="board__cursor"
          aria-hidden="true"
          style={{ left: `${cell.col * 12.5}%`, top: `${cell.row * 12.5}%` }}
        />
      )}
      {keyboard && (
        <>
          <span id={hintId} className="sr-only">
            {t("board.keys")}
          </span>
          <span className="sr-only" aria-live="polite">
            {said}
          </span>
        </>
      )}
    </div>
  );
}
