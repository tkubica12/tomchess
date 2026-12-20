import { useEffect, useState } from "react";
import { t } from "../i18n";

interface WakeCardProps {
  startedAt: number;
  failed: boolean;
  online: boolean;
  onRetry: () => void;
}

/** After this long the card admits it is slow and offers to try again at once. */
export const WAKE_SLOW_MS = 30_000;

/**
 * Shown while the scale-to-zero API and its engines start, or while the device is offline. A new
 * game starts its clock only after the engines answer, but a game already running keeps its clock
 * on the server, so the card never promises that time waits.
 */
export function WakeCard({ startedAt, failed, online, onRetry }: WakeCardProps) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (failed) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [failed]);
  const seconds = Math.max(0, Math.round((now - startedAt) / 1000));
  const slow = !failed && online && now - startedAt >= WAKE_SLOW_MS;
  return (
    <div className="wake" role="dialog" aria-modal="true" aria-labelledby="wake-title">
      <div className="wake__card card">
        <span className="card__tab">{t("wake.tab")}</span>
        <div className="card__head">
          <h2 id="wake-title" className="card__title">
            {!online ? t("wake.offline") : failed ? t("wake.error") : t("wake.title")}
          </h2>
        </div>
        <div className="wake__body">
          <div className="wake__board" aria-hidden="true">
            {Array.from({ length: 16 }, (_, i) => (
              <span key={i} style={{ animationDelay: `${(i % 4) * 120 + Math.floor(i / 4) * 120}ms` }} />
            ))}
          </div>
          <div className="wake__text">
            {!online && <p role="status">{t("pwa.offline")}</p>}
            {online && !failed && <p>{slow ? t("wake.slow") : t("wake.text")}</p>}
            {online && !failed && (
              <p className="wake__elapsed" aria-live="off">
                {t("wake.elapsed", { s: seconds })}
              </p>
            )}
            {online && (failed || slow) && (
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
