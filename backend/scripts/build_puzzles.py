"""Build the bundled puzzle subset from the Lichess puzzle database (CC0).

Usage (needs the ``zstandard`` package, not a runtime dependency):

    curl -L -o lichess_db_puzzle.csv.zst https://database.lichess.org/lichess_db_puzzle.csv.zst
    python scripts/build_puzzles.py lichess_db_puzzle.csv.zst tomchess/data/puzzles.tsv.gz

Keeps popular, well-calibrated puzzles rated 400–1999 and balances them by main theme and 100-point band,
so beginners get enough mates, forks and hanging pieces at their level. Output columns:
``id fen moves rating rd themes`` (moves in UCI; the first move is the opponent's set-up move).
"""

from __future__ import annotations

import csv
import gzip
import io
import sys
from datetime import date

import zstandard

PRIMARY = (
    "mateIn1", "mateIn2", "backRankMate", "fork", "hangingPiece", "pin", "skewer", "discoveredAttack",
    "trappedPiece", "mateIn3", "deflection", "attraction", "doubleCheck", "sacrifice", "promotion",
    "pawnEndgame", "rookEndgame", "advantage", "crushing",
)
MIN_RATING, MAX_RATING = 400, 1999
MAX_RD = 80
MIN_POPULARITY = 85
MIN_PLAYS = 300
PER_BUCKET = 30


def main(src: str, dst: str) -> None:
    buckets: dict[tuple[str, int], int] = {}
    kept: list[list[str]] = []
    with open(src, "rb") as fh:
        reader = zstandard.ZstdDecompressor().stream_reader(fh)
        rows = csv.reader(io.TextIOWrapper(reader, encoding="utf-8", newline=""))
        header = next(rows)
        col = {name: i for i, name in enumerate(header)}
        for row in rows:
            rating = int(row[col["Rating"]])
            if not MIN_RATING <= rating <= MAX_RATING:
                continue
            if int(row[col["RatingDeviation"]]) > MAX_RD or int(row[col["Popularity"]]) < MIN_POPULARITY:
                continue
            if int(row[col["NbPlays"]]) < MIN_PLAYS:
                continue
            themes = row[col["Themes"]].split()
            primary = next((t for t in PRIMARY if t in themes), None)
            if primary is None:
                continue
            key = (primary, rating // 100)
            if buckets.get(key, 0) >= PER_BUCKET:
                continue
            buckets[key] = buckets.get(key, 0) + 1
            kept.append([row[col["PuzzleId"]], row[col["FEN"]], row[col["Moves"]], str(rating),
                         row[col["RatingDeviation"]], " ".join(themes)])
    kept.sort(key=lambda r: (int(r[3]), r[0]))
    with gzip.open(dst, "wt", encoding="utf-8", newline="") as out:
        out.write(f"# Lichess puzzle database (CC0), https://database.lichess.org/#puzzles, subset built {date.today()}\n")
        out.write("id\tfen\tmoves\trating\trd\tthemes\n")
        for r in kept:
            out.write("\t".join(r) + "\n")
    print(f"{len(kept)} puzzles, {len(buckets)} buckets", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
