"""Move classes, accuracy, key moments and review branches computed from engine evaluations.

All inputs are the per-position engine facts from :mod:`evaluate`; nothing here asks a language model.
Expected points (EP) for the side that moved come from the engine score on the Lichess win% curve
(a logistic of centipawns, mates count as 1 or 0). Stockfish WDL is too steep near
equality to grade beginners: +0.9 -> +0.25 would cost 0.20 EP there (a "blunder"), 0.065 here (inaccuracy).
Thresholds follow docs/requirements.md (inaccuracy 0.05, mistake 0.10, blunder 0.15), i.e. Lichess' 0.1/0.2/0.3.
"""

from __future__ import annotations

import math

import chess

from . import mates, motifs, openings

INACCURACY, MISTAKE, BLUNDER = 0.05, 0.10, 0.15
EXCELLENT = 0.02
BEST_EPS = 0.005
ONLY_MOVE_GAP = 0.15
BOOK_MAX_PLY = 40
VARIANT_PLIES = 8

CLASSES = ("brilliant", "great", "best", "excellent", "good", "book", "more", "inaccuracy", "mistake", "blunder", "miss")
BAD = ("inaccuracy", "mistake", "blunder", "miss")
# Bump when grading rules change so stored reviews are regraded from their saved engine lines.
GRADING_VERSION = 2


WIN_K = 0.00368208
CP_CLAMP = 1000


def white_ep(score: dict) -> float:
    """White's expected points from ``{cp, mate, wdl}``; a finished game (mate 0) uses its result."""
    mate = score.get("mate")
    if mate is not None:
        if mate == 0:
            w, d, _ = score["wdl"]
            return (w + d / 2) / 1000
        return 1.0 if mate > 0 else 0.0
    cp = max(-CP_CLAMP, min(CP_CLAMP, score.get("cp") or 0))
    return 1 / (1 + math.exp(-WIN_K * cp))


def ep(score: dict, color: str) -> float:
    white = white_ep(score)
    return white if color == "white" else 1 - white


def other(color: str) -> str:
    return "black" if color == "white" else "white"


def mate_for(score: dict | None, color: str) -> int | None:
    """Moves to mate for ``color`` (positive), if the score is a forced mate in its favour."""
    if not score or score.get("mate") in (None, 0):
        return None
    mate = score["mate"]
    if color == "white" and mate > 0:
        return mate
    if color == "black" and mate < 0:
        return -mate
    return None


def avoidable_mate(score: dict, best: dict | None, color: str, uci: str) -> bool:
    """A short mate matters even when both choices have almost zero expected points."""
    mate = mate_for(score, other(color))
    return bool(mate and mate <= 2 and best and best["uci"] != uci and not mate_for(best, other(color))
                and (best.get("cp") is not None or mate_for(best, color)))


def verdict(loss: float, line: dict, best: dict, color: str) -> str:
    if avoidable_mate(line, best, color, line["uci"]):
        return "blunder" if loss >= BLUNDER else "mistake"
    if line["uci"] == best["uci"] or loss <= BEST_EPS:
        return "best"
    if loss < EXCELLENT:
        return "excellent"
    if loss < INACCURACY:
        return "good"
    if loss < MISTAKE:
        return "inaccuracy"
    return "mistake" if loss < BLUNDER else "blunder"


def move_accuracy(ep_before: float, ep_after: float) -> float:
    """Lichess move accuracy with W = 100 · EP for the mover."""
    drop = max(0.0, (ep_before - ep_after) * 100)
    return round(min(100.0, max(0.0, 103.1668 * math.exp(-0.04354 * drop) - 3.1669)), 1)


def game_accuracy(values: list[float]) -> float | None:
    if not values:
        return None
    mean = sum(values) / len(values)
    harmonic = len(values) / sum(1 / max(v, 1.0) for v in values)
    return round((mean + harmonic) / 2, 1)


def variant(vid: str, label: str, fen: str, pv: list[str], pv_san: list[str], limit: int = VARIANT_PLIES) -> dict:
    n = min(len(pv), len(pv_san), limit)
    return {"id": vid, "label": label, "fen": fen, "moves": list(pv[:n]), "san": list(pv_san[:n])}


