import { describe, expect, it } from "vitest";
import { areaPath, graphPoints, linePath, plyForX, sliderKey, xForPly, yForValue } from "./graph";

describe("graph geometry", () => {
  it("spreads plies across the width", () => {
    expect(xForPly(0, 11, 200)).toBe(0);
    expect(xForPly(5, 11, 200)).toBe(100);
    expect(xForPly(10, 11, 200)).toBe(200);
    expect(xForPly(3, 1, 200)).toBe(100);
  });

  it("puts White's advantage at the top", () => {
    expect(yForValue(1, 100)).toBe(0);
    expect(yForValue(0.5, 100)).toBe(50);
    expect(yForValue(0, 100, 4)).toBe(96);
    expect(yForValue(2, 100)).toBe(0);
  });

  it("maps a pointer back to the nearest ply", () => {
    expect(plyForX(0, 41, 400)).toBe(0);
    expect(plyForX(104, 41, 400)).toBe(10);
    expect(plyForX(-30, 41, 400)).toBe(0);
    expect(plyForX(999, 41, 400)).toBe(40);
  });

  it("builds a line and an area closed on the midline", () => {
    const points = graphPoints([0.5, 1, 0], 100, 50);
    expect(linePath(points)).toBe("M0 25 L50 0 L100 50");
    expect(areaPath(points, 25)).toBe("M0 25 L0 25 L50 0 L100 50 L100 25 Z");
    expect(areaPath([], 25)).toBe("");
  });

  it("steps the slider with the keyboard", () => {
    expect(sliderKey("ArrowRight", 3, 10)).toBe(4);
    expect(sliderKey("ArrowLeft", 0, 10)).toBe(0);
    expect(sliderKey("End", 3, 10)).toBe(9);
    expect(sliderKey("PageUp", 3, 10)).toBe(9);
    expect(sliderKey("a", 3, 10)).toBeNull();
  });
});
