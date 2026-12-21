import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "../i18n";
import { figurine } from "../lib/chess";
import { numberedFigurines, tMoves } from "./CoachProse";

const plain = (html: string) => html.replace(/\u00a0/g, " ");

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
