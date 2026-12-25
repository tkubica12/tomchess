import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRegisterSW } from "virtual:pwa-register/react";
import { ApiError, NetworkError, api, isTransient, onUnauthorized, setCsrfToken } from "../api/client";
import type { AppConfig, Me, Settings } from "../api/types";
import { GameScreen } from "../game/GameScreen";
import { ReviewScreen } from "../review/ReviewScreen";
import { installActivityTracking } from "../lib/activity";
import { linkProps, paths, useRoute, type Route } from "../lib/router";
import { AboutScreen } from "../screens/AboutScreen";
import { GamesScreen } from "../screens/GamesScreen";
import { HomeScreen } from "../screens/HomeScreen";
import { LoginScreen } from "../screens/LoginScreen";
import { ProfileScreen } from "../screens/ProfileScreen";
import { SettingsScreen } from "../screens/SettingsScreen";
import { SetupScreen } from "../screens/SetupScreen";
import { WakeCard } from "../screens/WakeCard";
import { DEFAULT_LANGUAGE, isLanguage, setLanguage, t, type Language } from "../i18n";
import { LessonScreen } from "../lessons/LessonScreen";
import { LessonsScreen } from "../lessons/LessonsScreen";
import { DrillScreen } from "../training/DrillScreen";
import { PositionScreen } from "../training/PositionScreen";
import { PuzzleScreen } from "../training/PuzzleScreen";
import { RushScreen } from "../training/RushScreen";
import { TrainingScreen } from "../training/TrainingScreen";
import { XpToast } from "../training/XpToast";
import { AppContext, type AppContextValue } from "./context";
import { IconCog, Logo } from "./icons";

/** Screens that own the whole viewport: board first, no tab rail. */
const FULLSCREEN = new Set<Route["name"]>(["game", "review", "drill", "puzzle", "practice", "rush", "position", "lesson"]);

type Boot = { phase: "loading" } | { phase: "login"; forbidden?: boolean } | { phase: "ready"; me: Me } | { phase: "failed" };

const WAKE_DELAY_MS = 1200;

function useTheme(theme: Settings["theme"] | undefined) {
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const apply = () => {
      const resolved = theme === "light" || (theme === "system" && media.matches) ? "light" : "dark";
      document.documentElement.dataset.theme = resolved;
      document.querySelector('meta[name="theme-color"]')?.setAttribute("content", resolved === "light" ? "#d5dce3" : "#111418");
    };
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);
}

const LANGUAGE_KEY = "tomchess.language";

/** The language before the account is known: the last account choice on this device, else Czech. */
function rememberedLanguage(): Language {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_KEY);
    return isLanguage(stored) ? stored : DEFAULT_LANGUAGE;
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

export function App() {
  const route = useRoute();
  const [boot, setBoot] = useState<Boot>({ phase: "loading" });
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [wake, setWake] = useState<{ startedAt: number; failed: boolean } | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const engineReady = useRef(false);
  const retryWake = useRef<() => void>(() => undefined);
  /** Ends the current pause between wake-up attempts early ("Zkusit znovu" while still trying). */
  const nudge = useRef<() => void>(() => undefined);
  const nap = useCallback(
    (ms: number) =>
      new Promise<void>((resolve) => {
        const timer = window.setTimeout(resolve, ms);
        nudge.current = () => {
          window.clearTimeout(timer);
          resolve();
        };
      }),
    [],
  );

  useTheme(settings?.theme);

  // Signed-out players always see Czech; a signed-in account uses its own language.
  const language: Language =
    boot.phase === "login" ? DEFAULT_LANGUAGE : settings ? (settings.language ?? DEFAULT_LANGUAGE) : rememberedLanguage();
  setLanguage(language);
  useEffect(() => {
    if (!settings) return;
    try {
      window.localStorage.setItem(LANGUAGE_KEY, settings.language ?? DEFAULT_LANGUAGE);
    } catch {
      // Private mode: the account setting still applies after sign-in.
    }
  }, [settings]);

  const load = useCallback(async () => {
    setBoot({ phase: "loading" });
    const slow = window.setTimeout(() => setWake({ startedAt: Date.now(), failed: false }), WAKE_DELAY_MS);
    const deadline = Date.now() + 180_000;
    let backoff = 1500;
    try {
      for (;;) {
        try {
          const me = await api.me();
          setCsrfToken(me.user.csrfToken);
          setSettings(me.settings);
          setBoot({ phase: "ready", me });
          api.config().then(setConfig, () => setConfig(null));
          setWake(null);
          return;
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) {
            setWake(null);
            setBoot({ phase: "login" });
            return;
          }
          if (error instanceof ApiError && error.status === 403) {
            setWake(null);
            setBoot({ phase: "login", forbidden: true });
            return;
          }
          if (!isTransient(error) || Date.now() > deadline) {
            setWake((current) => ({ startedAt: current?.startedAt ?? Date.now(), failed: true }));
            retryWake.current = () => void load();
            setBoot({ phase: "failed" });
            return;
          }
          setWake((current) => current ?? { startedAt: Date.now(), failed: false });
          await nap(backoff);
          backoff = Math.min(backoff * 1.5, 8000);
        }
      }
    } finally {
      window.clearTimeout(slow);
    }
  }, [nap]);

  useEffect(() => {
    installActivityTracking();
    void load();
    const off = onUnauthorized(() => setBoot({ phase: "login" }));
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      off();
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, [load]);

  const ensureReady = useCallback(async (): Promise<boolean> => {
    if (engineReady.current) return true;
    const startedAt = Date.now();
    const slow = window.setTimeout(() => setWake({ startedAt, failed: false }), 400);
    try {
      for (let attempt = 0; attempt < 12; attempt++) {
        try {
          const status = await api.ready(20);
          if (status.ready) {
            engineReady.current = true;
            setWake(null);
            return true;
          }
          if (status.state === "error") break;
        } catch (error) {
          if (!isTransient(error)) break;
          await nap(1500);
        }
        setWake({ startedAt, failed: false });
      }
      const ok = await new Promise<boolean>((resolve) => {
        setWake({ startedAt, failed: true });
        retryWake.current = () => {
          setWake(null);
          engineReady.current = false;
          void ensureReady().then(resolve);
        };
      });
      return ok;
    } finally {
      window.clearTimeout(slow);
    }
  }, [nap]);

  const showToast = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast((current) => (current === message ? null : current)), 4000);
  }, []);

  const updateSettings = useCallback(async (patch: Partial<Settings>) => {
    const res = await api.saveSettings(patch);
    setSettings(res.settings);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch (error) {
      // 401: the server no longer knows this session, so the player is signed out already.
      // Anything else leaves the cookie alive; pretending otherwise would sign them back in on reload.
      if (!(error instanceof ApiError && error.status === 401)) {
        showToast(t(error instanceof NetworkError ? "error.network" : "error.generic"));
        return;
      }
    }
    setBoot({ phase: "login" });
  }, [showToast]);

  const { needRefresh: [needRefresh], updateServiceWorker } = useRegisterSW();

  const context = useMemo<AppContextValue | null>(() => {
    if (boot.phase !== "ready" || !settings) return null;
    return { me: boot.me, config, settings, updateSettings, ensureReady, toast: showToast, logout };
  }, [boot, config, settings, updateSettings, ensureReady, showToast, logout]);

  return (
    <>
      {boot.phase === "login" && <LoginScreen forbidden={boot.forbidden} />}
      {context && (
        <AppContext.Provider value={context}>
          <div className="shell" key={language}>
            {!FULLSCREEN.has(route.name) && <Rail route={route} />}
            <Screen route={route} />
          </div>
          <XpToast />
        </AppContext.Provider>
      )}
      {wake && (
        <WakeCard
          startedAt={wake.startedAt}
          failed={wake.failed}
          online={online}
          onRetry={() => {
            if (wake.failed) {
              retryWake.current();
              return;
            }
            setWake((current) => current && { ...current, startedAt: Date.now() });
            nudge.current();
          }}
        />
      )}
      {!online && !wake && (
        <div className="toast notice" role="status">
          {t("pwa.offline")}
        </div>
      )}
      {toast && online && (
        <div className="toast notice" role="status">
          {toast}
        </div>
      )}
      {needRefresh && (
        <div className="toast notice" role="status">
          <span>{t("pwa.update")}</span>
          <button type="button" className="btn btn--quiet" onClick={() => void updateServiceWorker(true)}>
            {t("pwa.reload")}
          </button>
        </div>
      )}
    </>
  );
}

