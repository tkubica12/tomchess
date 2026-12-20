import { useEffect, useRef } from "react";
import type { MoveClass } from "../api/types";
import { figurine } from "../lib/chess";
import { t } from "../i18n";
import { ClassGlyph } from "./ClassGlyph";
import { classLabelKey } from "./classes";

interface ReviewMoveListProps {
  sans: string[];
  classes: (MoveClass | null)[];
  /** Ply number of the first move: 0 when White moves first, 1 when Black does. */
  startPly: number;
  firstMoveNumber: number;
  /** Index of the move under discussion (-1 for none). */
  current: number;
  onSelect: (index: number) => void;
}

/** The score sheet with each move's verdict pencilled beside it. */
export function ReviewMoveList({ sans, classes, startPly, firstMoveNumber, current, onSelect }: ReviewMoveListProps) {
  const scroller = useRef<HTMLOListElement>(null);
  const rows: { number: number; white?: number; black?: number }[] = [];
  sans.forEach((_, index) => {
    const ply = index + startPly;
    const number = firstMoveNumber + Math.floor(ply / 2);
    let row = rows[rows.length - 1];
    if (!row || row.number !== number) {
      row = { number };
      rows.push(row);
    }
    if (ply % 2 === 0) row.white = index;
    else row.black = index;
  });

  useEffect(() => {
    const list = scroller.current;
    const active = list?.querySelector<HTMLElement>("[aria-current='true']");
    if (!list || !active || list.scrollHeight <= list.clientHeight) return;
    const top = active.offsetTop; // .rmoves is the offset parent (position: relative)
    if (top < list.scrollTop || top > list.scrollTop + list.clientHeight - active.offsetHeight) {
      list.scrollTo({ top: Math.max(0, top - list.clientHeight / 2) });
    }
  }, [current]);

  if (sans.length === 0) return <p className="moves__empty">{t("review.noMoves")}</p>;

  const cell = (index: number | undefined, skipped = false) => {
    // "1. … c5": a game set up with Black to move has no White half-move in its first line.
    if (index === undefined && skipped) {
      return (
        <span className="rmoves__cell rmoves__cell--skip" aria-hidden="true">
          …
        </span>
      );
    }
    if (index === undefined) return <span className="rmoves__cell rmoves__cell--blank" />;
    const cls = classes[index];
    return (
      <button
        type="button"
        className={`rmoves__cell${cls ? ` rmoves__cell--${cls}` : ""}`}
        aria-current={current === index ? "true" : undefined}
        aria-label={cls ? `${figurine(sans[index])}, ${t(classLabelKey(cls))}` : undefined}
        onClick={() => onSelect(index)}
      >
        <span className="san">{figurine(sans[index])}</span>
        {cls && <ClassGlyph cls={cls} />}
      </button>
    );
  };

  return (
    <ol className="rmoves ruled" ref={scroller} aria-label={t("game.moves")}>
      {rows.map((row, i) => (
        <li key={row.number} className="rmoves__row">
          <span className="rmoves__no">{row.number}.</span>
          {cell(row.white, i === 0 && startPly % 2 === 1)}
          {cell(row.black)}
        </li>
      ))}
    </ol>
  );
}
