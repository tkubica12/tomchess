import { useState } from "react";
import { ApiError } from "../api/client";
import type { Color, SetupChoice } from "../api/types";
import { useApp } from "../app/context";
import { Tempo } from "../app/Tempo";
import { navigate, paths } from "../lib/router";
import { availableLevelId } from "../lib/levels";
import { t, tCode } from "../i18n";
import { defaultSetup, rememberSetup, startGame } from "./HomeScreen";
import { opponentHint, opponentName } from "../i18n/labels";

const COLORS: { id: Color | "random"; key: "setup.color.white" | "setup.color.black" | "setup.color.random" }[] = [
  { id: "white", key: "setup.color.white" },
  { id: "black", key: "setup.color.black" },
  { id: "random", key: "setup.color.random" },
];

export function SetupScreen({ mode }: { mode?: "rated" | "training" }) {
  const app = useApp();
  const levels = app.config?.levels ?? [];
  const timeControls = (app.config?.timeControls ?? ["10+5"]).filter((tc) => tc !== "untimed");
  const base = app.settings.lastSetup ?? defaultSetup(app.config?.defaultLevel);
  const [choice, setChoice] = useState<SetupChoice>({
    ...base,
    mode: mode ?? base.mode,
    timeControl: base.timeControl === "untimed" ? "10+5" : base.timeControl,
  });
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The config can arrive after the first render, so a retired or unknown id is resolved on every render.
  const levelId = availableLevelId(app.config, choice.levelId) ?? app.config?.defaultLevel ?? choice.levelId;
  const levelIndex = Math.max(0, levels.findIndex((l) => l.id === levelId));
  const level = levels[levelIndex];

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const request: SetupChoice = { ...choice, levelId, timeControl: choice.mode === "training" ? "untimed" : choice.timeControl };
    setStarting(true);
    setError(null);
    try {
      const id = await startGame(request, app.ensureReady);
      if (id) {
        if (rememberSetup(request)) void app.updateSettings({ lastSetup: request });
        navigate(paths.game(id));
      }
    } catch (err) {
      setError(err instanceof ApiError ? tCode("error", err.code, "error.generic") : t("error.network"));
    } finally {
      setStarting(false);
    }
  };

  return (
    <main className="page setup">
      <div className="page__head">
        <h1 className="page__title">{t("setup.title")}</h1>
      </div>

      <form className="card card--plain setup__card" onSubmit={submit}>
        <span className="card__tab">{choice.mode === "rated" ? t("setup.mode.rated") : t("setup.mode.training")}</span>
        <div className="card__head">
          <h2 className="card__title">{t("setup.cardTitle")}</h2>
        </div>
        <div className="setup__body">
        <div className="setup__grid">
          <fieldset className="field">
            <legend className="field__label">{t("setup.mode")}</legend>
            <div className="choice choice--mode">
              {(["rated", "training"] as const).map((m) => (
                <label key={m} className="choice__item">
                  <input type="radio" name="mode" value={m} checked={choice.mode === m} onChange={() => setChoice({ ...choice, mode: m })} />
                  <span className="choice__face">
                    <span className="choice__title">{t(`setup.mode.${m}`)}</span>
                    <span className="choice__hint">{t(`setup.mode.${m}.hint`)}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset className="field">
            <legend className="field__label">{t("setup.color")}</legend>
            <div className="choice">
              {COLORS.map((c) => (
                <label key={c.id} className="choice__item">
                  <input type="radio" name="color" value={c.id} checked={choice.color === c.id} onChange={() => setChoice({ ...choice, color: c.id })} />
                  <span className="choice__face choice__face--color">
                    <span className={`swatch swatch--${c.id}`} aria-hidden="true" />
                    <span className="choice__title">{t(c.key)}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset className="field setup__level">
            <legend className="field__label">{t("setup.level")}</legend>
            <div className="ladder">
              <div className="ladder__rungs">
                {levels.map((l, index) => (
                  <label key={l.id} className="ladder__rung" title={opponentName(l)}>
                    <input
                      type="radio"
                      name="level"
                      value={l.id}
                      checked={levelId === l.id}
                      onChange={() => setChoice({ ...choice, levelId: l.id })}
                      aria-label={opponentName(l)}
                    />
                    <span className="ladder__n" aria-hidden="true">
                      {index + 1}
                    </span>
                    <span className="ladder__bar" style={{ "--t": index / Math.max(1, levels.length - 1) } as React.CSSProperties} />
                  </label>
                ))}
              </div>
              <span className="ladder__end ladder__end--easy ink-2" aria-hidden="true">
                {t("setup.level.easier")}
              </span>
              <span className="ladder__end ladder__end--hard ink-2" aria-hidden="true">
                {t("setup.level.harder")}
              </span>
              {level && (
                <p className="ladder__current" aria-live="polite">
                  <strong>{opponentName(level)}</strong>
                  <span className="ink-2">{opponentHint(level)}</span>
                </p>
              )}
            </div>
          </fieldset>

          {choice.mode === "rated" && (
            <fieldset className="field">
              <legend className="field__label">{t("setup.tc")}</legend>
              <div className="choice choice--tc">
                {timeControls.map((tc) => (
                  <label key={tc} className="choice__item">
                    <input type="radio" name="tc" value={tc} checked={choice.timeControl === tc} onChange={() => setChoice({ ...choice, timeControl: tc })} />
                    <span className="choice__face choice__face--tc">
                      <span className="choice__title">
                        <Tempo label={tc} />
                      </span>
                    </span>
                  </label>
                ))}
              </div>
              <p className="field__hint">{t("setup.tc.hint")}</p>
            </fieldset>
          )}
        </div>

        {error && (
          <p className="notice notice--error setup__error" role="alert">
            {error}
          </p>
        )}

        <div className="setup__submit">
          <button type="submit" className="btn btn--primary" disabled={starting || levels.length === 0}>
            {starting ? t("setup.starting") : t("setup.start")}
          </button>
        </div>
        </div>
      </form>
    </main>
  );
}
