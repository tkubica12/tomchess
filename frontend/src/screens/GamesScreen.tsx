import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { GameSummary } from "../api/types";
import { t } from "../i18n";
import { GameRow } from "./GameRow";

export function GamesScreen() {
  const [games, setGames] = useState<GameSummary[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.games().then(
      (res) => !cancelled && setGames(res.games),
      () => !cancelled && setFailed(true),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="page">
      <div className="page__head">
        <h1 className="page__title">{t("games.title")}</h1>
      </div>
      {failed ? (
        <p className="notice notice--error" role="alert">
          {t("error.generic")}
        </p>
      ) : games === null ? (
        <div className="rows rows--loading" aria-busy="true" />
      ) : games.length === 0 ? (
        <p className="empty">{t("games.empty")}</p>
      ) : (
        <ul className="rows rows--sheet">
          {games.map((game) => (
            <GameRow key={game.id} game={game} />
          ))}
        </ul>
      )}
    </main>
  );
}
