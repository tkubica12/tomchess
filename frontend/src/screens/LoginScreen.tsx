import { loginUrl } from "../api/client";
import { Logo } from "../app/icons";
import { t } from "../i18n";

export function LoginScreen({ forbidden }: { forbidden?: boolean }) {
  const next = window.location.pathname + window.location.search;
  return (
    <main className="login">
      <p className="login__brand">
        <Logo className="login__logo" />
        <span>{t("app.name")}</span>
      </p>
      <div className="login__card card">
        <span className="card__tab">{t("login.tab")}</span>
        <div className="card__head">
          <h1 className="card__title login__title">{t("login.title")}</h1>
        </div>
        <div className="card__body login__body">
          <p className="login__lead">{t("login.lead")}</p>
          {forbidden && (
            <p className="notice notice--error" role="alert">
              {t("error.forbidden")}
            </p>
          )}
          <a className="btn btn--primary btn--wide" href={loginUrl(next)}>
            <GoogleMark />
            {t("login.button")}
          </a>
          <p className="login__invite ink-2">{t("login.invite")}</p>
        </div>
      </div>
    </main>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5a5.6 5.6 0 01-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.8z" />
      <path fill="#34A853" d="M12 24c3.2 0 6-1.1 7.9-2.9l-3.9-3c-1.1.7-2.4 1.2-4 1.2-3.1 0-5.7-2.1-6.6-4.9H1.4v3.1A12 12 0 0012 24z" />
      <path fill="#FBBC05" d="M5.4 14.4a7.2 7.2 0 010-4.7V6.5h-4a12 12 0 000 11z" />
      <path fill="#EA4335" d="M12 4.8c1.7 0 3.3.6 4.5 1.8l3.4-3.4A12 12 0 001.4 6.5l4 3.1C6.3 6.9 8.9 4.8 12 4.8z" />
    </svg>
  );
}
