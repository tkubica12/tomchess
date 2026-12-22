import { describe, expect, it } from "vitest";
import { czechSanToFigurine, parseCoachText, splitMoveNumber } from "./coachText";

const moves = (text: string) => parseCoachText(text).filter((s) => s.kind === "move").map((s) => (s.kind === "move" ? s.san : ""));

describe("czechSanToFigurine", () => {
  it("maps Czech piece letters to figurines", () => {
    expect(czechSanToFigurine("Jf3")).toBe("♘\uFE0Ef3");
    expect(czechSanToFigurine("Sxc4+")).toBe("♗\uFE0Exc4+");
    expect(czechSanToFigurine("Dd1#")).toBe("♕\uFE0Ed1#");
    expect(czechSanToFigurine("Vae1")).toBe("♖\uFE0Eae1");
    expect(czechSanToFigurine("Kg1")).toBe("♔\uFE0Eg1");
  });

  it("keeps pawn moves and converts promotions", () => {
    expect(czechSanToFigurine("exd5")).toBe("exd5");
    expect(czechSanToFigurine("e8=D")).toBe("e8=♕\uFE0E");
    expect(czechSanToFigurine("bxa1=J+")).toBe("bxa1=♘\uFE0E+");
  });

  it("normalises castling", () => {
    expect(czechSanToFigurine("O-O")).toBe("O-O");
    expect(czechSanToFigurine("0-0-0")).toBe("O-O-O");
  });

  it("also accepts English letters", () => {
    expect(czechSanToFigurine("Nf3")).toBe("♘\uFE0Ef3");
  });
});

describe("parseCoachText", () => {
  it("finds moves inside Czech prose", () => {
    const text = "Po 12. Jf3 hrozilo Sxc4+, lepší bylo exd5 a pak O-O.";
    expect(moves(text)).toEqual(["♘\uFE0Ef3", "♗\uFE0Exc4+", "exd5", "O-O"]);
    expect(parseCoachText(text).map((s) => (s.kind === "text" ? s.text : s.raw)).join("")).toBe(text);
  });

  it("ignores words, numbers and squares glued to letters", () => {
    expect(moves("Věž stojí na sloupci e a Dáma 2 kroky, skóre 1-0, Ve3x")).toEqual([]);
    expect(moves("Kód A1 a b12 nejsou tahy")).toEqual([]);
  });

  it("handles punctuation and quotes around moves", () => {
    expect(moves("„Jxe5!“ (a e8=D)")).toEqual(["♘\uFE0Exe5", "e8=♕\uFE0E"]);
  });

  it("tolerates move numbers bound by a no-break space", () => {
    expect(moves("Po 4.\u00a0Jxe5 a 4…\u00a0Jf6 je to vyrovnané.")).toEqual(["♘\uFE0Exe5", "♘\uFE0Ef6"]);
  });

  it("reads bare squares as pawn moves only after a move number or another move", () => {
    expect(moves("Po 9.\u00a0d5 Sf6 10.\u00a0Ve1 h6 a 13…\u00a0h6")).toEqual(["d5", "♗\uFE0Ef6", "♖\uFE0Ee1", "h6", "h6"]);
    expect(moves("Jezdec z g5 míří na diagonálu h5–f7, mat hrozí na h7.")).toEqual([]);
    const text = "Jezdec z g5 a pak 14.\u00a0Dh5.";
    expect(parseCoachText(text).map((s) => (s.kind === "text" ? s.text : s.raw)).join("")).toBe(text);
  });

  it("returns plain text unchanged", () => {
    expect(parseCoachText("Dobře hráno.")).toEqual([{ kind: "text", text: "Dobře hráno." }]);
  });
});

describe("splitMoveNumber", () => {
  it("splits white and black move numbers off the text before a move", () => {
    expect(splitMoveNumber("Pak přišlo 19. ")).toEqual(["Pak přišlo ", "19. "]);
    expect(splitMoveNumber("a pak 5… ")).toEqual(["a pak ", "5… "]);
    expect(splitMoveNumber("after 5... ")).toEqual(["after ", "5... "]);
    expect(splitMoveNumber("Po 4.\u00a0")).toEqual(["Po ", "4.\u00a0"]);
  });

  it("leaves text without a move number whole", () => {
    expect(splitMoveNumber("mat hrozí na h7. ")).toEqual(["mat hrozí na h7. ", ""]);
    expect(splitMoveNumber("a pak ")).toEqual(["a pak ", ""]);
  });
});
