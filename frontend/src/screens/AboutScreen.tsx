import { useApp } from "../app/context";
import { t } from "../i18n";

const CREDITS = ["about.maia", "about.stockfish", "about.chessground", "about.pieces", "about.fonts"] as const;

export function AboutScreen() {
  const { me } = useApp();
  const revision = me.source.revision ? me.source.revision.slice(0, 12) : "";
  return (
    <main className="page about">
      <div className="page__head">
        <h1 className="page__title">{t("about.title")}</h1>
        <p className="page__lead">{t("about.text")}</p>
      </div>
      <section className="card about__card">
        <div className="card__head">
          <h2 className="card__title">{t("about.source")}</h2>
          {revision && <span className="about__rev">{t("about.revision", { rev: revision })}</span>}
        </div>
        <div className="card__body about__body">
          <a className="btn btn--quiet" href={me.source.url} target="_blank" rel="noreferrer noopener">
            {me.source.url.replace(/^https?:\/\//, "")}
          </a>
          <h3 className="about__credits-title">{t("about.credits")}</h3>
          <ul className="about__credits">
            {CREDITS.map((key) => (
              <li key={key}>{t(key)}</li>
            ))}
          </ul>
        </div>
      </section>
    </main>
  );
}
