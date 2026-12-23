"""What the player asked for, independently of whether the model's other statements are true."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

from . import claims as C
from . import notation as N
from .validate import Checked, Facts


def asks_for_habit(parsed: N.Question, text: str) -> bool:
    """A retrospective request for a checklist, not a question about check or a specific line."""
    if parsed.asked or parsed.prefix or any(s.squares or s.pieces or s.token for s in parsed.subjects):
        return False
    return bool(re.search(
        r"\b(?:what (?:should|could) I (?:have )?(?:check(?:ed)?|look(?:ed)? (?:for|at)|notice[d]?)"
        r"|what (?:did I miss|should I learn)|co (?:jsem (?:měl|mela|měla) |mám |si mám )?"
        r"(?:před tahem )?(?:zkontrolovat|hlídat|prověřit)|na co si (?:mám )?dát pozor|co si (?:z toho )?odnést)\b",
        text, re.IGNORECASE))


def direct_attack(parsed: N.Question, board: chess.Board, move: chess.Move, you: chess.Color) -> tuple[str, str] | None:
    """Answer a single yes/no attack question with one fact, not a square and its occupant twice."""
    if len(parsed.subjects) != 1:
        return None
    part = parsed.subjects[0]
    if not part.polar or part.topics != {"attack"} or len(part.squares) != 1 or part.attacker:
        return None
    target = part.squares[0]
    after = board.copy(stack=False)
    after.push(move)
    if (target not in after.attacks(move.to_square) or after.color_at(target) != after.turn
            or part.pieces != (after.piece_type_at(target),)):
        return None
    return C.reach_claim(board, move, you)


@dataclass
class AnswerPlan:
    required: list[str] = field(default_factory=list)
    subject: tuple[chess.Board, chess.Move] | None = None
    reasons: list[str] = field(default_factory=list)
    unknown: bool = False
    lead: tuple[str, str] | None = None

    def missing(self, answer: Checked) -> list[tuple[str, str]]:
        missing = [(f"[{cid}]", "relevance") for cid in self.required if cid not in answer.citations]
        if self.lead and not any(answer.text.casefold().startswith(s.casefold()) for s in self.lead):
            missing.append((f"[{self.required[0]}]", "relevance"))
        if self.reasons and answer.citations.isdisjoint(self.reasons):
            missing.append((" / ".join(f"[{cid}]" for cid in self.reasons), "reason"))
        return missing


def _previous(board: chess.Board) -> tuple[chess.Board, chess.Move] | None:
    if not board.move_stack:
        return None
    before = board.copy()
    move = before.pop()
    return before, move


def _forced(board: chess.Board, move: chess.Move, facts: Facts, best: chess.Move,
            second: chess.Move | None, good: bool) -> tuple[bool, tuple[str, str]] | None:
    if only := C.only_legal_claim(board, move):
        return True, only
    if good:
        if not second:
            return None
        if facts.only.get((board.fen(), move.uci())) == "good":
            return True, C.only_good_claim(board, move)
        if move != best:
            alt = C.label(board, best)
            return False, (f"engine uvádí jako první {alt}", f"the engine's top choice is {N.english_text(alt)}")
    label = C.label(board, move)
    other = second if move == best else best
    cs = f"{label} není jediný {'dobrý' if good else 'možný'} tah"
    en = f"{N.english_text(label)} is not the only {'good' if good else 'legal'} move"
    if other and other != move and other in board.legal_moves:
        alt = C.label(board, other)
        cs += f"; lze hrát i {alt}"
        en += f"; {N.english_text(alt)} is also legal"
    return False, (cs, en)


def reply_choices(part: N.Subject, before: chess.Board, move: chess.Move, after: chess.Board
                  ) -> tuple[int | None, list[chess.Move]] | None:
    """"Když zahraju 10… O-O, může jeho dáma vzít jezdce na e5?": a capture by the other side after the asked move,
    not by the asked move itself. The named square (or the named victim) and the capturing piece, and the legal
    replies that capture so; None when the capture is the asked move's own."""
    if "capture" not in part.topics or len(part.squares) > 1:
        return None
    square = part.squares[0] if part.squares else None
    if square is None and not part.victim:
        return None
    if before.is_capture(move) and (square is None or C.capture_square(before, move) == square):
        return None
    mover = before.piece_type_at(move.from_square)
    reply = ((part.capture_side is not None and part.capture_side == after.turn)
             or (part.capturer is not None and part.capturer != mover)
             or (square is not None and before.color_at(square) == before.turn)
             or (part.victim is not None and square is None and before.pieces(part.victim, before.turn)
                 and not before.pieces(part.victim, after.turn)))
    if not reply:
        return None
    choices = [m for m in after.generate_legal_captures()
               if (square is None or C.capture_square(after, m) == square)
               and (not part.capturer or after.piece_type_at(m.from_square) == part.capturer)
               and (not part.victim or after.piece_type_at(C.capture_square(after, m)) == part.victim)]
    return square, choices