def _line_variant(vid: str, label: str, fen: str, line: dict | None) -> dict | None:
    if not line or not line.get("pv"):
        return None
    return variant(vid, label, fen, line["pv"], line.get("pvSan") or [])


def _played_line(positions: list[dict], ply: int) -> tuple[list[str], list[str]]:
    ucis, sans = [], []
    for pos in positions[ply:ply + VARIANT_PLIES]:
        played = pos.get("played")
        if not played:
            break
        ucis.append(played["uci"])
        sans.append(played["san"])
    return ucis, sans


CHANCE_MATE_MAX = 3  # a forced mate counts as a real chance for the player only when it is short


def _missed_mate(board: chess.Board, after_board: chess.Board, best: dict, same: dict | None, after: dict,
                 uci: str, color: str) -> int | None:
    """A proven mate in at most ``CHANCE_MATE_MAX`` that the played move gave up or made longer.

    A later search that does not find the mate again is no proof that a move lost it: the played move
    keeps the mate whenever the engine or an exhaustive check of every defence says so.
    """
    k = mate_for(best, color)
    if not k or k > CHANCE_MATE_MAX or best["uci"] == uci or after_board.is_checkmate():
        return None
    after_mate = mate_for(after["eval"], color)
    same_mate = mate_for(same, color) if same else None
    kept = [m for m in (after_mate, same_mate - 1 if same_mate else None) if m]
    if kept and min(kept) <= k - 1:
        return None
    if k > 1 and mates.mated_within(after_board, k - 1, (same or {}).get("pv", [])[1:]):
        return None
    if not mates.mate_in(board, k, best.get("pv")):
        return None
    return k


def phase_of(board: chess.Board, ply: int) -> str:
    """Opening / middlegame / endgame by the number of minor and major pieces (Lichess divider idea)."""
    pieces = sum(1 for p in board.piece_map().values() if p.piece_type not in (chess.PAWN, chess.KING))
    if pieces <= 6:
        return "endgame"
    if ply < 20 and pieces > 10:
        return "opening"
    return "middlegame"


