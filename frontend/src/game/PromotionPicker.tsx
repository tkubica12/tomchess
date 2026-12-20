import type { Color } from "../api/types";
import type { Promotion } from "../lib/chess";
import { t } from "../i18n";

const ROLES: { code: Promotion; role: string; label: "piece.q" | "piece.r" | "piece.b" | "piece.n" }[] = [
  { code: "q", role: "queen", label: "piece.q" },
  { code: "r", role: "rook", label: "piece.r" },
  { code: "b", role: "bishop", label: "piece.b" },
  { code: "n", role: "knight", label: "piece.n" },
];

interface PromotionPickerProps {
  color: Color;
  onPick: (promotion: Promotion) => void;
  onCancel: () => void;
}

export function PromotionPicker({ color, onPick, onCancel }: PromotionPickerProps) {
  return (
    <div
      className="promotion"
      role="dialog"
      aria-modal="true"
      aria-label={t("game.promotion")}
      onKeyDown={(event) => event.key === "Escape" && onCancel()}
    >
      <div className="promotion__card card card--plain">
        <h2 className="card__title">{t("game.promotion")}</h2>
        <div className="promotion__pieces">
          {ROLES.map((piece, index) => (
            <button
              key={piece.code}
              type="button"
              className="promotion__piece"
              aria-label={t(piece.label)}
              autoFocus={index === 0}
              onClick={() => onPick(piece.code)}
            >
              <span className="cg-wrap" dangerouslySetInnerHTML={{ __html: `<piece class="${piece.role} ${color}"></piece>` }} />
            </button>
          ))}
        </div>
        <button type="button" className="btn btn--quiet" onClick={onCancel}>
          {t("game.promotion.cancel")}
        </button>
      </div>
    </div>
  );
}
