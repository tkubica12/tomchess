import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ImportPreview, ImportResult, ImportStatus, TimeClass } from "../api/types";
import { useApp } from "../app/context";
import { formatDate, t, tCode } from "../i18n";
import { TIME_CLASS_ORDER, defaultTimeClasses } from "./profileModel";

const MONTHS = [1, 3, 6, 12] as const;
const ANALYSE = 20;

type Step =
  | { kind: "idle" }
  | { kind: "previewing" }
  | { kind: "preview"; preview: ImportPreview; picked: TimeClass[] }
  | { kind: "importing"; preview: ImportPreview; picked: TimeClass[] }
  | { kind: "done"; result: ImportResult };

const errorText = (error: unknown) => tCode("error", error instanceof ApiError ? error.code : null, "error.generic");

/** chess.com import: username (saved to settings), period, preview with per-tempo choice, import, result. */
export function ImportCard({ status, onImported }: { status: ImportStatus | null; onImported: (status: ImportStatus) => void }) {
  const app = useApp();
  const saved = app.settings.chesscomUsername;
  const [editing, setEditing] = useState(!saved);
  const [draft, setDraft] = useState(saved ?? "");
  const [savingName, setSavingName] = useState(false);
  const [months, setMonths] = useState<number>(3);
  const [step, setStep] = useState<Step>({ kind: "idle" });
  const [error, setError] = useState<string | null>(null);
  const showField = editing || !saved;

  const saveName = async (event: React.FormEvent) => {
    event.preventDefault();
    const name = draft.trim();
    if (!name) return;
    setSavingName(true);
    setError(null);
    try {
      await app.updateSettings({ chesscomUsername: name });
      setEditing(false);
      setStep({ kind: "idle" });
    } catch {
      setError(t("error.generic"));
    } finally {
      setSavingName(false);
    }
  };

  const loadPreview = async () => {
    setStep({ kind: "previewing" });
    setError(null);
    try {
      const preview = await api.importPreview({ source: "chesscom", months });
      setStep({ kind: "preview", preview, picked: defaultTimeClasses(preview.timeClasses) });
    } catch (err) {
      setStep({ kind: "idle" });
      setError(errorText(err));
      if (err instanceof ApiError && (err.code === "chesscom_user_not_found" || err.code === "username_required")) setEditing(true);
    }
  };

  const runImport = async () => {
    if (step.kind !== "preview") return;
    const { preview, picked } = step;
    setStep({ kind: "importing", preview, picked });
    setError(null);
    try {
      const result = await api.importGames({ source: "chesscom", months: preview.months, timeClasses: picked, analyse: ANALYSE });
      setStep({ kind: "done", result });
      onImported(result.status);
    } catch (err) {
      setStep({ kind: "preview", preview, picked });
      setError(errorText(err));
    }
  };

  const toggle = (tc: TimeClass, on: boolean) => {
    if (step.kind !== "preview") return;
    const picked = on ? [...step.picked, tc] : step.picked.filter((x) => x !== tc);
    setStep({ ...step, picked: TIME_CLASS_ORDER.filter((x) => picked.includes(x)) });
  };

  const busy = step.kind === "previewing" || step.kind === "importing";
  const shown = step.kind === "preview" || step.kind === "importing" ? step : null;
  const selectedCount = shown ? shown.picked.reduce((sum, tc) => sum + (shown.preview.timeClasses[tc] ?? 0), 0) : 0;

  return (
    <section className="card card--plain profile__card pf-import" aria-labelledby="pf-import-title">
      <span className="card__tab" style={{ "--tab-color": "var(--tab-games)", "--tab-color-ink": "var(--tab-games-ink)" } as React.CSSProperties}>
        {t("import.tab")}
      </span>
      <div className="card__head">
        <h2 className="card__title" id="pf-import-title">
          {t("import.title")}
        </h2>
      </div>
      <div className="card__body pf-import__body" aria-busy={busy}>
        <p className="pf-import__status">
          {status
            ? t("import.last", { date: formatDate(status.lastImportAt), games: status.games, queued: status.queued })
            : t("import.cta")}
        </p>

        {showField ? (
          <form className="pf-import__name" onSubmit={saveName}>
            <label className="field">
              <span className="field__label">{t("import.username")}</span>
              <span className="pf-import__inline">
                <input
                  className="input"
                  type="text"
                  autoComplete="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  maxLength={50}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                />
                <button type="submit" className="btn btn--quiet" disabled={savingName || !draft.trim()}>
                  {savingName ? t("import.usernameSaving") : t("import.usernameSave")}
                </button>
              </span>
            </label>
          </form>
        ) : (
          <p className="pf-import__account">
            <span>{t("import.account", { name: saved ?? "" })}</span>
            <button
              type="button"
              className="btn btn--quiet pf-import__change"
              disabled={busy}
              onClick={() => {
                setDraft(saved ?? "");
                setEditing(true);
                setStep({ kind: "idle" });
              }}
            >
              {t("import.change")}
            </button>
          </p>
        )}

        {saved && !showField && (step.kind === "idle" || step.kind === "previewing") && (
          <>
            <fieldset className="pf-import__months">
              <legend className="pf-caption">{t("import.months")}</legend>
              <div className="choice">
                {MONTHS.map((m) => (
                  <label key={m} className="choice__item">
                    <input type="radio" name="import-months" value={m} checked={months === m} disabled={busy} onChange={() => setMonths(m)} />
                    <span className="choice__face">
                      <span className="choice__title">{t(`import.months.${m}`)}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="pf-import__actions">
              <button type="button" className="btn btn--primary" disabled={busy} onClick={() => void loadPreview()}>
                {step.kind === "previewing" ? t("import.previewing") : t("import.preview")}
              </button>
            </div>
          </>
        )}

        {shown && (
          <div className="pf-preview">
            {shown.preview.firstAt && shown.preview.lastAt && (
              <p className="pf-preview__period">
                {t("import.period", { from: formatDate(shown.preview.firstAt), to: formatDate(shown.preview.lastAt) })}
              </p>
            )}
            <p className="pf-preview__found">
              {shown.preview.newCount > 0
                ? t("import.found", { new: shown.preview.newCount, total: shown.preview.total })
                : t("import.foundNone")}
            </p>
            {shown.preview.newCount > 0 && (
              <fieldset className="pf-preview__tc">
                <legend className="pf-caption">{t("import.choose")}</legend>
                <div className="choice">
                  {TIME_CLASS_ORDER.filter((tc) => (shown.preview.timeClasses[tc] ?? 0) > 0).map((tc) => (
                    <label key={tc} className="choice__item">
                      <input
                        type="checkbox"
                        checked={shown.picked.includes(tc)}
                        disabled={step.kind === "importing"}
                        onChange={(event) => toggle(tc, event.target.checked)}
                      />
                      <span className="choice__face">
                        <span className="choice__title">{t(`tc.${tc}`)}</span>
                        <span className="choice__hint">{shown.preview.timeClasses[tc]}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            {(shown.preview.skipped.variant > 0 || shown.preview.skipped.other > 0) && (
              <p className="pf-note">{t("import.skipped", shown.preview.skipped)}</p>
            )}
            {selectedCount > 0 && <p className="pf-note">{t("import.analyseNote", { n: Math.min(ANALYSE, selectedCount) })}</p>}
            <div className="pf-import__actions">
              {shown.preview.newCount > 0 && (
                <button type="button" className="btn btn--primary" disabled={selectedCount === 0 || step.kind === "importing"} onClick={() => void runImport()}>
                  {step.kind === "importing" ? t("import.running") : t("import.run", { n: selectedCount })}
                </button>
              )}
              <button type="button" className="btn btn--quiet" disabled={step.kind === "importing"} onClick={() => setStep({ kind: "idle" })}>
                {shown.preview.newCount > 0 ? t("import.cancel") : t("import.again")}
              </button>
            </div>
          </div>
        )}

        {step.kind === "done" && (
          <div className="pf-done" role="status">
            <span className="stamp stamp--win pf-done__stamp">{step.result.imported}</span>
            <p>
              {t("import.done", { imported: step.result.imported, queued: step.result.queued })}
              {step.result.duplicates > 0 && ` ${t("import.duplicates", { n: step.result.duplicates })}`}
            </p>
            <button type="button" className="btn btn--quiet" onClick={() => setStep({ kind: "idle" })}>
              {t("import.more")}
            </button>
          </div>
        )}

        {error && (
          <p className="notice notice--error" role="alert">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
