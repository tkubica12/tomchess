import { useEffect, useState } from "react";
import type { XpGain } from "../api/types";
import { IconX } from "../app/icons";
import { t, tMaybe } from "../i18n";
import { onXp } from "./xp";

const PLAIN_MS = 2400;
const MOMENT_MS = 7000;

let seq = 0;

/** "+12 XP" slips in quietly; a new level or badge gets a small card worth a second look. */
export function XpToast() {
  const [queue, setQueue] = useState<{ key: number; gain: XpGain }[]>([]);
  const current = queue[0] ?? null;

  useEffect(() => onXp((gain) => setQueue((q) => [...q, { key: ++seq, gain }])), []);

  useEffect(() => {
    if (!current) return;
    const moment = current.gain.levelUp || current.gain.badges.length > 0;
    const timer = window.setTimeout(() => setQueue((q) => q.slice(1)), moment ? MOMENT_MS : PLAIN_MS);
    return () => window.clearTimeout(timer);
  }, [current]);

  if (!current) return <div className="xp-live" role="status" aria-live="polite" />;
  const { gain } = current;
  const moment = gain.levelUp || gain.badges.length > 0;

  return (
    <div className="xp-live" role="status" aria-live="polite">
      {moment ? (
        <div key={current.key} className="card card--plain xp-moment">
          <span className="card__tab xp-moment__tab">{gain.amount > 0 ? t("xp.gain", { n: gain.amount }) : t("nav.training")}
            {gain.amount > 0 && reasonLabel(gain.reason) ? ` · ${reasonLabel(gain.reason)}` : ""}</span>
          <div className="xp-moment__body">
            {gain.levelUp && (
              <p className="xp-moment__level">
                <span className="xp-moment__title">{t("xp.levelUp")}</span>
                <span className="xp-moment__sub">{t("xp.level", { level: gain.level })}</span>
              </p>
            )}
            {gain.badges.length > 0 && (
              <ul className="xp-moment__badges">
                {gain.badges.map((code) => (
                  <li key={code}>
                    <span className="stamp xp-moment__stamp">{tMaybe(`badge.${code}.name`, code)}</span>
                    <span className="xp-moment__desc">
                      <span className="sr-only">{t("xp.badge")}: </span>
                      {tMaybe(`badge.${code}.desc`, "")}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <button type="button" className="btn btn--quiet btn--icon xp-moment__close" aria-label={t("xp.close")} onClick={() => setQueue((q) => q.slice(1))}>
            <IconX />
          </button>
        </div>
      ) : (
        <span key={current.key} className="xp-chip">
          {t("xp.gain", { n: gain.amount })}
          {reasonLabel(gain.reason) && <span className="xp-chip__reason"> · {reasonLabel(gain.reason)}</span>}
        </span>
      )}
    </div>
  );
}


/** "lekce", "zahájení"… — empty for reasons without a label. */
const reasonLabel = (reason: string) => tMaybe(`xp.reason.${reason}`, "");
