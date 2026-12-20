/** Geometry for the evaluation graph: x is the ply, y is White's expected points (1 at the top). */

export interface Point {
  x: number;
  y: number;
}

export function xForPly(ply: number, count: number, width: number): number {
  if (count <= 1) return width / 2;
  return (Math.min(Math.max(ply, 0), count - 1) / (count - 1)) * width;
}

export function yForValue(value: number, height: number, pad = 0): number {
  const v = Math.min(1, Math.max(0, value));
  return pad + (1 - v) * (height - 2 * pad);
}

/** Nearest ply under a horizontal position (clamped to the graph). */
export function plyForX(x: number, count: number, width: number): number {
  if (count <= 1 || width <= 0) return 0;
  const ratio = Math.min(1, Math.max(0, x / width));
  return Math.round(ratio * (count - 1));
}

export function graphPoints(values: number[], width: number, height: number, pad = 0): Point[] {
  return values.map((v, i) => ({ x: xForPly(i, values.length, width), y: yForValue(v, height, pad) }));
}

const r = (n: number) => Math.round(n * 100) / 100;

export function linePath(points: Point[]): string {
  return points.map((p, i) => `${i ? "L" : "M"}${r(p.x)} ${r(p.y)}`).join(" ");
}

/** Closed area between the curve and a horizontal baseline (the 50 % line). */
export function areaPath(points: Point[], baseline: number): string {
  if (points.length === 0) return "";
  const first = points[0];
  const last = points[points.length - 1];
  return `M${r(first.x)} ${r(baseline)} ${points.map((p) => `L${r(p.x)} ${r(p.y)}`).join(" ")} L${r(last.x)} ${r(baseline)} Z`;
}

/** Keyboard step for the graph slider: arrows move one ply, PageUp/PageDown ten. */
export function sliderKey(key: string, ply: number, count: number): number | null {
  const max = Math.max(0, count - 1);
  const clamp = (n: number) => Math.min(max, Math.max(0, n));
  switch (key) {
    case "ArrowLeft":
    case "ArrowDown":
      return clamp(ply - 1);
    case "ArrowRight":
    case "ArrowUp":
      return clamp(ply + 1);
    case "PageDown":
      return clamp(ply - 10);
    case "PageUp":
      return clamp(ply + 10);
    case "Home":
      return 0;
    case "End":
      return max;
    default:
      return null;
  }
}