def _reply_claim(part: N.Subject, after: chess.Board, square: int | None, choices: list[chess.Move],
                 where: tuple[str, str], you: chess.Color | None) -> tuple[bool, tuple[str, str]]:
    if choices:
        return True, C.capture_claim(after, choices[0], you, include_origin=True)
    if square is None:
        kind = C.EN[part.victim]
        return False, (f"{where[0]} nemůže {'bílý' if after.turn else 'černý'} brát {C.CS[part.victim][1]}",
                       f"{where[1]}, {'White' if after.turn else 'Black'} cannot take the {kind}")
    return False, C.capture_option(after, square, part.capturer, False, where)


def _capture(part: N.Subject, before: chess.Board, move: chess.Move | None, after: chess.Board,
             where: tuple[str, str], you: chess.Color | None, asked: bool) -> tuple[bool, tuple[str, str]] | None:
    """Distinguish a named capture from a possible reply on a named square."""
    if len(part.squares) > 1:
        return None
    if asked and move is not None and (found := reply_choices(part, before, move, after)) is not None:
        return _reply_claim(part, after, *found, where, you)
    # A prefix ("after exd5") sets the position even when the reply is on the same square.
    if part.squares and not asked:
        square = part.squares[0]
        if (part.capture_side is not None and part.capture_side != after.turn
                or part.victim and after.piece_type_at(square) != part.victim):
            return None
        choices = [m for m in after.generate_legal_captures() if C.capture_square(after, m) == square
                   and (not part.capturer or after.piece_type_at(m.from_square) == part.capturer)]
        if len(choices) == 1:
            return True, C.capture_claim(after, choices[0], you, include_origin=True)
        if part.polar:
            return bool(choices), C.capture_option(after, square, part.capturer, bool(choices), where)
        return None
    if not move or (part.capture_side is not None and before.turn != part.capture_side):
        return None
    square = C.capture_square(before, move)
    label = C.label(before, move)
    if not before.is_capture(move):
        return False, (f"{label} nic nebere", f"{N.english_text(label)} does not capture anything")
    matches = (not part.squares or square in part.squares) and (
        not part.victim or part.victim == before.piece_type_at(square)) and (
        not part.capturer or part.capturer == before.piece_type_at(move.from_square))
    return matches, C.capture_claim(before, move, you, include_origin=True)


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


