import { useEffect, useRef } from "react";
import { figurine } from "../lib/chess";
import { t } from "../i18n";

interface MoveListProps {
  sans: string[];
  /** Ply number of the first move: 0 for white to move first, 1 when black starts. */
  startPly: number;
  firstMoveNumber: number;
  current: number;
  pendingIndex?: number;
  onSelect: (ply: number) => void;
}

/**
 * The score sheet: one ruled line per full move, figurine notation, the shown ply marked.
 * `current` counts plies played (0 = start position).
 */
export function MoveList({ sans, startPly, firstMoveNumber, current, pendingIndex, onSelect }: MoveListProps) {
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
    if (list && active) {
      list.scrollTo({
        top: Math.max(0, active.offsetTop - list.clientHeight / 2),
        left: Math.max(0, active.offsetLeft - list.clientWidth / 2),
        behavior: "smooth",
      });
    } else if (list) {
      list.scrollTo({ top: list.scrollHeight, left: list.scrollWidth });
    }
  }, [current, sans.length]);

  if (sans.length === 0) {
    return <p className="moves__empty">{t("game.noMoves")}</p>;
  }

  const cell = (index: number | undefined) => {
    if (index === undefined) return <span className="moves__cell moves__cell--blank" />;
    const ply = index + 1;
    return (
      <button
        type="button"
        className={`moves__cell${index === pendingIndex ? " moves__cell--pending" : ""}`}
        aria-current={current === ply ? "true" : undefined}
        onClick={() => onSelect(ply)}
      >
        {figurine(sans[index])}
      </button>
    );
  };

  return (
    <ol className="moves ruled" ref={scroller} aria-label={t("game.moves")}>
      {rows.map((row) => (
        <li key={row.number} className="moves__row">
          <span className="moves__no">{row.number}.</span>
          {cell(row.white)}
          {cell(row.black)}
        </li>
      ))}
    </ol>
  );
}
