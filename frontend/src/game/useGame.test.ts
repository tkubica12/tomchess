import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { GameState } from "../api/types";
import { staleAfter, useGame, type GameController } from "./useGame";

const at = (revision: number) => ({ id: "g1", revision }) as GameState;

describe("revision notices between tabs", () => {
  it("re-reads the game only for a newer revision of the same game", () => {
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", at(7), false)).toBe(true);
    expect(staleAfter({ id: "g1", revision: 7 }, "g1", at(7), false)).toBe(false);
    expect(staleAfter({ id: "g2", revision: 9 }, "g1", at(7), false)).toBe(false);
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", null, false)).toBe(true);
  });

  it("does not interrupt a move on its way or trust a malformed notice", () => {
    expect(staleAfter({ id: "g1", revision: 8 }, "g1", at(7), true)).toBe(false);
    expect(staleAfter("g1", "g1", at(7), false)).toBe(false);
    expect(staleAfter(null, "g1", at(7), false)).toBe(false);
  });
});

describe("game connection recovery", () => {
  const fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  const start = {
    id: "g1", revision: 1, mode: "rated", status: "active", turn: "white", humanColor: "white",
    bot: { status: "idle" }, opponent: { id: "test", engine: "fake", label: "", description: "" },
    timeControl: { initialMs: 600_000, incrementMs: 5000, label: "10+5" },
    fen, startFen: fen, moves: [], check: false, result: null, drawClaim: null, paused: false,
    canAbort: true, canTakeback: false, coachComments: false, createdAt: 100_000, endedAt: null, source: null, analysis: null,
    clock: { whiteMs: 600_000, blackMs: 600_000, running: "white", serverNow: 100_000 },
  } satisfies GameState;
  const thinking = { ...start, revision: 2, turn: "black", bot: { status: "thinking" } } satisfies GameState;
  const replied = { ...start, revision: 3 };

  function stall<T>(signal: AbortSignal, value: T, ms = 20_000): Promise<T> {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => resolve(value), ms);
      signal.addEventListener("abort", () => {
        clearTimeout(timer);
        reject(signal.reason);
      }, { once: true });
    });
  }

  describe("move and poll deadlines", () => {
    let root: Root;
    let game: GameController;
    const fetchMock = vi.fn<(url: string, options: RequestInit) => Promise<Response>>();
    const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

    function mount(initial: GameState) {
      function Probe() {
        game = useGame(initial.id, initial);
        return null;
      }
      act(() => root.render(createElement(Probe)));
    }

    beforeEach(() => {
      vi.useFakeTimers();
      vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
      vi.stubGlobal("fetch", fetchMock.mockReset());
      root = createRoot(document.createElement("div"));
    });

    afterEach(() => {
      act(() => root.unmount());
      vi.unstubAllGlobals();
      vi.useRealTimers();
    });

    it.each(["before save", "after save", "body"] as const)("recovers from a 20 s stall: %s", async (phase) => {
      fetchMock.mockImplementationOnce(async (_, { signal }) => {
        const response = Response.json(thinking);
        if (phase === "body") {
          response.json = () => stall(signal!, thinking);
          return response;
        }
        return stall(signal!, response);
      });
      if (phase === "before save") fetchMock.mockResolvedValueOnce(Response.json(thinking));
      fetchMock.mockImplementation(async () => Response.json(replied));
      mount(start);
      await advance(1000);
      act(() => game.move("d2d4"));
      expect(game.pending).not.toBeNull();
      await advance(2000);
      expect(game.reconnecting).toBe(true);
      await advance(250);
      expect(game.state?.revision).toBe(3);
      expect(game.pending).toBeNull();
      expect(game.reconnecting).toBe(false);
      await advance(17_750);
      expect(game.state?.revision).toBe(3);
      const posts = fetchMock.mock.calls.filter(([, options]) => options.method === "POST");
      expect(posts).toHaveLength(2);
      expect(JSON.parse(String(posts[0][1].body))).toEqual({
        expectedRevision: 1, requestId: expect.any(String), uci: "d2d4",
      });
      expect(posts[1][1].body).toBe(posts[0][1].body);
      expect(posts[0][1].signal?.aborted).toBe(true);
    });

    it("allows a slow but working connection to complete on retry", async () => {
      fetchMock.mockImplementation((_, { signal }) => stall(signal!, Response.json(replied), 3000));
      mount(start);
      act(() => game.move("d2d4"));
      await advance(5250);
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(game.state?.revision).toBe(3);
      expect(game.pending).toBeNull();
      expect(game.reconnecting).toBe(false);
    });

    it("retries a stalled poll without treating its deadline as unmount", async () => {
      fetchMock.mockImplementationOnce((_, { signal }) => stall(signal!, Response.json(thinking)))
        .mockResolvedValueOnce(Response.json(replied));
      mount(thinking);
      await advance(6000);
      expect(game.reconnecting).toBe(true);
      await advance(1000);
      expect(game.state?.revision).toBe(3);
      expect(game.reconnecting).toBe(false);
    });

    it("adopts the server position instead of resending a rejected move", async () => {
      fetchMock.mockResolvedValueOnce(Response.json({ error: "stale_revision", state: replied }, { status: 409 }));
      mount(start);
      await act(async () => game.move("d2d4"));
      await advance(3000);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(game.state?.revision).toBe(3);
      expect(game.pending).toBeNull();
      expect(game.notice).not.toBeNull();
    });

    it("wakes a retry on reconnect instead of refreshing over a pending move", async () => {
      fetchMock.mockRejectedValueOnce(new TypeError("offline")).mockResolvedValueOnce(Response.json(replied));
      mount(start);
      await act(async () => game.move("d2d4"));
      expect(game.reconnecting).toBe(true);
      await act(async () => { window.dispatchEvent(new Event("online")); });
      expect(game.pending).toBeNull();
      expect(game.state?.revision).toBe(3);
      expect(fetchMock.mock.calls.map(([, options]) => options.method)).toEqual(["POST", "POST"]);
    });

    it.each(["sending", "backoff"])("stops sending on navigation during %s", async (phase) => {
      if (phase === "sending") fetchMock.mockImplementationOnce((_, { signal }) => stall(signal!, Response.json(thinking)));
      else fetchMock.mockRejectedValueOnce(new TypeError("offline"));
      mount(start);
      await act(async () => game.move("d2d4"));
      act(() => root.render(null));
      if (phase === "sending") expect(fetchMock.mock.calls[0][1].signal?.aborted).toBe(true);
      await advance(21_000);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
  });
});
