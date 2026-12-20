import { useState } from "react";
import { api } from "../api/client";
import type { AnalysisStatus, GameSummary } from "../api/types";
import { useApp } from "../app/context";
import { linkProps, paths } from "../lib/router";
import { OUTCOME_KEY, STAMP_CLASS, outcomeOf } from "../game/result";
import { formatDateTime, t, tPlural } from "../i18n";
import { opponentName } from "../i18n/labels";

/** One game as a filed card: result stamp, opponent, tempo and date. Imported games carry their source and a quiet "analyse". */
export function GameRow({ game }: { game: GameSummary }) {
  const app = useApp();
  const [analysis, setAnalysis] = useState<AnalysisStatus | null>(game.analysis);
  const [queueing, setQueueing] = useState(false);
  const outcome = outcomeOf(game);
  const imported = game.mode === "imported";
  const tempo = game.timeControl === "untimed" || !game.timeControl ? t("game.untimed") : game.timeControl;
  const review = imported || (game.status !== "active" && analysis !== null && analysis.status !== "skipped");
  const canAnalyse = imported && analysis?.status === "none";
  const queued = imported && (analysis?.status === "queued" || analysis?.status === "running");

  const analyse = async () => {
    setQueueing(true);
    try {
      const res = await api.analyse(game.id);
      setAnalysis(res.status);
    } catch {
      app.toast(t("error.generic"));
    } finally {
      setQueueing(false);
    }
  };

  return (
    <li className={canAnalyse || queued ? "rowslot rowslot--action" : "rowslot"}>
      <a
        className="row"
        {...linkProps(review ? paths.review(game.id) : paths.game(game.id))}
        aria-label={`${review ? t("games.openReview") : t("games.open")}: ${opponentName(game.opponent)}`}
      >
        <span className="row__stamp">
          {outcome ? (
            <span className={`stamp ${STAMP_CLASS[outcome]}`}>{t(OUTCOME_KEY[outcome])}</span>
          ) : (
            <span className="stamp stamp--live">{t("games.active")}</span>
          )}
        </span>
        <span className="row__main">
          <span className="row__title">{opponentName(game.opponent)}</span>
          <span className="row__meta">
            {imported ? <span className="row__source">{t("games.source.chesscom")}</span> : t(`game.mode.${game.mode}`)} · {tempo} ·{" "}
            {t(game.humanColor === "white" ? "setup.color.white" : "setup.color.black")} · {tPlural("games.moves", Math.ceil(game.moveCount / 2))}
          </span>
        </span>
        <span className="row__date">{formatDateTime(game.createdAt)}</span>
      </a>
      {canAnalyse && (
        <button
          type="button"
          className="btn btn--quiet rowslot__action"
          disabled={queueing}
          aria-label={t("games.analyseLabel", { name: opponentName(game.opponent) })}
          onClick={() => void analyse()}
        >
          {queueing ? t("games.analyseBusy") : t("games.analyse")}
        </button>
      )}
      {queued && (
        <span className="rowslot__action rowslot__note" role="status">
          <span className="dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          {t("games.analyseQueued")}
        </span>
      )}
    </li>
  );
}
