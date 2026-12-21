import { useEffect, useRef, useState } from "react";
import type { Color, MoveClass } from "../api/types";
import { t } from "../i18n";
import { percent } from "./evalFormat";
import { areaPath, graphPoints, linePath, plyForX, sliderKey, xForPly, yForValue } from "./graph";

export interface GraphMarker {
  ply: number;
  cls: MoveClass;
}

interface EvalGraphProps {
  /** White's expected points per position (0 = start). */
  values: number[];
  markers: GraphMarker[];
  current: number;
  onSeek: (ply: number) => void;
  player: Color;
  move: string;
  /** White's live share at the game cursor. Null while unknown, omitted on the main line. */
  branch?: number | null;
}

const PAD = 4;

/**
 * The game's story printed on card stock: black ink fills from the top down to White's share,
 * the bare card below it is White's. Tap or drag to jump; arrows, PageUp/Down, Home/End too.
 */
export function EvalGraph({ values, markers, current, onSeek, player, move, branch }: EvalGraphProps) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const dragging = useRef(false);
  const [hover, setHover] = useState<number | null>(null);
  const count = values.length;

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const { w, h } = size;
  const points = w > 0 ? graphPoints(values, w, h, PAD) : [];
  const top = yForValue(1, h, PAD);
  const mid = yForValue(0.5, h, PAD);
  const x = (ply: number) => xForPly(ply, count, w);

  const seekAt = (clientX: number) => {
    const el = box.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    onSeek(plyForX(clientX - rect.left, count, rect.width));
  };

  const plyAt = (clientX: number) => {
    const rect = box.current?.getBoundingClientRect();
    return rect ? plyForX(clientX - rect.left, count, rect.width) : null;
  };

  const max = Math.max(0, count - 1);
  const cursorX = x(current);
  const previousX = current > 0 ? x(current - 1) : cursorX;
  const detached = branch !== undefined;
  const share = detached ? branch : values[current];
  const description = share == null ? t("eval.none") : t(detached ? "eval.graphBranch" : "eval.graphValue", {
    move, p: percent(player === "white" ? share : 1 - share),
  });

  return (
    <div
      ref={box}
      className={`graph${detached ? " graph--detached" : ""}`}
      role="slider"
      tabIndex={0}
      aria-label={t("eval.graph")}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={current}
      aria-valuetext={description}
      onKeyDown={(event) => {
        const next = sliderKey(event.key, current, count);
        if (next === null) return;
        event.preventDefault();
        if (next !== current) onSeek(next);
      }}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        dragging.current = true;
        event.currentTarget.setPointerCapture(event.pointerId);
        seekAt(event.clientX);
      }}
      onPointerMove={(event) => {
        if (dragging.current) seekAt(event.clientX);
        else if (event.pointerType === "mouse") setHover(plyAt(event.clientX));
      }}
      onPointerUp={(event) => {
        dragging.current = false;
        event.currentTarget.releasePointerCapture?.(event.pointerId);
      }}
      onPointerCancel={() => {
        dragging.current = false;
      }}
      onPointerLeave={() => setHover(null)}
    >
      {w > 0 && points.length > 1 && (
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
          <path className="graph__black" d={areaPath(points, top)} />
          <line className="graph__mid" x1={0} x2={w} y1={mid} y2={mid} />
          <rect className="graph__span" x={previousX} y={0} width={Math.max(0, cursorX - previousX)} height={h} />
          <path className="graph__curve" d={linePath(points)} />
          {hover !== null && hover !== current && <line className="graph__ghost" x1={x(hover)} x2={x(hover)} y1={0} y2={h} />}
          <line className="graph__cursor" x1={cursorX} x2={cursorX} y1={0} y2={h} />
          {markers.map((m) => {
            const a = points[m.ply + 1];
            if (!a) return null;
            const active = !detached && m.ply + 1 === current;
            return (
              <circle
                key={m.ply}
                className={`graph__mark graph__mark--${m.cls}${active ? " graph__mark--on" : ""}`}
                cx={a.x}
                cy={a.y}
                r={active ? 5.5 : 4.5}
              />
            );
          })}
          {branch != null && <circle className="graph__branch" cx={cursorX} cy={yForValue(branch, h, PAD)} r={5} />}
        </svg>
      )}
    </div>
  );
}
