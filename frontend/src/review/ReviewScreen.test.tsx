import { act } from "react";
import { createRoot } from "react-dom/client";
import { INITIAL_FEN } from "chessops/fen";
import { expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { BoardProps } from "../game/Board";
import { play } from "../lib/chess";
import { ReviewScreen } from "./ReviewScreen";

const afterE4 = play(INITIAL_FEN, ["e2e4"]);
const moves = [
  { uci: "e2e4", san: "e4", by: "bot", cls: "good" },
  {
    uci: "e7e5", san: "e5", by: "human", cls: "good",
    better: { id: "1-better", label: "Sicilian", fen: afterE4, moves: ["c7c5", "g1f3"], san: ["c5", "Nf3"] },
  },
];
const data = {
  status: "done",
  game: {
    id: "g1", status: "finished", startFen: INITIAL_FEN, moves, humanColor: "black", createdAt: 0,
    opponent: { id: "maia-800", label: "Maia" },
  },
  analysis: {
    moves, positions: [], keyMoments: [], coach: { status: "disabled" },
    accuracy: { white: null, black: null }, counts: { white: {}, black: {} },
  },
};

vi.mock("./useReview", () => ({ useReview: () => ({ data }) }));
vi.mock("../app/context", () => ({ useApp: () => ({}) }));
vi.mock("../game/Board", () => ({
  Board: ({ fen, onMove }: BoardProps) => (
    <div data-fen={fen}>
      <button id="d2d4" onClick={() => onMove?.("d2", "d4")}>d4</button>
      <button id="g1f3" onClick={() => onMove?.("g1", "f3")}>Nf3</button>
    </div>
  ),
}));

it.each(["d2d4", "g1f3"])("playing %s in a suggested line starts a game that returns to the point of divergence", async (uci) => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  vi.stubGlobal("ResizeObserver", class {
    observe() {}
    disconnect() {}
  });
  vi.spyOn(api, "branchComment").mockResolvedValue({ ply: 0, uci: "c7c5", san: "c5", cls: "good", text: "", tier: "fast" });
  const el = document.createElement("div");
  const root = createRoot(el);
  const board = () => el.querySelector("[data-fen]")?.getAttribute("data-fen");
  const click = (selector: string) => act(async () => el.querySelector<HTMLButtonElement>(selector)!.click());
  try {
    await act(async () => root.render(<ReviewScreen gameId="g1" />));
    expect(board()).toBe(play(afterE4, ["e7e5"]));
    await click(".rv-branch--better");
    await click(`#${uci}`);
    const alternative = play(afterE4, ["c7c5", uci]);
    expect(board()).toBe(alternative);
    expect(el.querySelector(".review__altfrom")?.textContent).toMatch(/e4/);
    await click(".review__altback");
    expect(board()).toBe(afterE4);

    await click(".rmoves__cell:last-child");
    await click(".review__resume");
    expect(board()).toBe(alternative);
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(board()).toBe(afterE4);
  } finally {
    act(() => root.unmount());
    window.localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
});
