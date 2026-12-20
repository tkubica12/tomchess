import { Fragment, type ReactNode } from "react";
import type { CoachText, Variant } from "../api/types";
import { figurine } from "../lib/chess";
import { parseCoachText } from "../lib/coachText";
import { t, type MessageKey } from "../i18n";
import { numberedLine } from "./branch";
import { variantLabel } from "../i18n/labels";

const SLOT = "\u0001";

/** A translated sentence with its {move} set as a figurine, in the same face as every other move. */
export function tMove(key: MessageKey, move: string, params?: Record<string, string | number>): ReactNode {
  const [before, after = ""] = t(key, { ...params, move: SLOT }).split(SLOT);
  return (
    <>
      {before}
      <span className="san">{move}</span>
      {after}
    </>
  );
}

/** Short server text such as a line label ("Mat po Dh5") with its moves set as figurines. */
function MovesInText({ text }: { text: string }) {
  return (
    <>
      {parseCoachText(text).map((segment, i) =>
        segment.kind === "text" ? (
          <Fragment key={i}>{segment.text}</Fragment>
        ) : (
          <span key={i} className="san">
            {segment.san}
          </span>
        ),
      )}
    </>
  );
}

/** Coach prose with moves set as figurine chips and verified lines that step on the board. */
export function CoachProse({ text, onShow, activeId }: { text: CoachText; onShow?: (variant: Variant) => void; activeId?: string | null }) {
  const paragraphs = text.text.split(/\n\s*\n/).filter((p) => p.trim());
  return (
    <div className="prose">
      {paragraphs.map((paragraph, i) => (
        <p key={i}>
          {parseCoachText(paragraph).map((segment, j, all) => {
            if (segment.kind === "text") return <Fragment key={j}>{segment.text}</Fragment>;
            const next = all[j + 1];
            const glued = next?.kind === "text" && /^[.,;:!?…)“”"]/u.test(next.text);
            return (
              <span key={j} className={glued ? "san san--chip san--glued" : "san san--chip"}>
                {segment.san}
              </span>
            );
          })}
        </p>
      ))}
      {onShow && text.variants.length > 0 && (
        <ul className="prose__lines" aria-label={t("coach.lines")}>
          {text.variants.map((variant) => (
            <li key={variant.id}>
              <VariantLine variant={variant} />
              <button
                type="button"
                className="btn btn--quiet prose__show"
                aria-pressed={activeId === variant.id}
                onClick={() => onShow(variant)}
              >
                {t("branch.show")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A compact numbered line: "12. ♘f3 e5 13. ♗c4"; `current` marks how many of its moves are on the board. */
export function VariantLine({ variant, max = 6, current }: { variant: Variant; max?: number; current?: number }) {
  const items = numberedLine(variant.fen, variant.moves.slice(0, max), variant.san.slice(0, max));
  const cut = variant.san.length > max;
  return (
    <span className="vline">
      {variant.label && (
        <span className="vline__label">
          <MovesInText text={variantLabel(variant)} />
        </span>
      )}
      <span className="vline__moves">
        {items.map((item, i) => (
          <span key={i} className={current !== undefined && i === current - 1 ? "vline__move is-current" : "vline__move"}>
            {item.prefix && <span className="vline__no">{item.prefix}</span>}
            <span className="san">{figurine(item.san)}</span>
            {/* Glued to the last move, so the ellipsis never wraps onto a line of its own. */}
            {cut && i === items.length - 1 && <span className="vline__more">{"\u00a0…"}</span>}
          </span>
        ))}
      </span>
    </span>
  );
}
