import { useEffect, useState } from "react";
import type { MotifCode } from "../api/types";

export type Route =
  | { name: "home" }
  | { name: "setup"; mode?: "rated" | "training" }
  | { name: "games" }
  | { name: "game"; id: string }
  | { name: "review"; id: string; ply?: number }
  | { name: "profile" }
  | { name: "training" }
  | { name: "drill"; id: string }
  | { name: "puzzle"; id: string; mode: "training" | "daily" }
  | { name: "practice"; motif?: MotifCode }
  | { name: "rush"; minutes?: 3 | 5 }
  | { name: "position" }
  | { name: "lessons" }
  | { name: "lesson"; id: string }
  | { name: "settings" }
  | { name: "about" }
  | { name: "notFound" };

export function parseRoute(pathname: string, search = ""): Route {
  const path = pathname.replace(/\/+$/, "") || "/";
  if (path === "/") return { name: "home" };
  if (path === "/nova") {
    const mode = new URLSearchParams(search).get("druh");
    return { name: "setup", mode: mode === "trenink" ? "training" : mode === "ostra" ? "rated" : undefined };
  }
  if (path === "/partie") return { name: "games" };
  const game = /^\/partie\/([A-Za-z0-9_-]{4,64})$/.exec(path);
  if (game) return { name: "game", id: game[1] };
  const review = /^\/partie\/([A-Za-z0-9_-]{4,64})\/rozbor$/.exec(path);
  if (review) {
    const tah = new URLSearchParams(search).get("tah");
    const ply = tah !== null && /^\d{1,4}$/.test(tah) ? Number(tah) : undefined;
    return ply === undefined ? { name: "review", id: review[1] } : { name: "review", id: review[1], ply };
  }
  if (path === "/profil") return { name: "profile" };
  if (path === "/trenink") return { name: "training" };
  if (path === "/trenink/pozice") return { name: "position" };
  if (path === "/trenink/zavod") {
    const minutes = new URLSearchParams(search).get("min");
    return minutes === "3" || minutes === "5" ? { name: "rush", minutes: Number(minutes) as 3 | 5 } : { name: "rush" };
  }
  if (path === "/trenink/ulohy") {
    const motif = new URLSearchParams(search).get("tema");
    return motif && /^[a-z_]{2,40}$/.test(motif) ? { name: "practice", motif: motif as MotifCode } : { name: "practice" };
  }
  const drill = /^\/trenink\/chyba\/([A-Za-z0-9_:%.-]{1,160})$/.exec(path);
  if (drill) return { name: "drill", id: safeDecode(drill[1]) };
  const puzzle = /^\/trenink\/uloha\/([A-Za-z0-9_-]{1,64})$/.exec(path);
  if (puzzle) return { name: "puzzle", id: puzzle[1], mode: new URLSearchParams(search).get("mode") === "daily" ? "daily" : "training" };
  if (path === "/lekce") return { name: "lessons" };
  const lesson = /^\/lekce\/([A-Za-z0-9_-]{1,80})$/.exec(path);
  if (lesson) return { name: "lesson", id: lesson[1] };
  if (path === "/nastaveni") return { name: "settings" };
  if (path === "/o-aplikaci") return { name: "about" };
  return { name: "notFound" };
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export const paths = {
  home: () => "/",
  setup: (mode?: "rated" | "training") => (mode ? `/nova?druh=${mode === "training" ? "trenink" : "ostra"}` : "/nova"),
  games: () => "/partie",
  game: (id: string) => `/partie/${id}`,
  review: (id: string, ply?: number) => (ply === undefined ? `/partie/${id}/rozbor` : `/partie/${id}/rozbor?tah=${ply}`),
  profile: () => "/profil",
  training: () => "/trenink",
  drill: (id: string) => `/trenink/chyba/${encodeURIComponent(id)}`,
  puzzle: (id: string, mode: "training" | "daily" = "training") =>
    `/trenink/uloha/${encodeURIComponent(id)}${mode === "daily" ? "?mode=daily" : ""}`,
  practice: (motif?: MotifCode) => (motif ? `/trenink/ulohy?tema=${motif}` : "/trenink/ulohy"),
  position: () => "/trenink/pozice",
  rush: (minutes?: 3 | 5) => (minutes ? `/trenink/zavod?min=${minutes}` : "/trenink/zavod"),
  lessons: () => "/lekce",
  lesson: (id: string) => `/lekce/${encodeURIComponent(id)}`,
  settings: () => "/nastaveni",
  about: () => "/o-aplikaci",
};

const listeners = new Set<() => void>();

export function navigate(to: string, options: { replace?: boolean } = {}): void {
  if (to === window.location.pathname + window.location.search) return;
  if (options.replace) window.history.replaceState(null, "", to);
  else window.history.pushState(null, "", to);
  listeners.forEach((listener) => listener());
  window.scrollTo({ top: 0 });
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname, window.location.search));
  useEffect(() => {
    const update = () => setRoute(parseRoute(window.location.pathname, window.location.search));
    listeners.add(update);
    window.addEventListener("popstate", update);
    return () => {
      listeners.delete(update);
      window.removeEventListener("popstate", update);
    };
  }, []);
  return route;
}

/** Same-origin link that navigates without a full reload. */
export function linkProps(to: string) {
  return {
    href: to,
    onClick: (event: React.MouseEvent<HTMLAnchorElement>) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(to);
    },
  };
}
