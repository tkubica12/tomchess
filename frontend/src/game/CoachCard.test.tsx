import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import type { GameState, LiveComment } from "../api/types";
import { setLanguage } from "../i18n";
import { CoachCard } from "./CoachCard";
import { afterConfirm } from "./liveCoach";
import type { LiveCoach } from "./useLiveCoach";

const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const state = {
  startFen: START,
  moves: [
    { uci: "e2e4", san: "e4", by: "human" },
    { uci: "e7e5", san: "e5", by: "bot" },
    { uci: "f1c4", san: "Bc4", by: "human" },
  ],
} as unknown as GameState;
const plain = (html: string) => html.replace(/\u00a0/g, " ");

function card(comment: LiveComment, revealed = { hint: false, solution: false }) {
  const coach: LiveCoach = {
    enabled: true,
    toggling: false,
    thinking: null,
    comments: [{ ply: 2, uci: "f1c4", line: "e2e4 e7e5 f1c4", comment }],
    error: null,
    setEnabled: () => undefined,
    revealed,
    reveal: () => undefined,
  };
  return plain(renderToStaticMarkup(<CoachCard state={state} coach={coach} />));
}

const base = { ply: 2, uci: "f1c4", san: "Bc4", tier: "engine" as const };
const quick: LiveComment = { ...base, cls: "excellent", final: false, preliminary: true, pending: false, text: "Střelec míří na f7." };

describe("CoachCard grades", () => {
  afterEach(() => setLanguage("cs"));

  it("shows an estimate too close to call as a neutral “…” with no word and no text", () => {
    const html = card({ ...base, cls: "inaccuracy", final: false, preliminary: false, pending: true, text: "Hidden." });
    expect(html).toContain("live__grade--pending");
    expect(html).toContain("Hodnotím…");
    expect(html).not.toContain("Nepřesnost");
    expect(html).not.toContain("live__grade--inaccuracy");
    expect(html).not.toContain("Hidden.");
    setLanguage("en");
    expect(card({ ...base, cls: "inaccuracy", final: false, pending: true, text: "" })).toContain("Checking…");
  });

  it("marks a clear estimate as preliminary, and a failed confirmation keeps the mark", () => {
    const html = card(quick);
    expect(html).toContain("Výborný");
    expect(html).toContain("předběžně");
    expect(html).toContain("Střelec míří na f7.");
    expect(card(afterConfirm(quick, null))).toContain("předběžně");
    expect(card(afterConfirm(quick, { ...quick, unconfirmed: true }))).toContain("předběžně");
    const confirmed = card(afterConfirm(quick, { ...quick, cls: "good", final: true, preliminary: false }));
    expect(confirmed).toContain("Dobrý");
    expect(confirmed).not.toContain("předběžně");
    setLanguage("en");
    expect(card(quick)).toContain("preliminary");
  });

  it("writes the solution in words, with its moves in notation under them", () => {
    const comment: LiveComment = {
      ...base,
      cls: "miss",
      final: true,
      text: "",
      prompt: {
        question: "Vidíš, jak šlo dát mat?",
        hint: "Podívej se na pěšce na f7.",
        hintSquares: ["f7"],
        solution: { text: "Dáma vezme pěšce na f7 a je to mat.", line: "4. Dxf7#", moves: ["h5f7"], san: ["Qxf7#"], fen: START },
      },
    };
    expect(card(comment)).not.toContain("Dáma vezme pěšce");
    const html = card(comment, { hint: false, solution: true });
    expect(html).toContain("Dáma vezme pěšce na f7 a je to mat.");
    expect(html).toMatch(/live__line.*xf7#/);
  });
});
