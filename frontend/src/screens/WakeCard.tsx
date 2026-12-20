import { useEffect, useState } from "react";
import { t } from "../i18n";

interface WakeCardProps {
  startedAt: number;
  failed: boolean;
  onRetry: () => void;
}

/**
 * Shown while the scale-to-zero API and its engines start. Nothing is timed while this card
 * is up: the server creates the game, and starts the clock, only after the engines answer.
 */
export function WakeCard({ startedAt, failed, onRetry }: WakeCardProps) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (failed) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [failed]);
  const seconds = Math.max(0, Math.round((now - startedAt) / 1000));
  return (
    <div className="wake" role="dialog" aria-modal="true" aria-labelledby="wake-title">
      <div className="wake__card card">
        <span className="card__tab">{t("wake.tab")}</span>
        <div className="card__head">
          <h2 id="wake-title" className="card__title">
            {failed ? t("wake.error") : t("wake.title")}
          </h2>
        </div>
        <div className="wake__body">
          <div className="wake__board" aria-hidden="true">
            {Array.from({ length: 16 }, (_, i) => (
              <span key={i} style={{ animationDelay: `${(i % 4) * 120 + Math.floor(i / 4) * 120}ms` }} />
            ))}
          </div>
          <div className="wake__text">
            {!failed && <p>{t("wake.text")}</p>}
            {!failed && (
              <p className="wake__elapsed" aria-live="off">
                {t("wake.elapsed", { s: seconds })}
              </p>
            )}
            {failed && (
              <button type="button" className="btn btn--primary" onClick={onRetry}>
                {t("wake.retry")}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
