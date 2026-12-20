import { useEffect, useRef } from "react";
import { Chessground } from "chessground";
import type { Api } from "chessground/api";
import type { Config } from "chessground/config";
import type { Key } from "chessground/types";
import type { Color } from "../api/types";

export interface BoardProps {
  fen: string;
  orientation: Color;
  turnColor: Color;
  /** Side the player may move; undefined for a view-only board. */
  movableColor?: Color;
  dests?: Map<Key, Key[]>;
  lastMove?: [Key, Key];
  check?: boolean;
  premove?: boolean;
  onMove?: (orig: Key, dest: Key) => void;
  /** Changing this forces the board back to the given props (e.g. a cancelled promotion). */
  syncKey?: number;
  mini?: boolean;
  label?: string;
}

export function Board(props: BoardProps) {
  const element = useRef<HTMLDivElement>(null);
  const api = useRef<Api | null>(null);
  const onMove = useRef(props.onMove);
  onMove.current = props.onMove;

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
      animation: { enabled: !props.mini, duration: 180 },
      highlight: { lastMove: true, check: true },
      movable: {
        free: false,
        color: interactive ? props.movableColor : undefined,
        dests: props.turnColor === props.movableColor ? props.dests ?? new Map() : new Map(),
        showDests: true,
        events: { after: (orig, dest) => onMove.current?.(orig, dest) },
      },
      premovable: { enabled: interactive && Boolean(props.premove), showDests: true, castle: true },
      draggable: { enabled: interactive, showGhost: true, distance: 3 },
      selectable: { enabled: interactive },
      drawable: { enabled: !props.mini, visible: true },
      blockTouchScroll: interactive,
    };
  };

  useEffect(() => {
    if (!element.current) return;
    api.current = Chessground(element.current, config());
    const observer = new ResizeObserver(() => api.current?.redrawAll());
    observer.observe(element.current);
    return () => {
      observer.disconnect();
      api.current?.destroy();
      api.current = null;
    };
    // Created once; later prop changes go through set().
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const cg = api.current;
    if (!cg) return;
    cg.set(config());
    if (props.premove && props.movableColor && props.turnColor === props.movableColor) {
      cg.playPremove();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.fen, props.orientation, props.turnColor, props.movableColor, props.dests, props.lastMove?.[0], props.lastMove?.[1], props.check, props.premove, props.syncKey]);

  useEffect(() => {
    if (!props.movableColor) api.current?.cancelPremove();
  }, [props.movableColor]);

  return (
    <div className={props.mini ? "board board--mini" : "board"} role={props.mini ? "img" : "group"} aria-label={props.label}>
      <div ref={element} />
    </div>
  );
}
