import { describe, expect, it } from "vitest";
import { ACTIVITY_WINDOW_MS, shouldBeat } from "./activity";
import { parseRoute } from "./router";

describe("heartbeat policy", () => {
  it("beats only while the page is visible and the player interacted recently", () => {
    expect(shouldBeat(10_000, true, 9_000)).toBe(true);
    expect(shouldBeat(10_000, false, 9_000)).toBe(false);
    expect(shouldBeat(ACTIVITY_WINDOW_MS + 1, true, 0)).toBe(false);
  });
});

describe("routes", () => {
  it("maps Czech paths", () => {
    expect(parseRoute("/")).toEqual({ name: "home" });
    expect(parseRoute("/nova", "?druh=trenink")).toEqual({ name: "setup", mode: "training" });
    expect(parseRoute("/partie/abc123def")).toEqual({ name: "game", id: "abc123def" });
    expect(parseRoute("/partie/../x")).toEqual({ name: "notFound" });
  });
});
