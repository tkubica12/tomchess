"""What the player asked for, independently of whether the model's other statements are true."""

from __future__ import annotations

from dataclasses import dataclass, field

import chess

from . import claims as C
from . import notation as N
from .validate import Checked, Facts


@dataclass
class AnswerPlan:
    required: list[str] = field(default_factory=list)
    subject: tuple[chess.Board, chess.Move] | None = None
    reasons: list[str] = field(default_factory=list)
    unknown: bool = False

    def missing(self, answer: Checked) -> list[tuple[str, str]]:
        missing = [(f"[{cid}]", "relevance") for cid in self.required if cid not in answer.citations]
        if self.reasons and answer.citations.isdisjoint(self.reasons):
            missing.append((" / ".join(f"[{cid}]" for cid in self.reasons), "reason"))
        return missing


def _previous(board: chess.Board) -> tuple[chess.Board, chess.Move] | None:
    if not board.move_stack:
        return None
    before = board.copy()
    move = before.pop()
    return before, move


def _attack(facts: Facts, part: N.Subject, board: chess.Board, move: chess.Move | None,
            after: chess.Board, where: tuple[str, str]) -> list[tuple[str, str]]:
    squares = list(part.squares)
    origin = move.to_square if move else None
    if squares and part.pieces and (len(squares) > 1 or part.attacker or squares[0] == origin):
        if after.piece_type_at(squares[0]) != part.pieces[0]:
            return []
        origin = squares.pop(0)
    elif part.attacker and part.pieces and (origin is None or after.piece_type_at(origin) != part.pieces[0]):
        candidates = after.pieces(part.pieces[0], facts.you)
        if len(candidates) != 1:
            return []
        origin = next(iter(candidates))
    if origin is None:
        return [C.square_control(after, sq, where, False) for sq in squares]
    if squares:
        return [C.square_attack(after, origin, sq, where, facts.you) for sq in squares]
    if move is not None and origin == move.to_square:
        return [C.reach_claim(board, move, facts.you)]
    return [C.piece_reach(after, origin, facts.you, where)]


def plan(parsed: N.Question, board: chess.Board, played: chess.Move | None, best: chess.Move,
         facts: Facts, verdict: str | None = None) -> AnswerPlan:
    """Bind each required fact to the position just before the named, played or prefixed move."""
    result = AnswerPlan()
    topics = set().union(*(s.topics for s in parsed.subjects))
    subject = None
    if parsed.asked:
        subject = board, parsed.asked
    elif "best" in topics:
        subject = board, best
    elif parsed.prefix:
        subject = _previous(board)
    elif any(s.mine for s in parsed.subjects) or (
            not any(s.squares or (s.attacker and s.pieces) for s in parsed.subjects)
            and topics.intersection({"check", "attack", "capture", "mate", "why"})):
        if played and board.turn == facts.you:
            subject = board, played
        elif board.turn != facts.you:
            subject = _previous(board)
        if subject is None and any(s.mine for s in parsed.subjects):
            result.unknown = True
    result.subject = subject
    for index, part in enumerate(parsed.subjects):
        if index and part.token and subject:
            prev, last = subject
            following = prev.copy()
            following.push(last)
            if reply := N.follow_up(following, part):
                subject = following, reply
            elif alt := N.follow_up(prev, part):
                subject = prev, alt
            else:
                result.unknown = True
                continue
        before, move = subject or (board, None)
        after = before.copy()
        where = C.ROOT
        if move:
            after.push(move)
            label = C.label(before, move)
            where = C.where_after(label)
            key = (before.fen(), move.uci())
            if key not in facts.about or "why" in part.topics:
                facts.add_line([N.to_czech(before.san(move))], before, detail=True)
            if index == 0:
                facts.topic = key
        claims = []
        if "play" in part.topics:
            if move:
                claims.append((f"ano, {label} je legální tah", f"yes, {N.english_text(label)} is legal"))
            else:
                result.unknown = True
        if "capture" in part.topics:
            take = move
            source = before
            if part.squares and (not take or C.capture_square(source, take) not in part.squares):
                source = after
                choices = [m for m in source.generate_legal_captures() if C.capture_square(source, m) in part.squares
                           and (not part.pieces or source.piece_type_at(m.from_square) == part.pieces[-1])]
                take = choices[0] if len(choices) == 1 else None
            if take:
                capture = C.capture_claim(source, take, facts.you, include_origin=True)
                if capture:
                    claims.append(capture)
                else:
                    claims.append((f"{label} nic nebere", f"{N.english_text(label)} does not capture anything"))
            else:
                result.unknown = True
        if "material" in part.topics:
            if move and before.is_capture(move):
                prior = _previous(before)
                if prior and prior[0].is_capture(prior[1]) and prior[1].to_square == C.capture_square(before, move):
                    claims.append(C.capture_claim(*prior, None, include_origin=True))
                else:
                    claims.append(C.material(before, None, (f"před tahem {label}", f"before {N.english_text(label)}")))
            claims.append(C.material(after, None, where))
        if part.topics.intersection({"check", "mate"}):
            if move:
                if "mate" in part.topics and after.is_check() and not after.is_checkmate():
                    claims.append((f"{label} dává šach, ale není to mat", f"{N.english_text(label)} gives check, not mate"))
                else:
                    claims.append(C.check_claim(before, move))
            else:
                king = "bílý král" if board.turn else "černý král"
                claims.append((f"{king} je v šachu", "the side to move is in check") if board.is_check()
                              else (f"{king} není v šachu", "the side to move is not in check"))
        if "forced_mate" in part.topics:
            if not facts.mating:
                claims.append(C.NO_MATE)
            else:
                ids = facts.about.get((board.fen(), (parsed.asked or best).uci()), [])
                mates = [cid for cid in ids if "forced mate" in facts.claims[cid].en]
                result.required.extend(mates)
                if not mates:
                    result.unknown = True
        if "attack" in part.topics:
            attacks = _attack(facts, part, before, move, after, where)
            if not attacks:
                result.unknown = True
            claims.extend(attacks)
        if "defence" in part.topics:
            if not part.squares:
                result.unknown = True
            claims.extend(C.square_control(after, sq, where, True) for sq in part.squares)
        if part.squares and not part.topics.intersection({"attack", "capture", "defence"}):
            result.unknown = True
        for claim in claims:
            cid = facts.add_claim(*claim)
            if cid not in result.required:
                result.required.append(cid)
    if result.subject:
        before, move = result.subject
        if verdict and (not result.required or topics.intersection({"why", "best"})):
            result.required.append(verdict)
        elif "best" in topics and before.fen() == board.fen() and move == best:
            label = C.label(before, move)
            result.required.insert(0, facts.add_claim(f"engine doporučuje {label}",
                                                      f"the engine recommends {N.english_text(label)}"))
        if "why" in topics or not result.required:
            result.reasons = [cid for cid in facts.about.get((before.fen(), move.uci()), ())
                              if not facts.claims[cid].en.endswith("is not check")]
    if not result.required and not result.reasons:
        result.unknown = True
    return result
