import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Analysis } from "../api/types";
import { setLanguage } from "../i18n";
import { figurine } from "../lib/chess";
import { CoachProse, numberedFigurines, tMoves } from "./CoachProse";
import { MoveCard } from "./MoveCard";
import { PositionFacts } from "./EvalBar";
import { EvalGraph } from "./EvalGraph";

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

  it.each(["cs", "en"] as const)("announces the live branch, not the game cursor, in %s", (lang) => {
    setLanguage(lang);
    const render = (branch?: number | null, player: "white" | "black" = "white") => plain(renderToStaticMarkup(
      <EvalGraph values={[0.96, 0.07]} markers={[]} current={1} onSeek={() => {}} player={player}
        move={branch === undefined ? "10. Qb6" : "10. Qxh8"} branch={branch} />,
    )).replace(" %", "%");
    expect(render()).toMatch(/aria-valuetext="10\. Qb6: [^"]+7%"/);
    expect(render(0.96)).toContain(lang === "cs" ? "Odbočka 10. Qxh8: tvoje vyhlídky 96%" : "Variation 10. Qxh8: your outlook 96%");
    expect(render(0.96, "black")).toMatch(/Qxh8: [^"]+4%"/);
    expect(render(null)).not.toMatch(/Qb6|7%|96%/);
    expect(render(0)).toMatch(/Qxh8: [^"]+0%"/);
    expect(render()).not.toContain("Qxh8");
  });

  it("shows the variation at the same ply without changing the game curve or leaking stale marks", () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.stubGlobal("ResizeObserver", class {
      observe() {}
      disconnect() {}
    });
    vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(400);
    vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(72);
    const el = document.createElement("div");
    const root = createRoot(el);
    const render = (branch?: number | null) => act(() => root.render(
      <EvalGraph values={[0.96, 0.07, 0.92]} markers={[{ ply: 0, cls: "blunder" }]} current={1}
        onSeek={() => {}} player="white" move="10." branch={branch} />,
    ));
    try {
      render();
      const curve = el.querySelector(".graph__curve")?.getAttribute("d");
      const mark = el.querySelector(".graph__mark--on");
      expect(Number(mark?.getAttribute("cy"))).toBeCloseTo(63.52);
      render(0.96);
      const dot = el.querySelector(".graph__branch");
      expect(dot?.getAttribute("cx")).toBe(mark?.getAttribute("cx"));
      expect(Number(dot?.getAttribute("cy"))).toBeCloseTo(6.56);
      expect(el.querySelector(".graph__mark--on")).toBeNull();
      expect(el.querySelector(".graph__curve")?.getAttribute("d")).toBe(curve);
      render(null);
      expect(el.querySelector(".graph__branch, .graph__mark--on")).toBeNull();
      render();
      expect(el.querySelector(".graph__branch")).toBeNull();
      expect(el.querySelector(".graph__mark--on")).toBe(mark);
    } finally {
      act(() => root.unmount());
      vi.restoreAllMocks();
      vi.unstubAllGlobals();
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

describe("CoachProse", () => {
  afterEach(() => setLanguage("cs"));

  it("puts the habit label only on a lesson's second paragraph", () => {
    const one = renderToStaticMarkup(<CoachProse text={{ text: "Obsazuješ střed.", variants: [] }} lesson />);
    expect(one).not.toContain("Pro příště:");
    const two = renderToStaticMarkup(<CoachProse text={{ text: "Obsazuješ střed.\n\nZapoj jezdce.", variants: [] }} lesson />);
    expect(two.split("Pro příště:")).toHaveLength(2);
    expect(two.indexOf("Pro příště:")).toBeGreaterThan(two.indexOf("Obsazuješ střed."));
  });

  it("offers to show an anchored paragraph's move on the board", () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const text = { text: "Začátek byl dobrý.\n\nPak přišla chyba.\n\nKonec.", variants: [], anchors: [{ paragraph: 1, ply: 17 }] };
    expect(renderToStaticMarkup(<CoachProse text={text} />)).not.toContain("prose__anchor");
    const shown: number[] = [];
    const el = document.createElement("div");
    const root = createRoot(el);
    try {
      act(() => root.render(<CoachProse text={text} onShowMove={(ply) => shown.push(ply)} activePly={16} />));
      const buttons = el.querySelectorAll<HTMLButtonElement>(".prose__anchor");
      expect(buttons).toHaveLength(1);
      expect(buttons[0].textContent).toBe("Ukázat na šachovnici");
      expect(buttons[0].previousElementSibling?.textContent).toBe("Pak přišla chyba.");
      expect(buttons[0].getAttribute("aria-pressed")).toBe("false");
      act(() => buttons[0].click());
      expect(shown).toEqual([17]);
      act(() => root.render(<CoachProse text={text} onShowMove={(ply) => shown.push(ply)} activePly={17} />));
      expect(buttons[0].getAttribute("aria-pressed")).toBe("true");
    } finally {
      act(() => root.unmount());
      vi.unstubAllGlobals();
    }
  });

  it("keeps a move number on the line of its move", () => {
    const html = renderToStaticMarkup(<CoachProse text={{ text: "Pak přišlo 19. Dc4# a po 5… Jf6 nic.", variants: [] }} />);
    const numbered = [...html.matchAll(/<span class="prose__numbered">(.*?)<span class="san san--chip[^"]*">(.*?)<\/span><\/span>/g)];
    expect(numbered.map((m) => plain(m[1]))).toEqual(["19. ", "5… "]);
    expect(numbered.map((m) => m[2])).toEqual([figurine("Qc4#"), figurine("Nf6")]);
    expect(plain(html)).toContain("Pak přišlo <span");
  });
});