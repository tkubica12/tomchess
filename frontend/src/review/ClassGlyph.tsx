import type { MoveClass } from "../api/types";
import { t } from "../i18n";
import { CLASS_ICON, CLASS_MARK, classLabelKey } from "./classes";

/** A move mark in its class ink: "??", "?!", a star, a tick… Decorative unless ``labelled``. */
export function ClassGlyph({ cls, labelled = false }: { cls: MoveClass; labelled?: boolean }) {
  const mark = CLASS_MARK[cls];
  const icon = CLASS_ICON[cls];
  const a11y = labelled ? { role: "img", "aria-label": t(classLabelKey(cls)) } : { "aria-hidden": true as const };
  return (
    <span className={`glyph glyph--${cls}`} {...a11y}>
      {mark ?? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.6} strokeLinecap="round" strokeLinejoin="round" focusable="false">
          {icon &&
            (icon.solid ? <path d={icon.d} fill="currentColor" stroke="none" /> : <path d={icon.d} strokeWidth={icon.weight} />)}
        </svg>
      )}
    </span>
  );
}
