import type { ReactElement } from "react";
import type { MoveClass } from "../api/types";
import { t } from "../i18n";
import { CLASS_MARK, classLabelKey } from "./classes";

const ICONS: Partial<Record<MoveClass, ReactElement>> = {
  best: <path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" fill="currentColor" stroke="none" />,
  excellent: <path d="M2.5 12.5l4 4 8-9M10.5 16.5l1.5 1 9-10" />,
  good: <path d="M5 12.5l4.5 4.5L19 7" />,
  book: <path d="M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zm0 0v13" />,
  miss: <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" strokeWidth={3.2} />,
};

/** A move mark in its class ink: "??", "?!", a star, a tick… Decorative unless ``labelled``. */
export function ClassGlyph({ cls, labelled = false }: { cls: MoveClass; labelled?: boolean }) {
  const mark = CLASS_MARK[cls];
  const a11y = labelled ? { role: "img", "aria-label": t(classLabelKey(cls)) } : { "aria-hidden": true as const };
  return (
    <span className={`glyph glyph--${cls}`} {...a11y}>
      {mark ?? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.6} strokeLinecap="round" strokeLinejoin="round" focusable="false">
          {ICONS[cls]}
        </svg>
      )}
    </span>
  );
}
