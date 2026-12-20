import { sparkPoints } from "./profileModel";

interface SparkProps {
  values: number[];
  label: string;
  width?: number;
  height?: number;
  range?: [number, number];
  /** Per-point class names (e.g. the game source); the last point is always marked. */
  marks?: (string | null)[];
  className?: string;
}

/** A small line chart with its meaning spelled out for screen readers. */
export function Spark({ values, label, width = 240, height = 56, range, marks, className }: SparkProps) {
  const points = sparkPoints(values, width, height, 5, range);
  if (points.length === 0) return null;
  const line = points.map(([x, y]) => `${x},${y}`).join(" ");
  const last = points[points.length - 1];
  return (
    <svg className={className ? `spark ${className}` : "spark"} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
      {points.length > 1 && <polyline className="spark__line" points={line} vectorEffect="non-scaling-stroke" />}
      {marks?.map((mark, i) =>
        mark && i !== points.length - 1 ? <circle key={i} className={`spark__dot ${mark}`} cx={points[i][0]} cy={points[i][1]} r={2.6} vectorEffect="non-scaling-stroke" /> : null,
      )}
      <circle className={`spark__end ${marks?.[points.length - 1] ?? ""}`} cx={last[0]} cy={last[1]} r={4} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** A horizontal share bar; null draws an empty, hatched track ("too few examples"). */
export function ShareBar({ value, max = 1, tone }: { value: number | null; max?: number; tone?: "bad" | "calm" }) {
  const width = value === null ? 0 : Math.max(3, Math.min(100, (value / (max || 1)) * 100));
  return (
    <span className={`share${value === null ? " share--thin" : ""}${tone ? ` share--${tone}` : ""}`} aria-hidden="true">
      <span className="share__fill" style={{ width: `${width}%` }} />
    </span>
  );
}
