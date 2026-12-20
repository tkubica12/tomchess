import { createContext, useContext } from "react";
import type { AppConfig, Me, Settings } from "../api/types";

export interface AppContextValue {
  me: Me;
  config: AppConfig | null;
  settings: Settings;
  updateSettings: (patch: Partial<Settings>) => Promise<void>;
  /** Resolves once Maia and Stockfish answer; shows the wake-up card meanwhile. */
  ensureReady: () => Promise<boolean>;
  toast: (message: string) => void;
  logout: () => Promise<void>;
}

export const AppContext = createContext<AppContextValue | null>(null);

export function useApp(): AppContextValue {
  const value = useContext(AppContext);
  if (!value) throw new Error("AppContext missing");
  return value;
}
