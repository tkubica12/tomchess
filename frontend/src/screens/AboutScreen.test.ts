import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "../i18n";
import { versionLine } from "./AboutScreen";

describe("versionLine", () => {
  afterEach(() => setLanguage("cs"));

  it("shows one release when the web app and the API agree or the API doesn't say", () => {
    expect(versionLine("0.3.0", "0.3.0")).toBe("Verze 0.3.0");
    expect(versionLine("0.3.0", undefined)).toBe("Verze 0.3.0");
  });

  it("shows both releases while they differ", () => {
    expect(versionLine("0.3.0", "0.2.0")).toBe("Aplikace 0.3.0 · server 0.2.0");
    setLanguage("en");
    expect(versionLine("0.3.1", "0.3.0")).toBe("App 0.3.1 · server 0.3.0");
  });

  it("is built into the bundle from package.json", () => {
    expect(__APP_VERSION__).toMatch(/^\d+\.\d+\.\d+$/);
  });
});