function Rail({ route }: { route: Route }) {
  const current = (names: Route["name"][]) => (names.includes(route.name) ? "page" : undefined);
  return (
    <nav className="rail" aria-label={t("nav.main")}>
      <a className="rail__brand" {...linkProps(paths.home())}>
        <Logo />
        <span>{t("app.name")}</span>
      </a>
      <ul className="rail__tabs">
        <li>
          <a className="tab tab--play" aria-current={current(["home", "setup"])} {...linkProps(paths.home())}>
            {t("nav.play")}
          </a>
        </li>
        <li>
          <a className="tab tab--games" aria-current={current(["games"])} {...linkProps(paths.games())}>
            {t("nav.games")}
          </a>
        </li>
        <li>
          <a className="tab tab--train" aria-current={current(["training", "lessons"])} {...linkProps(paths.training())}>
            {t("nav.training")}
          </a>
        </li>
        <li>
          <a className="tab tab--profile" aria-current={current(["profile"])} {...linkProps(paths.profile())}>
            {t("nav.profile")}
          </a>
        </li>
      </ul>
      <span className="rail__spacer" />
      <a className="tab tab--settings" aria-current={current(["settings", "about"])} aria-label={t("nav.settings")} {...linkProps(paths.settings())}>
        <IconCog />
      </a>
    </nav>
  );
}

function Screen({ route }: { route: Route }) {
  switch (route.name) {
    case "home":
      return <HomeScreen />;
    case "setup":
      return <SetupScreen mode={route.mode} />;
    case "games":
      return <GamesScreen />;
    case "game":
      return <GameScreen key={route.id} gameId={route.id} />;
    case "review":
      return <ReviewScreen key={route.id} gameId={route.id} initialPly={route.ply} />;
    case "profile":
      return <ProfileScreen />;
    case "training":
      return <TrainingScreen />;
    case "drill":
      return <DrillScreen key={route.id} id={route.id} />;
    case "puzzle":
      return <PuzzleScreen key={`${route.id}:${route.mode}`} source={{ kind: "id", id: route.id, mode: route.mode }} />;
    case "practice":
      return <PuzzleScreen key={`free:${route.motif ?? ""}`} source={{ kind: "free", motif: route.motif }} />;
    case "position":
      return <PositionScreen />;
    case "rush":
      return <RushScreen autostart={route.minutes} />;
    case "lessons":
      return <LessonsScreen />;
    case "lesson":
      return <LessonScreen key={route.id} id={route.id} />;
    case "settings":
      return <SettingsScreen />;
    case "about":
      return <AboutScreen />;
    default:
      return (
        <main className="page">
          <p className="empty">{t("error.not_found")}</p>
          <a className="btn btn--quiet" {...linkProps(paths.home())}>
            {t("nav.home")}
          </a>
        </main>
      );
  }
}
