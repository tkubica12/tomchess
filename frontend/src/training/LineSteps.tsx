import type { Variant } from "../api/types";
import { IconFirst, IconNext, IconPrev } from "../app/icons";
import { VariantLine } from "../review/CoachProse";
import { t } from "../i18n";

/** A line written out with buttons to play it on the board move by move. */
export function LineSteps({ variant, index, onStep, max = 10 }: { variant: Variant; index: number; onStep: (index: number) => void; max?: number }) {
  const total = variant.moves.length;
  return (
    <div className="rv-branches__line train-line">
      <VariantLine variant={variant} max={max} current={index} />
      <div className="rv-branches__foot">
        <span className="rv-branches__step" aria-live="polite">
          {t("line.step", { i: index, n: total })}
        </span>
        <span className="train-line__nav">
          <button type="button" className="btn btn--quiet btn--icon" aria-label={t("line.start")} disabled={index === 0} onClick={() => onStep(0)}>
            <IconFirst />
          </button>
          <button type="button" className="btn btn--quiet btn--icon" aria-label={t("line.prev")} disabled={index === 0} onClick={() => onStep(index - 1)}>
            <IconPrev />
          </button>
          <button
            type="button"
            className="btn btn--quiet btn--icon"
            aria-label={t("line.next")}
            disabled={index >= total}
            onClick={() => onStep(index + 1)}
          >
            <IconNext />
          </button>
        </span>
      </div>
    </div>
  );
}
