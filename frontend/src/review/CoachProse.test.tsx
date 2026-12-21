import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import type { Analysis } from "../api/types";
import { setLanguage } from "../i18n";
import { figurine } from "../lib/chess";
import { numberedFigurines, tMoves } from "./CoachProse";
import { MoveCard } from "./MoveCard";
import type { CoachEntry } from "./model";

const plain = (html: string) => html.replace(/\u00a0/g, " ");

describe("MoveCard explanations", () => {
  afterEach(() => setLanguage("cs"));

  it.each(["cs", "en"] as const)("replaces the summary only when the longer %s explanation arrives", (lang) => {
    setLanguage(lang);
    const move = { uci: "e2e4", san: "e4", by: "human" as const, spentMs: null, clockMs: null };
    const fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const line = { id: "0-mine", label: "", fen, moves: [move.uci], san: [move.san] };
    const shared = lang === "cs" ? "Obsazuješ střed." : "You take the centre.";
    const short = { text: shared, variants: [line] };
    const more = { text: `${shared} ${lang === "cs" ? "Sleduj odpověď." : "Watch the reply."}`, variants: [line] };
    const analysis: Analysis = {
      version: 1, gameRevision: 1, engine: { stockfish: "test", depth: 15 }, positions: [],
      moves: [{ ...move, ply: 0, color: "white", cls: "best", forced: false, missedMate: null, loss: 0,
        accuracy: 100, epBefore: 0.5, epAfter: 0.5, best: null, reasons: [], mine: line,
        better: null, human: null, refutation: null }],
      accuracy: { white: 100, black: null }, counts: { white: {}, black: {} }, keyMoments: [], opening: null,
      coach: { status: "done", moments: { "0": short } },
    };
    const render = (coach: CoachEntry) => renderToStaticMarkup(
      <MoveCard analysis={analysis} moves={[move]} fens={[fen]} index={0} activeBranch={null} activeVariantId={null}
        branchStep={null} coach={coach} onBranch={() => {}} onBack={() => {}} onExplain={() => {}}
        onShowCoachLine={() => {}} onTry={() => {}} />,
    );
    for (const moments of [{ "0": short }, undefined]) {
      analysis.coach.moments = moments;
      expect(render({ short, loading: "more" })).toContain(shared);
      expect(render({ short, error: "retry" })).toContain(shared);
      const expanded = render({ short, more });
      expect(expanded).toContain(more.text);
      expect(expanded.split(shared)).toHaveLength(2);
      expect(expanded.match(/prose__lines/g)).toHaveLength(1);
      expect(expanded).not.toContain(lang === "cs" ? "Vysvětli víc" : "Explain more");
    }
  });
});

describe("tMoves", () => {
  afterEach(() => setLanguage("cs"));

  it("sets the asked move and the move the question named first as figurines in either language", () => {
    const [nf3, nc3] = [figurine("Nf3"), figurine("Nc3")];
    const moves = { move: nf3, after: numberedFigurines("2… e6 3. Nc3") };
    expect(moves.after).toBe(`2…\u00a0e6 3.\u00a0${nc3}`);
    setLanguage("cs");
    const cs = plain(renderToStaticMarkup(<>{tMoves("ask.checkedAfter", moves)}</>));
    expect(cs).toContain(`ptáš se na tah <span class="san">${nf3}</span> po <span class="san">2… e6 3. ${nc3}</span>.`);
    setLanguage("en");
    const en = plain(renderToStaticMarkup(<>{tMoves("ask.checkedAfter", moves)}</>));
    expect(en).toContain(`the move <span class="san">${nf3}</span> after <span class="san">2… e6 3. ${nc3}</span>.`);
  });
});