def classify_move(positions: list[dict], ply: int, prev: dict | None, standard_start: bool) -> dict:
    before, after = positions[ply], positions[ply + 1]
    color = before["turn"]
    played = before["played"]
    board = chess.Board(before["fen"])
    move = chess.Move.from_uci(played["uci"])
    after_board = board.copy(stack=False)
    after_board.push(move)
    lines = before.get("lines") or []
    best = lines[0] if lines else None

    ep_before = ep(before["eval"], color)
    same = next((line for line in lines if line["uci"] == played["uci"]), None)
    if after["eval"].get("mate") == 0 or same is None:
        ep_after = ep(after["eval"], color)
    else:
        ep_after = ep(same, color)
    loss = round(max(0.0, ep_before - ep_after), 4)
    forced = board.legal_moves.count() == 1
    is_best = best is not None and (best["uci"] == played["uci"] or loss <= BEST_EPS)

    reasons: list[str] = []
    refutation_line = (after.get("lines") or [None])[0]
    best_mate = mate_for(best, color)
    missed_mate = _missed_mate(board, after_board, best, same, after, played["uci"], color) if best_mate else None
    allowed_mate = mate_for(after["eval"], other(color))
    short_mate = avoidable_mate(after["eval"], best, color, played["uci"])

    played_change = (motifs.settled_change(board, [played["uci"]] + refutation_line["pv"], chess.WHITE if color == "white" else chess.BLACK)
                     if refutation_line else 0)
    best_change = (motifs.settled_change(board, best["pv"], chess.WHITE if color == "white" else chess.BLACK)
                   if best else 0)

    opportunity = (prev is not None and prev["color"] != color and prev["loss"] >= MISTAKE and ep_before >= 0.6) or bool(missed_mate)
    in_book = (standard_start and ply < BOOK_MAX_PLY and loss < MISTAKE
               and (prev is None or prev["cls"] == "book") and openings.in_book(after_board))

    if forced:
        cls = "best"
        reasons.append("forced")
    elif short_mate:
        cls = "blunder" if loss >= BLUNDER else "mistake"
        reasons.append("allowed_mate")
    elif in_book:
        cls = "book"
        reasons.append("book")
    elif loss >= INACCURACY:
        if loss >= MISTAKE and opportunity and ep_after >= 0.35:
            cls = "miss"
        elif loss >= BLUNDER:
            cls = "blunder"
        elif loss >= MISTAKE:
            cls = "mistake"
        else:
            cls = "inaccuracy"
        if missed_mate:
            reasons.append("missed_mate")
        if allowed_mate and not mate_for(before["eval"], other(color)):
            reasons.append("allowed_mate")
        if refutation_line:
            first = chess.Move.from_uci(refutation_line["pv"][0])
            if after_board.is_capture(first) and first.to_square in motifs.hanging(after_board, board.turn):
                reasons.append("hanging_piece")
            elif played_change <= -2:
                reasons.append("lost_material")
            if motifs.forks(after_board, first):
                reasons.append("allowed_fork")
        if best and best_change - played_change >= 2 and best_change >= 2:
            reasons.append("missed_material")
        if best and best["pv"] and motifs.forks(board, chess.Move.from_uci(best["pv"][0])):
            reasons.append("missed_fork")
        if ep_before >= 0.8 and ep_after < 0.6:
            reasons.append("missed_win")
    else:
        sacrifice = (played_change <= -2 and ep_after >= 0.45 and ep_before < 0.97 and loss <= EXCELLENT
                     and motifs.offers_piece(board, move, after["lines"]))
        second_gap = ep(lines[0], color) - ep(lines[1], color) if len(lines) >= 2 else 0.0
        recapture = prev is not None and prev.get("captureSquare") == move.to_square and board.is_capture(move)
        only_move = is_best and second_gap >= ONLY_MOVE_GAP and not recapture and not (
            ep_before > 0.9 and ep(lines[1], color) > 0.75)
        if sacrifice:
            cls = "brilliant"
            reasons.append("sacrifice")
        elif only_move:
            cls = "great"
            reasons.append("only_move")
        elif is_best:
            cls = "best"
            reasons.append("best_move")
        elif loss < EXCELLENT:
            cls = "excellent"
        else:
            cls = "good"
        if missed_mate:
            # Still winning, but a proven short mate was on the board: never "best".
            cls = "more"
            reasons.append("missed_mate")

    # Real opportunities in this position (what the best move achieves), used for the player's profile.
    chances: list[str] = []
    best_recaptures = (best is not None and prev is not None and prev.get("captureSquare") is not None
                       and chess.Move.from_uci(best["uci"]).to_square == prev["captureSquare"])
    if best_mate and best_mate <= CHANCE_MATE_MAX:
        chances.append("mate")
    if best is not None and best_change >= 2 and not best_recaptures:
        chances.append("material")
        if best["pv"] and motifs.forks(board, chess.Move.from_uci(best["pv"][0])):
            chances.append("fork")

    fen = before["fen"]
    mine_uci, mine_san = _played_line(positions, ply)
    better = None
    if best is not None and (not is_best or short_mate or missed_mate) and not forced:
        better = _line_variant(f"{ply}-better", "Lepší pokračování", fen, best)
    refutation = None
    if cls in BAD and refutation_line:
        refutation = _line_variant(f"{ply}-refutation", "Proč to nevyšlo", after["fen"], refutation_line)
    human = None
    human_line = before.get("humanLine")
    if human_line and human_line["uci"] != played["uci"] and (best is None or human_line["uci"] != best["uci"]):
        human = _line_variant(f"{ply}-human", "Běžný lidský tah", fen, human_line)

    return {
        "ply": ply,
        "by": played["by"],
        "color": color,
        "uci": played["uci"],
        "san": played["san"],
        "cls": cls,
        "forced": forced,
        "missedMate": missed_mate,
        "loss": loss,
        "accuracy": 100.0 if forced else move_accuracy(ep_before, ep_after),
        "epBefore": round(ep_before, 4),
        "epAfter": round(ep_after, 4),
        "best": (None if best is None or best["uci"] == played["uci"] or forced
                 or cls in ("best", "great", "brilliant", "book")
                 else {"uci": best["uci"], "san": best["san"]}),
        "reasons": reasons,
        "mine": variant(f"{ply}-mine", "Moje hra", fen, mine_uci, mine_san),
        "better": better,
        "human": human,
        "refutation": refutation,
        "phase": phase_of(board, ply),
        "chances": chances,
        "captureSquare": move.to_square if board.is_capture(move) else None,
        "materialChange": {"played": played_change, "best": best_change},
    }


