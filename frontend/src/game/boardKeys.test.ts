import { describe, expect, it } from "vitest";
import { ARROWS, cellOf, startSquare, stepCursor } from "./boardKeys";

describe("keyboard cursor", () => {
  it("moves as the board is seen, for either side at the bottom", () => {
    expect(stepCursor("e2", ARROWS.ArrowUp, "white")).toBe("e3");
    expect(stepCursor("e2", ARROWS.ArrowRight, "white")).toBe("f2");
    expect(stepCursor("e7", ARROWS.ArrowUp, "black")).toBe("e6");
    expect(stepCursor("e7", ARROWS.ArrowRight, "black")).toBe("d7");
  });

  it("stops at the edge of the board", () => {
    expect(stepCursor("a8", ARROWS.ArrowUp, "white")).toBe("a8");
    expect(stepCursor("a8", ARROWS.ArrowLeft, "white")).toBe("a8");
    expect(stepCursor("a8", ARROWS.ArrowRight, "black")).toBe("a8");
    expect(stepCursor("a8", ARROWS.ArrowDown, "black")).toBe("a8");
    expect(stepCursor("h1", ARROWS.ArrowRight, "black")).toBe("g1");
  });

  it("places the cursor on the screen cell of the square", () => {
    expect(cellOf(startSquare("white"), "white")).toEqual({ col: 4, row: 6 });
    expect(cellOf(startSquare("black"), "black")).toEqual({ col: 3, row: 6 });
  });
});
