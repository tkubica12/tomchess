import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ReviewMoveList } from "./ReviewMoveList";

const list = (sans: string[], startPly: number) =>
  renderToStaticMarkup(
    <ReviewMoveList
      sans={sans}
      classes={sans.map(() => null)}
      startPly={startPly}
      firstMoveNumber={1}
      current={-1}
      onSelect={() => undefined}
    />,
  );

describe("ReviewMoveList", () => {
  it("writes 1. … before Black's first move only when the game starts with Black to move", () => {
    const blackFirst = list(["c5", "Nf3", "d6"], 1);
    expect(blackFirst.match(/rmoves__cell--skip/g)).toHaveLength(1);
    expect(blackFirst).not.toContain("rmoves__cell--blank");

    const endsOnWhite = list(["e4", "c5", "Nf3"], 0);
    expect(endsOnWhite).not.toContain("rmoves__cell--skip");
    expect(endsOnWhite).toContain("rmoves__cell--blank");
  });
});
