import type { GameSummary } from "../api/types";
import { linkProps, paths } from "../lib/router";
import { OUTCOME_KEY, STAMP_CLASS, outcomeOf } from "../game/result";
import { formatDateTime, t, tPlural } from "../i18n";

/** One game as a filed card: result stamp, opponent, tempo and date. */
export function GameRow({ game }: { game: GameSummary }) {
  const outcome = outcomeOf(game);
  const mode = game.mode === "rated" ? t("game.mode.rated") : t("game.mode.training");
  const tempo = game.timeControl === "untimed" || !game.timeControl ? t("game.untimed") : game.timeControl;
  const review = game.status !== "active" && game.analysis !== null && game.analysis.status !== "skipped";
  return (
    <li>
      <a
        className="row"
        {...linkProps(review ? paths.review(game.id) : paths.game(game.id))}
        aria-label={`${review ? t("games.openReview") : t("games.open")}: ${game.opponent.label}`}
      >
        <span className="row__stamp">
          {outcome ? (
            <span className={`stamp ${STAMP_CLASS[outcome]}`}>{t(OUTCOME_KEY[outcome])}</span>
          ) : (
            <span className="stamp stamp--live">{t("games.active")}</span>
          )}
        </span>
        <span className="row__main">
          <span className="row__title">{game.opponent.label}</span>
          <span className="row__meta">
            {mode} · {tempo} · {t(game.humanColor === "white" ? "setup.color.white" : "setup.color.black")} ·{" "}
            {tPlural("games.moves", Math.ceil(game.moveCount / 2))}
          </span>
        </span>
        <span className="row__date">{formatDateTime(game.createdAt)}</span>
      </a>
    </li>
  );
}