def key_moments(moves: list[dict], human_color: str) -> list[dict]:
    """Up to three moments for the first pass: a good decision, a missed chance and one to practise."""
    mine = [m for m in moves if m["color"] == human_color and m["by"] == "human"]
    picked: list[dict] = []

    def take(kind: str, candidates: list[dict], key) -> None:
        candidates = [m for m in candidates if all(p["ply"] != m["ply"] for p in picked)]
        if candidates:
            m = max(candidates, key=key)
            picked.append({"ply": m["ply"], "kind": kind, "cls": m["cls"]})

    take("practice", [m for m in mine if m["cls"] in ("blunder", "mistake")]
         or [m for m in mine if m["cls"] == "inaccuracy"], lambda m: m["loss"])
    take("missed", [m for m in mine if m["cls"] == "miss" or m["missedMate"]], lambda m: m["loss"])
    take("good", [m for m in mine if m["cls"] in ("brilliant", "great")],
         lambda m: (m["cls"] == "brilliant", -m["ply"]))
    return sorted(picked, key=lambda p: p["ply"])


def detect_opening(positions: list[dict]) -> dict | None:
    if not positions or positions[0]["fen"] != chess.STARTING_FEN:
        return None
    found = None
    for pos in positions[1:BOOK_MAX_PLY + 1]:
        named = openings.name_of(chess.Board(pos["fen"]))
        if named:
            found = {"eco": named.eco, "name": named.name, "ply": pos["ply"]}
    return found


def summarise(positions: list[dict], human_color: str) -> dict:
    standard = bool(positions) and positions[0]["fen"] == chess.STARTING_FEN
    moves: list[dict] = []
    for ply in range(len(positions) - 1):
        if not positions[ply].get("played"):
            break
        moves.append(classify_move(positions, ply, moves[-1] if moves else None, standard))
    accuracy = {c: game_accuracy([m["accuracy"] for m in moves if m["color"] == c]) for c in ("white", "black")}
    counts: dict[str, dict[str, int]] = {"white": {}, "black": {}}
    for m in moves:
        counts[m["color"]][m["cls"]] = counts[m["color"]].get(m["cls"], 0) + 1
    return {
        "moves": moves,
        "accuracy": accuracy,
        "counts": counts,
        "keyMoments": key_moments(moves, human_color),
        "opening": detect_opening(positions),
        "grading": GRADING_VERSION,
    }


def refresh_review_grades(analysis: dict, human_color: str) -> None:
    """Regrade stale mate, fork and sacrifice claims using saved MultiPV without an engine job."""
    positions = analysis["positions"]
    if analysis.get("grading") != GRADING_VERSION and analysis.get("moves"):
        analysis.update(summarise(positions, human_color))
        return
    for m in analysis["moves"]:
        i = m["ply"]
        lines = positions[i]["lines"]
        stale = (not m["forced"] and m["cls"] not in ("mistake", "blunder") and lines
                 and avoidable_mate(positions[i+1]["eval"], lines[0], m["color"], m["uci"]))
        if m["cls"] == "brilliant":
            stale = stale or not motifs.offers_piece(chess.Board(positions[i]["fen"]), chess.Move.from_uci(m["uci"]), positions[i+1]["lines"])
        if m["missedMate"] and lines and (lines[0]["uci"] == m["uci"] or any(
                line["uci"] == m["uci"] and mate_for(line, m["color"]) for line in lines)):
            stale = True
        for claim, at in (("missed_fork", i), ("allowed_fork", i+1)):
            if claim in m["reasons"]:
                pos = positions[at]
                if not pos["lines"] or not motifs.forks(chess.Board(pos["fen"]), chess.Move.from_uci(pos["lines"][0]["uci"])):
                    stale = True
        if stale:
            analysis.update(summarise(positions, human_color))
            break
