import type { Analysis, CoachText, MoveRecord, Variant } from "../api/types";
import { IconRetry } from "../app/icons";
import { figurine } from "../lib/chess";
import { t } from "../i18n";
import { CoachProse, VariantLine, tMove } from "./CoachProse";
import { Dots } from "./SummaryCard";
import { BAD, capitalize, classLabelKey, reasonKey } from "./classes";
import { percent } from "./evalFormat";
import { movePrefix } from "./branch";
import type { BranchKind, CoachEntry } from "./model";

interface MoveCardProps {
  analysis: Analysis | null;
  moves: MoveRecord[];
  fens: string[];
  /** Index of the move under discussion. */
  index: number;
  /** Side line currently stepped on the board, when it belongs to this move. */
  activeBranch: BranchKind | null;
  activeVariantId: string | null;
  branchStep: { index: number; total: number } | null;
  coach: CoachEntry | undefined;
  onBranch: (kind: BranchKind, variant: Variant) => void;
  onBack: () => void;
  onExplain: (more: boolean) => void;
  onShowCoachLine: (variant: Variant) => void;
  onTry: () => void;
}

const BRANCHES: BranchKind[] = ["mine", "better", "human", "refutation"];

/** The card for the decision on the board: verdict, reasons, the lines around it and the coach. */
export function MoveCard(props: MoveCardProps) {
  const { analysis, moves, fens, index } = props;
  const record = moves[index];
  const a = analysis?.moves[index];
  const by = a?.by ?? record?.by ?? "human";
  const mine = by === "human";
  const san = figurine(a?.san ?? record?.san ?? "");
  const number = fens[index] ? movePrefix(fens[index]) : "";

  if (!record) {
    return (
      <section className="card rv-card rv-move" aria-labelledby="rv-move-title">
        <div className="card__head">
          <h2 id="rv-move-title" className="card__title">
            {t("review.start")}
          </h2>
        </div>
        <p className="rv-move__note">{t("review.noMoves")}</p>
      </section>
    );
  }

  // The stamp already says "best"; a chip or a line repeating it is noise.
  const topGrade = a ? a.cls === "best" || a.cls === "great" || a.cls === "brilliant" : false;
  const reasons = (a?.reasons ?? [])
    .map(reasonKey)
    .filter((k): k is NonNullable<typeof k> => k !== null && !(topGrade && k === "why.best_move"));
  const coachOn = analysis && analysis.coach.status !== "disabled";
  const moment: CoachText | undefined = analysis?.coach.moments?.[String(index)];
  const short = moment ?? props.coach?.short;
  const more = props.coach?.more;
  const loading = props.coach?.loading;
  const variantOf = (kind: BranchKind): Variant | null => (a ? a[kind] : null);
  const humanTop = mine ? analysis?.positions[index]?.human?.[0] : undefined;

  return (
    <section className={`card rv-card rv-move${a ? ` rv-move--${a.cls}` : ""}`} aria-labelledby="rv-move-title" aria-live="polite">
      <span className="card__tab rv-tab">{t("review.moveTab", { n: number.replace(/\.$/, "") })}</span>
      <div className="card__head rv-move__head">
        <h2 id="rv-move-title" className="card__title rv-move__title">
          <span>{mine ? t("review.yourMove") : t("review.theirMove")}</span> <span className="san san--title">{san}</span>
        </h2>
        {a && <span className={`stamp rv-stamp rv-stamp--${a.cls}`}>{capitalize(t(classLabelKey(a.cls)))}</span>}
      </div>

      {coachOn && (short || more || loading || props.coach?.error) && (
        <div className="rv-move__coach">
          {(short || more) && <h3 className="rv-coach__title">{t("review.coach")}</h3>}
          {short && (
            <div className="rv-said">
              <CoachProse text={short} onShow={props.onShowCoachLine} activeId={props.activeVariantId} />
            </div>
          )}
          {more && (
            <div className="rv-said rv-said--more">
              <CoachProse text={more} onShow={props.onShowCoachLine} activeId={props.activeVariantId} />
            </div>
          )}
          {loading && (
            <p className="rv-wait" role="status">
              <Dots />
              {t("coach.thinking")}
            </p>
          )}
          {props.coach?.error && !loading && (
            <p className="rv-move__error" role="alert">
              {props.coach.error}
            </p>
          )}
        </div>
      )}

      {a && (
        <div className="rv-move__facts">
          {(reasons.length > 0 || a.missedMate) && (
            <ul className="rv-chips" aria-label={t("branch.label")}>
              {a.missedMate ? <li className="rv-chip rv-chip--alert">{t("why.mateIn", { n: a.missedMate })}</li> : null}
              {reasons
                .filter((key) => !(a.missedMate && key === "why.missed_mate"))
                .map((key) => (
                  <li key={key} className="rv-chip">
                    {t(key)}
                  </li>
                ))}
            </ul>
          )}
          {/* After mate the odds say nothing ("100 % → 100 %"); one sentence says why the game is over. */}
          {san.endsWith("#") ? (
            <p className="rv-move__chance">{mine ? t("review.mateYou") : t("review.mateThem")}</p>
          ) : (
            <p className="rv-move__chance">
              <span className="rv-move__chance-label">{mine ? t("review.chanceYou") : t("review.chanceThem")}</span>{" "}
              <span className="rv-move__chance-values">
                {percent(a.epBefore)} <span aria-hidden="true">→</span>
                <span className="sr-only">,</span> <strong className={a.epAfter < a.epBefore - 0.02 ? "is-down" : ""}>{percent(a.epAfter)}</strong>
              </span>
            </p>
          )}
          {a.best && a.best.uci !== a.uci ? (
            <p className="rv-move__best">
              {t("review.bestWas")}{" "}
              {a.better ? (
                <button type="button" className="san san--chip san--best" onClick={() => props.onBranch("better", a.better as Variant)}>
                  {figurine(a.best.san)}
                </button>
              ) : (
                <span className="san san--chip san--best">{figurine(a.best.san)}</span>
              )}
            </p>
          ) : a.cls === "great" || a.cls === "brilliant" ? (
            <p className="rv-move__best">{t("review.wasBest")}</p>
          ) : null}
          {mine &&
            (a.human ? (
              <p className="rv-move__human">{tMove("branch.humanHint", figurine(a.human.san[0] ?? ""))}</p>
            ) : humanTop ? (
              <p className="rv-move__human">
                {humanTop.uci === a.uci
                  ? t("branch.humanSame")
                  : tMove("branch.humanTop", figurine(humanTop.san), { p: percent(humanTop.p) })}
              </p>
            ) : null)}
        </div>
      )}

      {a && (
        <div className="rv-branches">
          <div className="rv-branches__tabs" role="group" aria-label={t("branch.label")}>
            {BRANCHES.map((kind) => {
              const variant = variantOf(kind);
              if (!variant || variant.moves.length === 0) return null;
              const label = kind === "refutation" && !mine ? t("branch.punish") : t(`branch.${kind}`);
              return (
                <button
                  key={kind}
                  type="button"
                  className={`rv-branch rv-branch--${kind}`}
                  aria-pressed={props.activeBranch === kind}
                  onClick={() => (props.activeBranch === kind ? props.onBack() : props.onBranch(kind, variant))}
                >
                  <i className="rv-branch__key" aria-hidden="true" />
                  {label}
                </button>
              );
            })}
          </div>
          {props.activeBranch && variantOf(props.activeBranch) && (
            <div className="rv-branches__line">
              <VariantLine variant={variantOf(props.activeBranch) as Variant} max={10} current={props.branchStep?.index} />
              <div className="rv-branches__foot">
                {props.branchStep && (
                  <span className="rv-branches__step">{t("branch.step", { i: props.branchStep.index, n: props.branchStep.total })}</span>
                )}
                <button type="button" className="btn btn--quiet rv-back" onClick={props.onBack}>
                  {t("review.backToGame")}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {a && (coachOn || (mine && BAD.has(a.cls))) && (
        <div className="rv-move__actions">
          {coachOn && !short && (
            <button type="button" className="btn btn--quiet" disabled={Boolean(loading)} onClick={() => props.onExplain(false)}>
              {t("coach.explain")}
            </button>
          )}
          {coachOn && short && !more && (
            <button type="button" className="btn btn--quiet" disabled={Boolean(loading)} onClick={() => props.onExplain(true)}>
              {t("coach.more")}
            </button>
          )}
          {mine && BAD.has(a.cls) && (
            <button type="button" className="btn btn--quiet" onClick={props.onTry}>
              <IconRetry />
              {t("review.replayMove")}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
