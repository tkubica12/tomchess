import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import type { Analysis } from "../api/types";
import { setLanguage } from "../i18n";
import { figurine } from "../lib/chess";
import { numberedFigurines, tMoves } from "./CoachProse";
import { MoveCard } from "./MoveCard";
import { PositionFacts } from "./EvalBar";

const plain = (html: string) => html.replace(/\u00a0/g, " ");

describe("MoveCard explanations", () => {
  afterEach(() => setLanguage("cs"));

  it.each(["cs", "en"] as const)("shows one %s lesson with replay behind a disclosure, not a second request", (lang) => {
    setLanguage(lang);
    const move = { uci: "e2e4", san: "e4", by: "human" as const, spentMs: null, clockMs: null };
    const fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const line = { id: "0-mine", label: "", fen, moves: [move.uci], san: [move.san] };
    const shared = lang === "cs" ? "Obsazuješ střed." : "You take the centre.";
    const explanation = { text: `${shared}\n\n${lang === "cs" ? "Zapoj jezdce." : "Bring out a knight."}`, variants: [line] };
    const analysis: Analysis = {
      version: 1, gameRevision: 1, engine: { stockfish: "test", depth: 15 }, positions: [],
      moves: [{ ...move, ply: 0, color: "white", cls: "best", forced: false, missedMate: null, loss: 0,
        accuracy: 100, epBefore: 0.5, epAfter: 0.5, best: null, reasons: [], mine: line,
        better: null, human: null, refutation: null }],
      accuracy: { white: 100, black: null }, counts: { white: {}, black: {} }, keyMoments: [], opening: null,
      coach: { status: "pending", moments: { "0": explanation } },
    };
    const render = () => renderToStaticMarkup(
      <MoveCard analysis={analysis} moves={[move]} fens={[fen]} index={0} activeBranch={null} activeVariantId={null}
        branchStep={null} onBranch={() => {}} onBack={() => {}}
        onShowCoachLine={() => {}} onTry={() => {}} />,
    );
    const action = lang === "cs" ? "Vysvětlit tah" : "Explain move";
    const prepared = render();
    analysis.coach.preparing = [0];
    for (const html of [prepared, render()]) {
      expect(html.split(shared)).toHaveLength(2);
      expect(html).toContain(lang === "cs" ? "Pro příště:" : "Next time:");
      expect(html).toMatch(/<details class="rv-branches"><summary>.*rv-branch--mine.*prose__lines.*<\/details>/);
      expect(html).not.toContain(action);
      expect(html).not.toContain(lang === "cs" ? "Vysvětli víc" : "Explain more");
      expect(html).not.toContain("50");
    }
  });

  it("uses Black's outlook, not WDL or the recorded timeout, and clears stale evaluations", () => {
    const fen = "rnbqkb1r/1p3ppp/p3pn2/2pp4/3PP3/2NB1N2/PPP2PPP/R1BQK2R b KQkq - 0 6";
    const result = { winner: "black" as const, score: "0–1", reason: "timeout", at: 0 };
    const html = plain(renderToStaticMarkup(
      <PositionFacts player="black" fen={fen} result={result} ev={{ cp: -33, mate: null, wdl: [0, 930, 70] }} />,
    ));
    expect(html).toContain("Materiál <strong>0</strong>");
    expect(html).toContain("Vyhlídky <strong>53 %</strong>");
    expect(html).toContain("nejde o předpověď");
    expect(html).toContain("0–1");
    expect(html).not.toContain("7 %");
    const pending = renderToStaticMarkup(<PositionFacts player="black" fen={fen} result={null} ev={null} />);
    expect(pending).toContain("Vyhlídky <strong>–</strong>");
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
