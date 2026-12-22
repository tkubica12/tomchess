import { Fragment, type ReactNode } from "react";
import type { CoachText, Variant } from "../api/types";
import { IconBoard } from "../app/icons";
import { figurine } from "../lib/chess";
import { parseCoachText, splitMoveNumber } from "../lib/coachText";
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

/** A translated sentence with several moves ({move}, {after}…), each set as a figurine. */
export function tMoves(key: MessageKey, moves: Record<string, string>): ReactNode {
  const names = Object.keys(moves);
  const parts = t(key, Object.fromEntries(names.map((name, i) => [name, `${SLOT}${i}${SLOT}`]))).split(
    new RegExp(`${SLOT}(\\d+)${SLOT}`),
  );
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 0 ? (
          <Fragment key={i}>{part}</Fragment>
        ) : (
          <span key={i} className="san">
            {moves[names[Number(part)]]}
          </span>
        ),
      )}
    </>
  );
}

/** "2… e6 3. d5" with figurines, each number glued to its move. */
export function numberedFigurines(line: string): string {
  return line.replace(/(\d+(?:\.|…))\s+(\S+)/g, (_m, number: string, san: string) => `${number}\u00a0${figurine(san)}`);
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

/** A paragraph of coach prose: moves as figurine chips, each move number kept on the same line as its chip. */
function ProseText({ text }: { text: string }) {
  const segments = parseCoachText(text);
  return (
    <>
      {segments.map((segment, j) => {
        const next = segments[j + 1];
        if (segment.kind === "text") {
          return <Fragment key={j}>{next?.kind === "move" ? splitMoveNumber(segment.text)[0] : segment.text}</Fragment>;
        }
        const previous = segments[j - 1];
        const number = previous?.kind === "text" ? splitMoveNumber(previous.text)[1] : "";
        const glued = next?.kind === "text" && /^[.,;:!?…)“”"]/u.test(next.text);
        const chip = <span className={glued ? "san san--chip san--glued" : "san san--chip"}>{segment.san}</span>;
        return number ? (
          <span key={j} className="prose__numbered">
            {number}
            {chip}
          </span>
        ) : (
          <Fragment key={j}>{chip}</Fragment>
        );
      })}
    </>
  );
}

/** Coach prose with moves set as figurine chips and verified lines that step on the board. */
export function CoachProse({ text, onShow, activeId, lesson, onShowMove, activePly }: {
  text: CoachText;
  onShow?: (variant: Variant) => void;
  activeId?: string | null;
  lesson?: boolean;
  /** Takes the review to a move a paragraph is about (``text.anchors``). */
  onShowMove?: (ply: number) => void;
  /** The game move the board shows (0-based, as in ``text.anchors``); null when it shows no game move. */
  activePly?: number | null;
}) {
  const paragraphs = text.text.split(/\n\s*\n/).filter((p) => p.trim());
  const anchorOf = (i: number) => (onShowMove ? text.anchors?.find((a) => a.paragraph === i) : undefined);
  return (
    <div className="prose">
      {paragraphs.map((paragraph, i) => {
        const anchor = anchorOf(i);
        return (
          <Fragment key={i}>
            <p>
              {lesson && i === 1 && <strong>{t("coach.nextTime")} </strong>}
              <ProseText text={paragraph} />
            </p>
            {anchor && onShowMove && (
              <button
                type="button"
                className="prose__anchor"
                aria-pressed={activePly === anchor.ply}
                onClick={() => onShowMove(anchor.ply)}
              >
                <span className="prose__anchor-label">
                  <IconBoard />
                  <span>{t("review.showOnBoard")}</span>
                </span>
              </button>
            )}
          </Fragment>
        );
      })}
      {onShow && text.variants.length > 0 && (
        <details className="prose__more">
          <summary>{t("branch.playLines")}</summary>
          <CoachLines variants={text.variants} onShow={onShow} activeId={activeId} />
        </details>
      )}
    </div>
  );
}

export function CoachLines({ variants, onShow, activeId }: {
  variants: Variant[];
  onShow: (variant: Variant) => void;
  activeId?: string | null;
}) {
  return (
    <ul className="prose__lines" aria-label={t("coach.lines")}>
      {variants.map((variant) => (
        <li key={variant.id}>
          <VariantLine variant={variant} />
          <button type="button" className="btn btn--quiet prose__show" aria-pressed={activeId === variant.id} onClick={() => onShow(variant)}>
            {t("branch.show")}
          </button>
        </li>
      ))}
    </ul>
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
