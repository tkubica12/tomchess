import { useState } from "react";
import type { Settings } from "../api/types";
import { useApp } from "../app/context";
import { linkProps, paths } from "../lib/router";
import { LANGUAGES, t } from "../i18n";

export function SettingsScreen() {
  const app = useApp();
  const [draft, setDraft] = useState<Settings>(app.settings);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setState("saving");
    try {
      await app.updateSettings({
        chesscomUsername: draft.chesscomUsername?.trim() || null,
        coachComments: draft.coachComments,
        theme: draft.theme,
        language: draft.language ?? "cs",
      });
      setState("saved");
    } catch {
      setState("error");
    }
  };

  return (
    <main className="page settings">
      <div className="page__head">
        <h1 className="page__title">{t("settings.title")}</h1>
      </div>
      <form className="card card--plain settings__card" onSubmit={save}>
        <span className="card__tab card__tab--profile">{t("settings.tab")}</span>
        <div className="card__head">
          <h2 className="card__title">{t(app.me.user.local ? "settings.localProfile" : "settings.cardTitle")}</h2>
        </div>
        <div className="card__body settings__body">
          <fieldset className="field">
            <legend className="field__label">{t("settings.language")}</legend>
            <div className="choice">
              {LANGUAGES.map((language) => (
                <label key={language} className="choice__item">
                  <input
                    type="radio"
                    name="language"
                    value={language}
                    lang={language}
                    checked={(draft.language ?? "cs") === language}
                    onChange={() => setDraft({ ...draft, language })}
                  />
                  <span className="choice__face" lang={language}>
                    <span className="choice__title">{t(`settings.language.${language}`)}</span>
                  </span>
                </label>
              ))}
            </div>
            <span className="field__hint">{t("settings.language.hint")}</span>
          </fieldset>

          <label className="field">
            <span className="field__label">{t("settings.chesscom")}</span>
            <input
              className="input"
              type="text"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              maxLength={50}
              value={draft.chesscomUsername ?? ""}
              onChange={(event) => setDraft({ ...draft, chesscomUsername: event.target.value })}
            />
            <span className="field__hint">{t("settings.chesscom.hint")}</span>
          </label>

          <div className="field">
            <label className="toggle">
              <input
                type="checkbox"
                checked={draft.coachComments}
                onChange={(event) => setDraft({ ...draft, coachComments: event.target.checked })}
              />
              <span className="field__label">{t("settings.coach")}</span>
            </label>
            <span className="field__hint">{t("settings.coach.hint")}</span>
          </div>

          <fieldset className="field">
            <legend className="field__label">{t("settings.theme")}</legend>
            <div className="choice">
              {(["system", "dark", "light"] as const).map((theme) => (
                <label key={theme} className="choice__item">
                  <input type="radio" name="theme" value={theme} checked={draft.theme === theme} onChange={() => setDraft({ ...draft, theme })} />
                  <span className="choice__face">
                    <span className="choice__title">{t(`settings.theme.${theme}`)}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <div className="settings__actions">
            <button type="submit" className="btn btn--primary" disabled={state === "saving"}>
              {state === "saving" ? t("settings.saving") : t("settings.save")}
            </button>
            <span className="settings__state" role="status" aria-live="polite">
              {state === "saved" ? t("settings.saved") : state === "error" ? t("error.generic") : ""}
            </span>
          </div>
        </div>
      </form>

      <div className="settings__footer">
        <a className="btn btn--quiet" {...linkProps(paths.about())}>
          {t("nav.about")}
        </a>
        {!app.me.user.local && (
          <button type="button" className="btn btn--quiet" onClick={() => void app.logout()}>
            {t("login.logout")}
          </button>
        )}
      </div>
    </main>
  );
}
