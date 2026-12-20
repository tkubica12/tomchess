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
  const placed = useRef(false);
  const place = useRef<(behavior: ScrollBehavior) => void>(() => undefined);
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

  place.current = (behavior) => {
    const list = scroller.current;
    const target =
      list?.querySelector<HTMLElement>("[aria-current='true']") ??
      list?.querySelector<HTMLElement>(".moves__row:last-child button.moves__cell");
    if (!list || !target) return;
    const box = list.getBoundingClientRect();
    if (getComputedStyle(list).display === "flex") {
      // The sideways tape on phones: centre the move; the last one goes to the very end, spacer included.
      const cells = list.querySelectorAll("button.moves__cell");
      if (target === cells[cells.length - 1]) {
        list.scrollTo({ left: list.scrollWidth, behavior });
        return;
      }
      const cell = target.getBoundingClientRect();
      const left = cell.left - box.left + list.scrollLeft - (list.clientWidth - cell.width) / 2;
      list.scrollTo({ left: Math.max(0, left), behavior });
      return;
    }
    // The ruled sheet scrolls by whole lines, so it never opens on a half-cut row.
    const row = target.closest<HTMLElement>(".moves__row");
    if (!row) return;
    const height = row.offsetHeight || 1;
    const index = Math.round((row.getBoundingClientRect().top - box.top + list.scrollTop) / height);
    const lines = Math.max(1, Math.floor(list.clientHeight / height));
    const first = Math.max(0, Math.min(index - Math.floor((lines - 1) / 2), list.children.length - lines));
    list.scrollTo({ top: first * height, behavior });
  };

  useEffect(() => {
    // The first placement is instant, so the sheet never shows a half-finished scroll.
    const behavior: ScrollBehavior = placed.current ? "smooth" : "auto";
    placed.current = true;
    place.current(behavior);
  }, [current, sans.length]);

  const shown = sans.length > 0;
  useEffect(() => {
    const list = scroller.current;
    if (!shown || !list) return;
    // Web fonts arriving late and a turned phone change the cells' widths: place the shown move again, at once.
    let live = true;
    const again = () => {
      if (live) place.current("auto");
    };
    void document.fonts?.ready.then(again);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(again);
    observer?.observe(list);
    return () => {
      live = false;
      observer?.disconnect();
    };
  }, [shown]);

  if (sans.length === 0) {
    return <p className="moves__empty">{t("game.noMoves")}</p>;
  }

  const cell = (index: number | undefined, skipped = false) => {
    // "1. … c5": a game set up with Black to move has no White half-move in its first line.
    if (index === undefined && skipped) {
      return (
        <span className="moves__cell moves__cell--skip" aria-hidden="true">
          …
        </span>
      );
    }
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
      {rows.map((row, i) => (
        <li key={row.number} className="moves__row">
          <span className="moves__no">{row.number}.</span>
          {cell(row.white, i === 0 && startPly % 2 === 1)}
          {cell(row.black)}
        </li>
      ))}
    </ol>
  );
}
