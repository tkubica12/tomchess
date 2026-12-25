import type { DrillExplainBranch, DrillExplanation } from "../api/types";
import { BAD } from "../review/classes";
import { Dots } from "../review/SummaryCard";
import { type MessageKey, t } from "../i18n";
import { LineSteps } from "./LineSteps";

export type ExplainRole = DrillExplainBranch["role"];

/** The compared branch holding ``role`` (the best move may also be the try, the try may be the game move). */
export function explainBranch(explanation: DrillExplanation, role: ExplainRole): DrillExplainBranch {
  return explanation.branches.find((b) => b.roles.includes(role)) ?? explanation.branches[0];
}

function tabLabel(branch: DrillExplainBranch): string {
  const has = (role: ExplainRole) => branch.roles.includes(role);
  if (has("best") && branch.outcome === null) return t("puzzle.solution");
  if (has("best") && has("attempt")) return t("drill.explain.tab.bestAttempt");
  if (has("attempt") && has("played")) return t("drill.explain.tab.attemptPlayed");
  return t(`drill.explain.tab.${branch.role}` as MessageKey);
}

/** The board arrow of a compared line; its tab carries the same ink. */
export function lineBrush(branch: DrillExplainBranch): "best" | "line" | "blunder" | "mistake" {
  if (branch.roles.includes("best")) return "best";
  if (branch.role === "attempt") return branch.cls && BAD.has(branch.cls) ? "blunder" : "line";
  return "mistake";
}

const TONE = { best: "better", line: "line", blunder: "refutation", mistake: "played" } as const;

interface Props {
  explanation: DrillExplanation;
  role: ExplainRole;
  onRole: (role: ExplainRole) => void;
  index: number;
  onStep: (index: number) => void;
}

/**
 * Why the best move works and what goes wrong after the try and after the game move (VYU-8): one tab per compared
 * move, its text and its line, which ends where the text's point is shown.
 */
export function DrillExplain({ explanation, role, onRole, index, onStep }: Props) {
  const current = explainBranch(explanation, role);
  return (
    <div className="explain">
      <p className="explain__headline">{explanation.headline}</p>
      {explanation.branches.length > 1 && (
        <div className="rv-branches__tabs explain__tabs" role="group" aria-label={t("drill.explain.lines")}>
          {explanation.branches.map((branch) => (
            <button
              key={branch.role}
              type="button"
              className={`rv-branch rv-branch--${TONE[lineBrush(branch)]}`}
              aria-pressed={branch === current}
              onClick={() => onRole(branch.role)}
            >
              <span className="rv-branch__key" aria-hidden="true" />
              {tabLabel(branch)}
            </button>
          ))}
        </div>
      )}
      <div className="explain__panel" key={current.role} aria-live="polite">
        <p className="explain__text">{current.text}</p>
        {current.line.moves.length > 0 && (
          <LineSteps variant={current.line} index={index} onStep={onStep} max={current.line.moves.length} />
        )}
      </div>
      <div className="explain__tip">
        <span className="explain__label">{t("drill.explain.tip")}</span>
        <p className="explain__tip-text">{explanation.tip}</p>
      </div>
    </div>
  );
}

export function DrillExplainWait() {
  return (
    <p className="rv-wait explain__wait" role="status">
      <Dots />
      {t("drill.explain.loading")}
    </p>
  );
}
