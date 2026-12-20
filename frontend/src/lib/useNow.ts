import { useEffect, useState } from "react";

/** Current performance.now(), refreshed every `interval` ms while `enabled`. */
export function useNow(enabled: boolean, interval = 100): number {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (!enabled) return;
    let frame = 0;
    let last = 0;
    const tick = (time: number) => {
      if (time - last >= interval) {
        last = time;
        setNow(performance.now());
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [enabled, interval]);
  return now;
}
