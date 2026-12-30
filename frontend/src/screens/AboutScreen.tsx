import { useApp } from "../app/context";
import { t } from "../i18n";

const CREDITS = ["about.maia", "about.stockfish", "about.chessground", "about.pieces", "about.fonts"] as const;

/**
 * The release line About shows: one version when the web app and the API agree (or the API doesn't say), both when
 * they differ, e.g. while a deployment is still rolling out.
 */
export function versionLine(web: string, api: string | undefined): string {
  if (!api || api === web) return t("about.version", { version: web });
  return `${t("about.versionWeb", { version: web })} · ${t("about.versionApi", { version: api })}`;
}

export function AboutScreen() {
  const { me } = useApp();
  const revision = me.source.revision ? me.source.revision.slice(0, 12) : "";
  const source = me.user.local && revision ? `${me.source.url}/tree/${me.source.revision}` : me.source.url;
  return (
    <main className="page about">
      <div className="page__head">
        <h1 className="page__title">{t("about.title")}</h1>
        <p className="page__lead">{t("about.text")}</p>
      </div>
      <section className="card about__card">
        <div className="card__head">
          <h2 className="card__title">{t("about.source")}</h2>
        </div>
        <div className="card__body about__body">
          <p className="about__version">
            <span className="about__semver">{versionLine(__APP_VERSION__, me.source.version)}</span>
            {revision && <span className="about__rev">{t("about.revision", { rev: revision })}</span>}
          </p>
          <a className="btn btn--quiet" href={source} target="_blank" rel="noreferrer noopener">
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