def _stop(part: N.Subject, parsed: N.Question, index: int, before: chess.Board, move: chess.Move,
          after: chess.Board, facts: Facts) -> tuple[bool, list[tuple[str, str]]] | None:
    """"Does 2...Nc6 prevent 3.d5?": whether the later move is still legal after the earlier one, and if so,
    what it attacks. The direct answer is yes for "prevent" when it is not legal, for "allow" when it is."""
    if part.follow and N.parse_token(before, part.token or "") == move:
        first, reply, board = before, move, after
        if N.mismatch(board, part.follow_side, part.follow_number) is not None:
            return None
        possible = N.playable(board, part.follow)
        if possible is None:
            return None
        follow = N.parse_token(board, part.follow)
    elif index == 0 and parsed.prefix and move == parsed.asked and (prior := _previous(before)):
        # "Po 2...Jc6 zabrání to 3.d5?": the prefix is the earlier move, the asked move the later one.
        (first, reply), board, possible, follow = prior, before, True, move
    else:
        return None
    if follow is not None:
        later = C.label(board, follow)
    else:
        san = N.to_czech(N.to_english(part.follow or ""))
        later = f"{board.fullmove_number}{'.' if board.turn == chess.WHITE else '…'}{C.NBSP}{san}"
    earlier = C.label(first, reply)
    sentences = [C.still_possible(board, earlier, later, possible, still="prevent" in part.topics)]
    if follow is not None:
        facts.add_line([N.to_czech(first.san(reply)), N.to_czech(board.san(follow))], first)
        sentences.append(C.reach_claim(board, follow, facts.you))
    return (not possible if "prevent" in part.topics else possible), sentences


def plan(parsed: N.Question, board: chess.Board, played: chess.Move | None, best: chess.Move,
         facts: Facts, verdict: str | None = None, second: chess.Move | None = None,
         recommended: chess.Move | None = None) -> AnswerPlan:
    """Bind each required fact to the position just before the named, played or prefixed move. ``recommended``
    is the review's choice where the engine rates it as good as ``best``; "best move" questions name it."""
    result = AnswerPlan()
    recommended = recommended or best
    topics = set().union(*(s.topics for s in parsed.subjects))
    subject = None
    if parsed.asked:
        subject = board, parsed.asked
    elif "best" in topics:
        subject = board, recommended
    elif parsed.prefix:
        subject = _previous(board)
    elif any(s.mine for s in parsed.subjects) or (
            not any(s.squares or (s.attacker and s.pieces) for s in parsed.subjects)
            and topics.intersection({"check", "attack", "capture", "mate", "why", "forced"})):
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
        direct = None
        if part.topics.intersection({"prevent", "allow"}) and move:
            stop = _stop(part, parsed, index, before, move, after, facts)
            if stop:
                direct, sentences = stop
                claims.extend(sentences)
            elif part.follow:
                result.unknown = True
        if "forced" in part.topics:
            forced = (_forced(before, move, facts, best, second, "only_good" in part.topics)
                      if move and before.fen() == board.fen() else None)
            if forced:
                direct, sentence = forced
                claims.append(sentence)
            else:
                result.unknown = True
        if "play" in part.topics:
            if move:
                direct = True
                claims.append((f"{label} je legální tah", f"{N.english_text(label)} is legal"))
            else:
                result.unknown = True
        if "capture" in part.topics:
            capture = _capture(part, before, move, after, where, facts.you, parsed.asked is not None)
            if capture:
                possible, sentence = capture
                if not claims:
                    direct = possible
                claims.append(sentence)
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
            if not claims:
                direct = after.is_checkmate() if "mate" in part.topics else after.is_check()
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
        if direct is not None and part.polar and claims:
            cs, en = claims[0]
            claims[0] = (f"{'ano' if direct else 'ne'}, {cs}", f"{'yes' if direct else 'no'}, {en}")
            if index == 0:
                result.lead = claims[0]
        for claim in claims:
            cid = facts.add_claim(*claim)
            if cid not in result.required:
                result.required.append(cid)
    if result.subject:
        before, move = result.subject
        if verdict and (not result.required or topics.intersection({"why", "best"})):
            result.required.append(verdict)
        elif "best" in topics and not result.lead and before.fen() == board.fen() and move == recommended:
            label = C.label(before, move)
            result.required.insert(0, facts.add_claim(f"engine doporučuje {label}",
                                                      f"the engine recommends {N.english_text(label)}"))
        if "why" in topics or not result.required:
            result.reasons = [cid for cid in facts.about.get((before.fen(), move.uci()), ()) if facts.useful(cid)]
    if not result.required and not result.reasons:
        result.unknown = True
    return result
