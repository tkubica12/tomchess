import { afterEach, expect, it, vi } from "vitest";
import { api, setSession } from "./client";

afterEach(() => vi.unstubAllGlobals());

it("refreshes the token once for a tab left open across a local restart", async () => {
  setSession({ name: "", csrfToken: "old", local: true });
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ detail: "bad_csrf" }, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ user: { local: true, csrfToken: "new" } }))
    .mockResolvedValueOnce(Response.json({ settings: { language: "en" } }));
  vi.stubGlobal("fetch", fetch);
  const result = await api.saveSettings({ language: "en" });
  expect(result.settings.language).toBe("en");
  expect(fetch.mock.calls[2][1].headers["X-CSRF-Token"]).toBe("new");
});

it("never replays a rejected write in a Google session", async () => {
  setSession({ name: "", csrfToken: "old" });
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: "bad_csrf" }, { status: 403 }));
  vi.stubGlobal("fetch", fetch);
  await expect(api.saveSettings({ theme: "dark" })).rejects.toMatchObject({ code: "bad_csrf" });
  expect(fetch).toHaveBeenCalledTimes(1);
});
