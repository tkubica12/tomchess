"""Beginner lessons. Each selectable card binds a verified observation to a transferable habit.

Only the game and a legal engine reply can supply concrete events. Advice is phrased as a
question or a plan, not a prediction. The model chooses between complete, compatible readings.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis import insight, motifs, openings
from ..analysis.classify import BAD, BLUNDER, BOOK_MAX_PLY, CHANCE_MATE_MAX, MISTAKE, ep, mate_for, other, white_ep
from ..analysis.opening_names import localize
from . import claims as C
from . import positional, techniques
from .notation import english_text, to_czech


@dataclass(frozen=True)
class Lesson:
    point: str
    habit: str
    alternative: str = ""
    alternative_point: str = ""
    # The transferable mechanism behind ``habit``. Without one the card never carries a "next time" habit.
    theme: str = ""
    # The closing sentence about the better alternative, so facts about the played line can come before it.
    contrast: str = ""
    # Moves (in the card's language) that belong to the alternative, not to the played line.
    marks: tuple[str, ...] = ()

    def readings(self) -> list[str]:
        tail = "\n\n" + self.habit if self.habit else ""
        options = [self.point + tail]
        if self.alternative_point and self.alternative_point != self.point:
            options.append(self.alternative_point + tail)
        return options


BLACKBURNE = "Italian Game: Blackburne-Kostić Gambit"
INSTRUMENTAL = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
                chess.QUEEN: "dámou", chess.KING: "králem"}
# Engine-only statements for a move without a verified mechanism; a named technique replaces them.
NEUTRAL_BY_CLASS = {
    "brilliant": ("Stockfish rates this as the best move here.", "Podle Stockfishe je to tu nejlepší tah."),
    "great": ("Stockfish rates this as the best move here.", "Podle Stockfishe je to tu nejlepší tah."),
    "best": ("Stockfish rates this as the best move here.", "Podle Stockfishe je to tu nejlepší tah."),
    "excellent": ("Stockfish rates this almost as highly as its first choice.",
                  "Podle Stockfishe je tah skoro stejně dobrý jako jeho první volba."),
    "good": ("A solid move: Stockfish's evaluation changed only a little.",
             "Solidní tah: hodnocení Stockfishe se změnilo jen málo."),
}
NEUTRAL = {text for pair in NEUTRAL_BY_CLASS.values() for text in pair}


def _book_name(analysis: dict, index: int) -> str | None:
    """The exact named position, not the last known opening or the final game label."""
    if index <= 0 or index > BOOK_MAX_PLY or analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        return None
    opening = openings.name_of(chess.Board(analysis["positions"][index]["fen"]))
    return opening.name if opening else None


def _offer(analysis: dict, ply: int, name: str) -> bool:
    if not name or not name.lower().endswith("gambit"):
        return False
    move = chess.Move.from_uci(analysis["moves"][ply]["uci"])
    if name == BLACKBURNE:
        return move.uci() == "c6d4"
    after = chess.Board(analysis["positions"][ply+1]["fen"])
    return (analysis["moves"][ply]["captureSquare"] is None and after.piece_type_at(move.to_square) == chess.PAWN
            and any(C.capture_square(after, take) == move.to_square for take in after.generate_legal_captures()))


def _pattern(analysis: dict, ply: int) -> tuple[str, str] | None:
    """Book recognition is independent of the engine grade: even a famous trap can be a mistake."""
    if ply >= BOOK_MAX_PLY or analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        return None
    moves = analysis["moves"]
    name = _book_name(analysis, ply + 1)
    if name and name.endswith(" Trap"):
        return "trap", name
    if name and _offer(analysis, ply, name):
        return "offer", name
    if ply and moves[ply]["captureSquare"] is not None:
        previous = _book_name(analysis, ply)
        if previous and previous.endswith(" Trap"):
            return "reply", previous
        if previous and _offer(analysis, ply - 1, previous):
            if previous == BLACKBURNE:
                if moves[ply]["uci"] == "f3e5":
                    return "accept", previous
            else:
                take = chess.Move.from_uci(moves[ply]["uci"])
                before = chess.Board(analysis["positions"][ply]["fen"])
                if C.capture_square(before, take) == chess.Move.from_uci(moves[ply-1]["uci"]).to_square:
                    return "accept", previous
    if (ply >= 2 and moves[ply]["uci"] == "d8g5" and moves[ply-1]["uci"] == "f3e5"
            and _book_name(analysis, ply - 1) == BLACKBURNE):
        return "counter", BLACKBURNE
    return None


def important(analysis: dict) -> list[int]:
    """Both sides, independent of the three practice cards. Prioritise costly mistakes on long games."""
    selected = []
    for m in analysis["moves"]:
        if m["forced"]:
            continue
        i = m["ply"]
        mate = mate_for(analysis["positions"][i+1]["eval"], other(m["color"]))
        if m["cls"] in ("brilliant", "great", "miss", "mistake", "blunder") or m["missedMate"] or (mate and mate <= 2):
            priority = 0
        elif m["cls"] == "book" or _pattern(analysis, i):
            priority = 1
        elif m["cls"] in ("best", "excellent"):
            previous = analysis["moves"][i-1] if i else None
            recapture = previous and m["captureSquare"] is not None and m["captureSquare"] == previous["captureSquare"]
            if recapture and not m["san"].endswith("#"):
                continue
            lines = analysis["positions"][i]["lines"]
            gap = len(lines) > 1 and ep(lines[0], m["color"]) - ep(lines[1], m["color"]) >= 0.05
            if not (gap or m["chances"] or m["san"].endswith("#") or (previous and previous["loss"] >= MISTAKE)):
                continue
            priority = 2
        elif m["cls"] == "inaccuracy" and (m["reasons"] or m["refutation"]):
            priority = 2
        else:
            continue
        selected.append((priority, i))
    return [i for _, i in sorted(selected)]


def _name_at(analysis: dict, ply: int, lang: str) -> str | None:
    for index in range(min(ply + 1, BOOK_MAX_PLY), 0, -1):
        name = _book_name(analysis, index)
        if name:
            return localize(name, lang)
    return None


def _piece(piece: int, en: bool, obj: bool = False) -> str:
    return C.EN[piece] if en else C.CS[piece][int(obj)]


def _target(board: chess.Board, square: int, en: bool, obj: bool = True) -> str:
    piece = _piece(board.piece_type_at(square), en, obj)
    return f"the {piece} on {chess.square_name(square)}" if en else f"{piece} na {chess.square_name(square)}"


def _actor(board: chess.Board, move: chess.Move, en: bool, mine: bool) -> str:
    piece = board.piece_at(move.from_square)
    origin = chess.square_name(move.from_square)
    if en:
        return f"{'your' if mine else 'your opponent’s'} {C.EN[piece.piece_type]} from {origin}"
    nom, _, _, _, gender = C.CS[piece.piece_type]
    owner = ("tvůj" if mine else "soupeřův") if gender == "m" else ("tvoje" if mine else "soupeřova")
    return f"{owner} {nom} z {origin}"


def _named_lesson(pattern: tuple[str, str], board: chess.Board, move: chess.Move, after: chess.Board,
                  following: dict, en: bool, mine: bool) -> Lesson | None:
    kind, name = pattern
    title = localize(name, "en" if en else "cs")
    if name == BLACKBURNE:
        if kind == "offer":
            return Lesson(f"{title}. The knight leaves c6 for d4. The pawn on e5 looks free, but taking it invites a queen attack on g2. Trading knights on d4 sidesteps the trap." if en else
                          f"{title}. Po skoku jezdce z c6 na d4 vypadá pěšec na e5 jako snadný zisk. Je to návnada pro útok dámy na g2. Výměna jezdců na d4 past obejde.",
                          "When a defender steps away, look for a counterattack before taking the pawn." if en else
                          "Když obránce ustoupí, hledej před braním pěšce možný protiútok.", theme="trap")
        if kind == "accept":
            counter = chess.Move.from_uci("d8g5")
            if counter not in after.legal_moves:
                return None
            played = (following.get("played") or {}).get("uci") == counter.uci()
            response = ("In the game Black's queen came to g5" if played else "Black's queen can come to g5") if en else (
                "V partii černá dáma z g5 napadla" if played else "Černá dáma může z g5 napadnout")
            decision = ("You took" if mine else "Your opponent took") if en else ("Vzal jsi" if mine else "Soupeř vzal")
            return Lesson(f"Blackburne-Kostić trap. {decision} the bait on e5. {response}, attacking both the knight on e5 and the pawn on g2. Trading knights on d4 was safer." if en else
                          f"Past Blackburne-Kostić. {decision} návnadu na e5. {response} jezdce na e5 i pěšce na g2 u krále. Bezpečnější byla výměna jezdců na d4.",
                          "Before taking a free pawn, look for an attack on both the capturing piece and your king's shelter." if en else
                          "Než vezmeš pěšce zadarmo, zkus najít dvojí útok na svou figuru a pěšce před králem.", theme="trap")
        return Lesson("Blackburne-Kostić trap. The queen on g5 attacks the knight on e5 and the pawn on g2. From g2 the queen would also attack the rook on h1." if en else
                      "Past Blackburne-Kostić. Dáma na g5 napadá jezdce na e5 i pěšce na g2. Z pole g2 by dáma dosáhla i na věž na h1.",
                      "When the queen attacks twice, check the squares next to your king before saving a piece." if en else
                      "Při dvojím útoku dámy si před záchranou figury prohlédni pole kolem svého krále.", theme="trap")
    if kind in ("trap", "reply"):
        return None
    sq = chess.square_name(C.capture_square(board, move))
    if kind == "accept":
        actor = _actor(board, move, en, mine)
        return Lesson(f"{title}. {actor.capitalize()} takes the offered pawn on {sq}. Holding on to an extra pawn can slow development." if en else
                      f"{title}. {actor.capitalize()} bere nabídnutého pěšce na {sq}. Snaha udržet pěšce navíc může zdržet vývin.",
                      "Can you bring out a piece rather than spend another move defending the extra pawn?" if en else
                      "Můžeš místo dalšího tahu na obranu pěšce navíc zapojit do hry novou figuru?")
    side = ("White" if board.turn else "Black") if en else ("Bílý" if board.turn else "Černý")
    taker = next(m.from_square for m in after.generate_legal_captures() if C.capture_square(after, m) == move.to_square)
    target = _target(after, taker, en)
    return Lesson(f"{title}. {side} offers the pawn on {sq} to draw {target} away. The risk is giving up a pawn without gaining enough time for development." if en else
                  f"{title}. {side} nabízí pěšce na {sq}, aby odlákal {target}. Za pěšce ale nemusí získat dost času na vývin.",
                  "After the capture, which piece could develop with a threat?" if en else
                  "Kterou figuru by šlo po přijetí gambitu vyvinout s hrozbou?")


def _mates(board: chess.Board, ucis: list[str]) -> bool:
    b = board.copy(stack=False)
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            return False
        b.push(move)
    return b.is_checkmate()


def _numbered(board: chess.Board, ucis: list[str], en: bool, limit: int) -> str:
    """``21. Rd1#`` or ``20… Qxb7 21. Rd1#`` from a legal line, in the reader's notation."""
    b = board.copy(stack=False)
    parts = []
    for i, uci in enumerate(ucis[:limit]):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        san = b.san(move) if en else to_czech(b.san(move))
        if b.turn == chess.WHITE:
            parts.append(f"{b.fullmove_number}.\u00a0{san}")
        else:
            parts.append(f"{b.fullmove_number}…\u00a0{san}" if i == 0 else san)
        b.push(move)
    return " ".join(parts)


def _attacks(board: chess.Board, square: int) -> list[int]:
    enemy = not board.color_at(square)
    return sorted((s for s in board.attacks(square) if board.color_at(s) == enemy),
                  key=lambda s: (board.piece_type_at(s) == chess.KING, motifs.VALUES[board.piece_type_at(s)]),
                  reverse=True)


def _threats(board: chess.Board, square: int) -> list[int]:
    return [s for s in _attacks(board, square) if board.piece_type_at(s) != chess.PAWN
            or s in (chess.F2, chess.G2, chess.F7, chess.G7)]


def _opening(board: chess.Board, move: chess.Move, after: chess.Board, name: str | None, en: bool,
             line: list[str] | None = None, mine: bool = True) -> Lesson:
    """Teach the position reached, never the last name or a future variation from the game."""
    start = f"{name}. " if name else ""
    side = ("White" if board.turn else "Black") if en else ("Bílý" if board.turn else "Černý")
    piece = board.piece_type_at(move.from_square)
    sq = move.to_square
    target = _attacks(after, sq)
    if board.is_castling(move):
        return _castle(start, after, move, en)
    if (name and "Colle" in name and move.uci() in ("e2e3", "e7e6")
            and board.piece_at(chess.D4) == chess.Piece(chess.PAWN, chess.WHITE)
            and board.piece_at(chess.D5) == chess.Piece(chess.PAWN, chess.BLACK)):
        if board.turn:
            return Lesson(start + ("White's pawn on e3 supports d4 but limits the bishop on c1. The usual plan is to prepare e4, opening the diagonal for that bishop." if en else
                                   "Bílý pěšec na e3 podpírá střed na d4, ale omezuje střelce na c1. Plánem je připravit postup na e4 a uvolnit střelci cestu."),
                          "Before opening the centre, count how many pieces will help defend the pawn on e4." if en else
                          "Než otevřeš střed, spočítej, kolik figur pomůže krýt pěšce na e4.")
        return Lesson(("Against White's Colle System, Black reinforces d5 with the pawn on e6. That helps challenge a later e4 break, but the bishop on c8 has less room." if en else
                       "Proti bílému systému Colle černý pěšcem na e6 zpevňuje d5. Může tak lépe čelit postupu na e4, ale střelec na c8 má méně prostoru."),
                      "When you copy a pawn structure, check which side can open the centre first." if en else
                      "Při symetrické stavbě pěšců si všimni, kdo může střed otevřít dřív.")
    if piece == chess.PAWN and sq in (chess.E4, chess.E5, chess.D4, chess.D5) and not board.is_capture(move):
        if sq == chess.D5 and after.piece_at(chess.D4) == chess.Piece(chess.PAWN, chess.WHITE):
            return Lesson(start + ("Black's pawn on d5 stops the pawn on d4 and controls e4. The pawn on d5 can itself become a target." if en else
                                   "Černý pěšec na d5 zastavil bílého pěšce na d4 a hlídá e4. Sám se ale může stát cílem útoku."),
                          "When central pawns block each other, look for a pawn on the next file that could challenge them." if en else
                          "Když se pěšci ve středu zablokují, hledej na sousedním sloupci pěšce, který by je mohl napadnout.")
        if chess.square_file(sq) == 4 and chess.square_rank(move.from_square) in (1, 6):
            bishop = chess.F1 if board.turn else chess.F8
            queen = chess.D1 if board.turn else chess.D8
            if (board.piece_at(bishop) == chess.Piece(chess.BISHOP, board.turn)
                    and board.piece_at(queen) == chess.Piece(chess.QUEEN, board.turn)
                    and move.from_square in after.attacks(bishop) and move.from_square in after.attacks(queen)):
                if after.piece_at(chess.E4 if not board.turn else chess.E5) == chess.Piece(chess.PAWN, not board.turn):
                    return Lesson(start + ("The central pawns block each other. Both can still be attacked from the side, so developing a knight can also create a threat." if en else
                                           "Pěšci ve středu se navzájem blokují. Z boku na ně ale pořád můžeš zaútočit a přitom dostat do hry jezdce."),
                                  "Which knight could attack the opposing pawn? Could the other side defend it while developing a piece?" if en else
                                  "Který jezdec může napadnout soupeřova pěšce? Jak by ho soupeř mohl krýt a zároveň vyvinout figuru?",
                                  "When two pawns block each other, look for a neighbouring pawn that could break the deadlock." if en else
                                  "Když se dva pěšci zablokují, hledej vedlejšího pěšce, který by mohl střed otevřít.")
                return Lesson(start + (f"{side} takes space in the centre and opens diagonals for the bishop and queen. "
                                       "The pawn itself can become a target." if en else
                                       f"{side} zabírá místo ve středu a otvírá cestu střelci i dámě. "
                                       "Pěšec vepředu se ale může stát terčem."),
                              "If the pawn comes under attack, can you defend it by bringing out a knight?" if en else
                              "Když soupeř pěšce napadne, můžeš ho krýt a přitom zapojit do hry jezdce?",
                              "Build on that space: bring out the knights and bishops and prepare to castle." if en else
                              "Využij prostor ve středu. Zapoj do hry jezdce a střelce a připrav si rošádu.")
        support = chess.D1 if board.turn else chess.D8
        if (after.piece_at(support) == chess.Piece(chess.QUEEN, board.turn)
                and support in after.attackers(board.turn, sq)):
            field = chess.square_name(sq)
            return Lesson(start + (f"{side} claims space with the pawn on {field}. The queen already guards it, but the centre can still come under attack from the side." if en else
                                   f"{side} zabírá střed pěšcem na {field}. Dáma ho už kryje, ale na střed se dá zaútočit i z boku."),
                          "Once you have a foothold in the centre, develop a knight so it can help hold that ground." if en else
                          "Když máš pěšce ve středu, zapoj do hry jezdce tak, aby ti pomohl střed udržet.")
        return Lesson(start + (f"{side} claims space in the centre. That gives the pieces room, but an advanced pawn can be attacked." if en else
                               f"{side} zabírá střed pěšcem. Figury tím mohou získat víc prostoru, ale vysunutý pěšec se může stát cílem útoku."),
                      "Before pushing a centre pawn, see which neighbouring pawn could support it." if en else
                      "Před postupem ve středu si najdi sousedního pěšce, který ho může podpořit.")
    if piece == chess.PAWN and not board.is_capture(move) and sq == (chess.C4 if board.turn else chess.C5):
        centre = "d5" if board.turn else "d4"
        return Lesson(start + (f"{side} fights for {centre} from the side. The pawn puts pressure on the centre, "
                               "but this move does not develop a knight or bishop." if en else
                               f"{side} bojuje o pole {centre} z boku. Pěšec tak působí na střed, ale jezdec ani střelec se tím ještě do hry nedostanou."),
                      "If the centre opens up, which piece would you want ready to join the fight?" if en else
                      "Kdyby se střed otevřel, kterou figuru bys chtěl mít připravenou k boji?",
                      "If the c-pawn trades for a central pawn, which rook could use the c-file?" if en else
                      "Kdyby se pěšec ze sloupce c vyměnil za středového, která věž by mohla využít sloupec c?")
    if piece == chess.PAWN and not board.is_capture(move):
        centre = chess.D4 if board.turn else chess.D5
        bishop = chess.C1 if board.turn else chess.C8
        if (centre in after.attacks(sq) and after.piece_at(centre) == chess.Piece(chess.PAWN, board.turn)
                and after.piece_at(bishop) == chess.Piece(chess.BISHOP, board.turn) and sq in after.attacks(bishop)):
            return Lesson(start + (f"The pawn supports the centre pawn on {chess.square_name(centre)}, but it also blocks the bishop's diagonal from {chess.square_name(bishop)}." if en else
                                   f"Pěšec podpírá středového pěšce na {chess.square_name(centre)}, ale zároveň přehrazuje cestu střelci z {chess.square_name(bishop)}."),
                          "Before building a pawn chain, decide where the bishop behind it could come out." if en else
                          "Než postavíš řetěz pěšců, rozmysli si, kudy dostaneš do hry střelce za ním.",
                          "Could you bring the bishop out before closing that diagonal?" if en else
                          "Šel by střelec zapojit do hry ještě před uzavřením diagonály?")
        centres = [chess.square_name(s) for s in after.attacks(sq) if s in (chess.D4, chess.D5, chess.E4, chess.E5)]
        if centres:
            return Lesson(start + (f"The pawn controls {centres[0]}. That can support a later push, but it costs time that could go into developing a piece." if en else
                                   f"Pěšec kontroluje pole {centres[0]}. Může tak podpořit další postup, ale stojí to čas na vývin figur."),
                          "Before another pawn move, check which bishop still needs a way out." if en else
                          "Před dalším tahem pěšcem zkontroluj, který střelec ještě potřebuje cestu ven.")
    if board.is_capture(move):
        victim = _target(board, C.capture_square(board, move), en)
        return Lesson(start + (f"{side} takes {victim}. Opening a line can help either side, not just the one that captures." if en else
                               f"{side} bere {victim}. Otevření prostoru může pomoct oběma stranám, nejen té, která bere."),
                      "Which bishop or rook could use the newly opened line?" if en else
                      "Který střelec nebo věž by mohl využít nově otevřenou cestu?")
    if piece in (chess.KNIGHT, chess.BISHOP):
        actor = _piece(piece, en)
        weak = chess.F7 if board.turn else chess.F2
        if (weak in target and after.piece_type_at(weak) == chess.PAWN
                and after.attackers(not board.turn, weak) == after.pieces(chess.KING, not board.turn)):
            field = chess.square_name(weak)
            return Lesson(start + (f"The {actor} targets {chess.square_name(weak)}, a pawn only the king guards. Taking it too soon can cost a whole piece for a pawn." if en else
                                   f"{actor.capitalize()} míří na pěšce na {chess.square_name(weak)}. Kryje ho jen král. Při ukvapeném braní ale můžeš dát za pěšce celou figuru."),
                          f"Before going after {field}, check whether your own king is safe." if en else
                          f"Než se pustíš do útoku na {field}, zkontroluj bezpečí vlastního krále.")
        defended = [s for s in after.attacks(sq) if after.color_at(s) == board.turn and after.is_attacked_by(not board.turn, s)]
        if defended and not target:
            victim = _target(after, defended[0], en)
            return Lesson(start + (f"The {actor} helps defend {victim} while joining the game. Moving it away could leave that target short of cover." if en else
                                   f"{actor.capitalize()} se zapojuje do hry a zároveň kryje {victim}. Při odchodu může tahle ochrana chybět."),
                          "Can you defend and develop with the same move?" if en else
                          "Dá se bránit a přitom vyvíjet figuru jediným tahem?",
                          "Before you chase an attacker, check what your defending piece protects." if en else
                          "Než se vydáš za útočníkem, zkontroluj, co tvoje figura chrání.")
        if target:
            victim = _target(after, target[0], en)
            idea = (f"The {actor} attacks {victim}. That gives the other side a problem to solve, but an attack is not a guaranteed gain." if en else
                    f"{actor.capitalize()} napadá {victim}. Soupeř tak má co řešit, samotný útok ale ještě neznamená zisk.")
        else:
            centre = [chess.square_name(s) for s in after.attacks(sq) if s in (chess.D4, chess.D5, chess.E4, chess.E5)]
            if centre:
                idea = (f"The {actor} helps control {centre[0]}. It can influence the centre without occupying it, but a pawn push could chase it away." if en else
                        f"{actor.capitalize()} působí na pole {centre[0]}. Může tak bojovat o střed i z dálky, postup pěšce ho ale může zahnat.")
            else:
                protected = [s for s in after.attacks(sq) if after.color_at(s) == board.turn]
                if protected:
                    victim = _target(after, protected[0], en)
                    idea = (f"The {actor} guards {victim}. That protection could disappear if it moves again." if en else
                            f"{actor.capitalize()} kryje {victim}. Při dalším přesunu by tahle ochrana mohla chybět.")
                else:
                    idea = (f"{side} moves the {actor} to {chess.square_name(sq)}. A second move with it could delay development." if en else
                            f"{side} staví {_piece(piece, en, True)} na {chess.square_name(sq)}. Další přesun stejné figury by mohl zdržet vývin.")
        field = chess.square_name(sq)
        return Lesson(start + idea,
                      f"Look for two jobs when developing a piece. What can it attack and defend from {field}?" if en else
                      f"Při vývinu hledej pro figuru dva úkoly. Co může z {field} napadnout a co krýt?",
                      f"If a pawn chased the piece from {field}, where could it go and still be useful?" if en else
                      f"Kdyby pěšec figuru z {field} zahnal, kde by mohla zůstat užitečná?")
    if piece == chess.PAWN:
        controlled = [chess.square_name(s) for s in after.attacks(sq)]
        if controlled:
            squares = (" and " if en else " a ").join(controlled)
            return Lesson(start + (f"The pawn controls {squares}." if en else f"Pěšec teď hlídá {squares}.")
                          + _given_up(board, move, after, line, en, mine),
                          "Before a pawn move, compare the squares it will guard with the ones it gives up." if en else
                          "Před tahem pěšcem porovnej pole, která začne krýt, s těmi, která opustí.")
    return Lesson(start + (f"{side} brings the {_piece(piece, en)} to {chess.square_name(sq)}. A piece can be active here, but moving it again may delay development." if en else
                           f"{side} staví {_piece(piece, en, True)} na {chess.square_name(sq)}. Aktivní postavení má cenu, další tah stejnou figurou ale může zdržet vývin."),
                  "Which piece is still waiting to join the game?" if en else "Která figura ještě čeká na zapojení do hry?")


def _castle(start: str, after: chess.Board, move: chess.Move, en: bool) -> Lesson:
    rook = (move.from_square + move.to_square) // 2
    king = after.king(after.turn)
    field = chess.square_name(rook)
    point = (f"Castling takes the king out of the centre and brings the rook to {field}." if en else
             f"Rošáda odvádí krále ze středu a staví věž na {field}.")
    blockers = chess.SquareSet(chess.between(rook, king) & after.occupied)
    if chess.square_file(king) == chess.square_file(rook) and len(blockers) == 1:
        square = next(iter(blockers))
        probe = after.copy(stack=False)
        probe.push(chess.Move.null())
        if (not after.is_check() and after.color_at(square) == probe.turn
                and any(probe.gives_check(m) and m.to_square not in chess.SquareSet(chess.between(rook, king))
                        for m in probe.generate_legal_moves(from_mask=1 << square))):
            blocker = _target(after, square, en, False)
            point += (f" Only {blocker} blocks its line to the king on {chess.square_name(king)}. Moving it could uncover check." if en else
                      f" Mezi věží a králem na {chess.square_name(king)} stojí jen {blocker}. Když uhne, může přijít odtažný šach.")
            return Lesson(start + point, "Look along a rook’s file. Can you move a friendly piece out of its way with a threat?" if en else
                          "Podívej se po sloupci věže. Může překážející figura při odskoku ještě něco napadnout?")
    return Lesson(start + point,
                  "After castling, which open file could the rook use?" if en else
                  "Který otevřený sloupec by mohla po rošádě využít věž?")


def _trade(before: chess.Board, take: chess.Move, after: chess.Board, reply: chess.Move,
           mine: bool, actual: bool, en: bool, *, swing: float | None = None) -> str:
    """Do not price an unfinished exchange or recommend a recapture that can itself be taken.

    ``swing`` is the player's evaluation change; a count whose sign contradicts it is left out.
    """
    first = _actor(before, take, en, mine).capitalize()
    second = _actor(after, reply, en, not mine)
    victim = _target(before, C.capture_square(before, take), en)
    recaptured = _piece(after.piece_type_at(take.to_square), en, True)
    end = after.copy(stack=False)
    end.push(reply)
    player = before.turn if mine else not before.turn
    delta = motifs.balance(end, player) - motifs.balance(before, player)
    further = _recapture(end, reply.to_square, None)
    if further and not actual:
        lead = f"{first} takes {victim}." if en else f"{first} bere {victim}."
        return lead + " " + _capture_risk(after, reply, end, further, not mine, en)
    point = (f"{first} takes {victim}. {second.capitalize()} {'takes' if actual else 'could take'} the {recaptured} back." if en else
             f"{first} bere {victim}. {second.capitalize()} {'dobírá' if actual else 'může dobrat'} {recaptured}.")
    if further:
        return point + (" Another capture is possible, so the count is not final." if en else
                        " Na stejném poli se dá brát dál, takže výměna ještě není u konce.")
    if delta and _contradicts(delta, swing):
        return point
    return point + _balance(delta, en, actual, before, end, player)


def _capture_risk(board: chess.Board, take: chess.Move, after: chess.Board, reply: chess.Move,
                  mine: bool, en: bool) -> str:
    actor = _actor(board, take, en, mine)
    defender = _actor(after, reply, en, not mine)
    square = chess.square_name(take.to_square)
    if (not take.promotion and motifs.VALUES[after.piece_type_at(take.to_square)] > motifs.VALUES[board.piece_type_at(C.capture_square(board, take))]
            and not _recapture_after(after, reply)):
        victim = _piece(board.piece_type_at(take.from_square), en, True)
        verb = "vzal" if C.CS[after.piece_type_at(reply.from_square)][4] == "m" else "vzala"
        return (f"Taking again with {actor} would lose material: {defender} could take it on {square}." if en else
                f"Další braní by stálo materiál: {defender} by na {square} {verb} {victim} z {chess.square_name(take.from_square)}.")
    if en:
        return f"If {actor} took on {square}, {defender} could capture it there."
    male = C.CS[board.piece_type_at(take.from_square)][4] == "m"
    return (f"Kdyby {actor} {'vzal' if male else 'vzala'} na {square}, "
            f"může {'ho' if male else 'ji'} hned vzít {defender}.")


def _units(n: int, en: bool) -> str:
    n = abs(n)
    if en:
        return "point" if n == 1 else "points"
    return "bod" if n == 1 else "body" if n < 5 else "bodů"


def _overall(end: chess.Board, human: chess.Color, en: bool, actual: bool) -> str:
    """An even trade leaves the balance where it was: "level" only when the material really is level."""
    total = motifs.balance(end, human)
    if not total:
        return (" Material stays level." if en else " Materiál zůstal vyrovnaný.") if actual else (
            " Material would stay level." if en else " Materiál by zůstal vyrovnaný.")
    n, units = abs(total), _units(total, en)
    if en:
        who = (f"you {'are' if actual else 'would be'} still {n} {units} up" if total > 0 else
               f"your opponent {'is' if actual else 'would be'} still {n} {units} up")
        return f" The exchange {'left' if actual else 'would leave'} the material balance unchanged ({who})."
    who = (f"{'máš' if actual else 'měl bys'} dál o {n} {units} víc" if total > 0 else
           f"soupeř {'má' if actual else 'by měl'} dál o {n} {units} víc")
    return f" Výměna na celkovém poměru materiálu {'nic nezměnila' if actual else 'by nic nezměnila'} ({who})."


def _verdict(effects: list[insight.Effect], human: chess.Color, en: bool, white_gain: float | None) -> str:
    """Who profited from an even trade, only when every structural effect favours one side and Stockfish agrees."""
    structural = sorted((e for e in effects if e.kind in positional.STRUCTURAL and positional.sentence(e, human, en)),
                        key=lambda e: positional.ORDER.index(e.kind))
    if white_gain is None or not structural or len({e.side for e in structural}) != 1:
        return ""
    side = structural[0].side
    if (white_gain if side == chess.WHITE else -white_gain) < positional.VERDICT_GAIN:
        return ""
    first = positional.sentence(structural[0], human, en)
    good = side == human
    lead = ("The trade helped you." if good else "The trade helped your opponent.") if en else (
        "Výměna pomohla tobě." if good else "Výměna pomohla soupeři.")
    text = f"{lead} {first}"
    if len(structural) > 1:
        text += " " + positional.sentence(structural[1], human, en)
    return " " + text


def _balance(delta: int, en: bool, actual: bool, start: chess.Board | None = None, end: chess.Board | None = None,
             human: chess.Color | None = None, white_gain: float | None = None) -> str:
    """The material result of one exchange. ``white_gain`` (White's expected-score change over a played
    exchange) allows a verdict about who profited from an even trade."""
    if not delta:
        if start is None or end is None or human is None:
            return ""
        effects = insight.effects(start, end)
        if actual and (verdict := _verdict(effects, human, en, white_gain)):
            return verdict
        found = positional.describe(effects, human, en, actual=None if actual else False)
        if found:
            return " " + found
        return _overall(end, human, en, actual)
    if en:
        return f" In that trade you {'' if actual else 'would '}{'gain' if delta > 0 else 'lose'} {abs(delta)} {_units(delta, en)} of material."
    verb = ("získáš" if delta > 0 else "ztratíš") if actual else ("bys získal" if delta > 0 else "bys ztratil")
    return f" V té výměně {verb} {abs(delta)} {_units(delta, en)} materiálu."


# A line is counted for at least this many plies and then while captures, checks or promotions continue.
LINE_MIN = 4
LINE_MAX = 12
# A material claim whose sign contradicts an engine swing of this size is not stated.
CONTRADICTION = 0.05
# Level material is not worth mentioning when the evaluation moved this much.
LEVEL_SWING = 0.15


def _line(board: chess.Board, ucis: list[str]) -> list[chess.Move]:
    """A legal line until the position is quiet, never cut between a capture and its recapture."""
    b = board.copy(stack=False)
    played: list[chess.Move] = []
    ended = False
    for uci in ucis[:LINE_MAX]:
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        if len(played) >= LINE_MIN and not (b.is_capture(move) or b.is_check() or b.gives_check(move) or move.promotion):
            ended = True
            break
        b.push(move)
        played.append(move)
    if not ended and played:
        last = b.pop()
        capture = b.is_capture(last)
        b.push(last)
        if capture and any(C.capture_square(b, m) == last.to_square for m in b.generate_legal_captures()):
            played.pop()
    return played


def _line_count(board: chess.Board, line: list[chess.Move], human: chess.Color) -> int:
    b = board.copy(stack=False)
    for move in line:
        b.push(move)
    return motifs.balance(b, human) - motifs.balance(board, human)


def _contradicts(count: int, swing: float | None) -> bool:
    """A material count that the engine's evaluation does not support."""
    return swing is not None and count * swing < 0 and abs(swing) >= CONTRADICTION


def _count_sentence(board: chess.Board, line: list[chess.Move], human: chess.Color, en: bool,
                    swing: float | None) -> str:
    """The material result of Stockfish's whole line, or nothing when the evaluation contradicts it."""
    count = _line_count(board, line, human)
    if _contradicts(count, swing):
        return ""
    shown = _numbered(board, [m.uci() for m in line], en, len(line))
    if count:
        if en:
            return f" Over Stockfish’s line {shown} you would {'gain' if count > 0 else 'lose'} {abs(count)} {_units(count, en)} of material in total."
        return f" Ve variantě Stockfishe {shown} bys celkem {'získal' if count > 0 else 'ztratil'} {abs(count)} {_units(count, en)} materiálu."
    text = f" Over Stockfish’s line {shown} the material comes out even." if en else f" Ve variantě Stockfishe {shown} vyjde materiál nastejno."
    if swing is not None and abs(swing) >= LEVEL_SWING:
        text += ((" Even so, Stockfish then rates the position clearly better for " + ("you." if swing > 0 else "your opponent.")) if en else
                 (" Stockfish přesto potom hodnotí pozici výrazně lépe pro " + ("tebe." if swing > 0 else "soupeře.")))
    return text


def _gender(piece: int) -> bool:
    """True for a Czech masculine piece name (král, jezdec, střelec, pěšec)."""
    return C.CS[piece][4] == "m"


def _goes(board: chess.Board, move: chess.Move, en: bool) -> str:
    """The verb phrase for a move after its actor: a capture takes, castling castles, anything else moves."""
    if board.is_castling(move):
        return "castles" if en else "rošuje"
    if board.is_capture(move):
        victim = _target(board, C.capture_square(board, move), en)
        return f"takes {victim}" if en else f"bere {victim}"
    where = chess.square_name(move.to_square)
    return f"moves to {where}" if en else f"táhne na {where}"


# Only the opponent's first replies count: a square given up and used much later is not this move's consequence.
USED_PLIES = 4


def _used(after: chess.Board, squares: set[int], line: list[str] | None, en: bool) -> tuple[int, str] | None:
    """The first of ``squares`` that the opponent moves to in Stockfish's line, with that move in notation."""
    if not line or not squares:
        return None
    b = after.copy(stack=False)
    for k, uci in enumerate(line[:USED_PLIES]):
        try:
            mv = b.parse_uci(uci)
        except ValueError:
            return None
        if k % 2 == 0 and mv.to_square in squares:
            san = b.san(mv)
            return mv.to_square, san if en else to_czech(san)
        b.push(mv)
    return None


def _given_up(board: chess.Board, move: chess.Move, after: chess.Board, line: list[str] | None, en: bool,
              mine: bool) -> str:
    """A pawn's old squares matter only when no pawn covers them any more and the opponent uses one at once."""
    color = board.turn
    pawns = after.pieces(chess.PAWN, color)
    left = {s for s in board.attacks(move.from_square)
            if not any(s in after.attacks(p) for p in pawns) and after.color_at(s) != color}
    used = _used(after, left, line, en)
    if not used:
        return ""
    field, san = chess.square_name(used[0]), used[1]
    if en:
        who = "your opponent" if mine else "you"
        return f" No pawn covers {field} any more, and {who} can use it at once ({san})."
    who = "soupeř ho může hned využít" if mine else "můžeš ho hned využít"
    return f" Pole {field} už žádný pěšec nekryje a {who} ({san})."


def _follow_up(boards: list[chess.Board], line: list[chess.Move], j: int, human: chess.Color, en: bool) -> str:
    """Line move ``j`` after an exchange in words, when it captures or forks: the part a one-capture count misses."""
    if j >= len(line) or j < 2:
        return ""
    pos, move, prev = boards[j], line[j], line[j-1]
    after = boards[j+1]
    prev_san = boards[j-1].san(prev) if en else to_czech(boards[j-1].san(prev))
    actor = _actor(pos, move, en, pos.turn == human)
    check = (" with check" if en else " se šachem") if after.is_check() else ""
    if pos.is_capture(move):
        square = C.capture_square(pos, move)
        target = _target(pos, square, en)
        text = (f" After {prev_san}, though, {actor} takes {target}{check}" if en else
                f" Po {prev_san} ale {actor} vezme {target}{check}")
        defended = any(C.capture_square(after, m) == move.to_square for m in after.generate_legal_captures())
        moved = boards[j-1].piece_type_at(prev.from_square)
        uncovered = line[j-2]
        if (not defended and boards[j-1].color_at(prev.from_square) == pos.color_at(square)
                and square in boards[j-1].attacks(prev.from_square) and square != prev.to_square):
            piece = _piece(moved, en)
            if en:
                text += f", because the {piece} that guarded it has moved away"
            else:
                which = "kterého" if _gender(pos.piece_type_at(square)) else "kterou"
                text += f", {which} {piece} přestal{'' if _gender(moved) else 'a'} krýt"
        elif (boards[j-2].color_at(uncovered.from_square) == pos.turn
                and uncovered.from_square in chess.SquareSet(chess.between(move.from_square, move.to_square))):
            opener = boards[j-2].piece_type_at(uncovered.from_square)
            origin = chess.square_name(uncovered.from_square)
            if en:
                text += f": the {_piece(opener, en)} opened that line by leaving {origin}"
            else:
                text += (f": cestu {'mu' if _gender(pos.piece_type_at(move.from_square)) else 'jí'} otevřel"
                         f"{'' if _gender(opener) else 'a'} {_piece(opener, en)} odchodem z {origin}")
        return text + "."
    targets = motifs.forks(pos, move)
    if targets:
        a, c = (_target(after, s, en) for s in targets[:2])
        where = chess.square_name(move.to_square)
        return (f" After {prev_san}, though, {actor} goes to {where}{check} and attacks both {a} and {c}." if en else
                f" Po {prev_san} ale {actor} táhne na {where}{check} a napadne zároveň {a} i {c}.")
    return ""


def _follow_theme(boards: list[chess.Board], line: list[chess.Move], j: int) -> str:
    """The mechanism behind ``_follow_up``: fork, deflection, discovered attack or a longer exchange."""
    if j >= len(line) or j < 2:
        return "exchange_line"
    pos, move, prev = boards[j], line[j], line[j-1]
    if not pos.is_capture(move):
        return "fork" if motifs.forks(pos, move) else "exchange_line"
    square = C.capture_square(pos, move)
    after = boards[j+1]
    defended = any(C.capture_square(after, m) == move.to_square for m in after.generate_legal_captures())
    if (not defended and boards[j-1].color_at(prev.from_square) == pos.color_at(square)
            and square in boards[j-1].attacks(prev.from_square) and square != prev.to_square):
        return "deflection"
    uncovered = line[j-2]
    if (boards[j-2].color_at(uncovered.from_square) == pos.turn
            and uncovered.from_square in chess.SquareSet(chess.between(move.from_square, move.to_square))):
        return "discovered"
    return "exchange_line"


def _boards(board: chess.Board, line: list[chess.Move]) -> list[chess.Board]:
    out = [board.copy(stack=False)]
    for move in line:
        b = out[-1].copy(stack=False)
        b.push(move)
        out.append(b)
    return out


def _punish(b: chess.Board, recapture: chess.Move, human: chess.Color, en: bool) -> tuple[str, str] | None:
    """After a recapture the engine avoided: a verified win of a rook or queen, or a fork with check."""
    c = b.copy(stack=False)
    c.push(recapture)
    found = None
    for move in c.legal_moves:
        targets = motifs.forks(c, move)
        if targets and any(c.piece_type_at(t) == chess.KING for t in targets) and any(
                motifs.VALUES[c.piece_type_at(t)] >= 5 for t in targets):
            gain = max(motifs.VALUES[c.piece_type_at(t)] for t in targets)
            if not found or gain > found[0]:
                found = (gain, move, "fork")
            continue
        if not c.is_capture(move) or c.is_en_passant(move):
            continue
        value = motifs.VALUES[c.piece_type_at(move.to_square)]
        if value < 5:
            continue
        d = c.copy(stack=False)
        d.push(move)
        back = any(m.to_square == move.to_square for m in d.generate_legal_captures())
        gain = value - (motifs.VALUES[c.piece_type_at(move.from_square)] if back else 0)
        if gain >= 3 and (not found or gain > found[0]):
            found = (gain, move, "capture")
    if not found:
        return None
    _, move, kind = found
    taker = _actor(b, recapture, en, b.turn == human)
    field = chess.square_name(recapture.to_square)
    san = c.san(move) if en else to_czech(c.san(move))
    if en:
        lead = f" If {taker} took back on {field}, "
    else:
        lead = f" Kdyby {taker} dobral{'' if _gender(b.piece_type_at(recapture.from_square)) else 'a'} na {field}, "
    if kind == "fork":
        d = c.copy(stack=False)
        d.push(move)
        a, other_target = (_target(d, s, en) for s in motifs.forks(c, move)[:2])
        return (lead + (f"{san} would fork {a} and {other_target}." if en else
                        f"přišla by vidlička {san} na {a} i {other_target}."), "fork")
    actor = _actor(c, move, en, c.turn == human)
    target = _target(c, move.to_square, en)
    verb = "vzal" if _gender(c.piece_type_at(move.from_square)) else "vzala"
    return (lead + (f"{actor} would take {target}." if en else f"{actor} by {verb} {target}."),
            "deflection" if move.to_square in b.attacks(recapture.from_square) else "loose_piece")


def _uncovered(after: chess.Board, reply: chess.Move, en: bool, human: chess.Color) -> str:
    """A line piece of the replying side that ``reply`` unmasks onto an enemy piece worth at least a knight."""
    b = after.copy(stack=False)
    b.push(reply)
    side = after.turn
    for source in b.pieces(chess.BISHOP, side) | b.pieces(chess.ROOK, side) | b.pieces(chess.QUEEN, side):
        for square in b.attacks(source):
            piece = b.piece_at(square)
            if (not piece or piece.color == side or piece.piece_type == chess.KING or square == reply.to_square
                    or motifs.VALUES[piece.piece_type] < 3
                    or reply.from_square not in chess.SquareSet(chess.between(source, square))):
                continue
            unit = after.piece_type_at(reply.from_square)
            slider = _actor(b, chess.Move(source, square), en, side == human)
            victim = _target(b, square, en)
            return (f" It also uncovers an attack: {slider} now hits {victim}." if en else
                    f" Navíc tím odkryl{'' if _gender(unit) else 'a'} útok: {slider} teď napadá {victim}.")
    return ""


EXCHANGE_HABITS = {
    "deflection": ("Before you take back on {field}, check what the recapturing piece stops guarding.",
                   "Než dobereš na {field}, zkontroluj, co dobírající figura přestane krýt."),
    "discovered": ("When an enemy piece stands in front of their queen or rook, expect it to jump away with a capture and uncover an attack.",
                   "Když soupeřova figura stojí před jeho dámou nebo věží, počítej s tím, že odskočí s braním a odkryje útok."),
    "fork": ("Play the exchange on {field} to the end: is there a fork after the recapture?",
             "Dopočítej výměnu na {field} až do konce: nepřijde po dobrání vidlička?"),
    "exchange_line": ("Play the exchange on {field} to the end: what comes after the forced recapture?",
                      "Dopočítej výměnu na {field} až do konce: co přijde po vynuceném dobrání?"),
    "loose_piece": ("If your opponent can capture on {field}, check what would be left unguarded after you take back.",
                    "Když soupeř může brát na {field}, ověř, co by po dobrání zůstalo nekryté."),
}


def _exchange_habit(theme: str, field: str, en: bool) -> str:
    texts = EXCHANGE_HABITS.get(theme, EXCHANGE_HABITS["exchange_line"])
    return texts[0 if en else 1].format(field=field)


def _engine_exchange(before: chess.Board, move: chess.Move, after: chess.Board, reply: chess.Move, pv: list[str],
                     mine: bool, en: bool, swing: float | None, lead: str, target: str, check: str) -> Lesson | None:
    """Stockfish's capture counted to a quiet position, so a recapture it avoids is never sold as the main line."""
    human = before.turn if mine else not before.turn
    try:
        line = _line(before, [move.uci(), *pv])
    except ValueError:
        return None
    if len(line) < 2 or line[1] != reply:
        return None
    boards = _boards(before, line)
    b = boards[2]
    field = chess.square_name(reply.to_square)
    head = lead + (f"takes {target}{check}." if en else f"bere {target}{check}.")
    uncovered = _uncovered(after, reply, en, human)
    takes = [m for m in b.generate_legal_captures() if m.to_square == reply.to_square]
    if len(line) > 2 and line[2] in takes:
        follow = _follow_up(boards, line, 3, human, en)
        if not follow:
            return None
        theme = _follow_theme(boards, line, 3)
        if theme == "exchange_line" and uncovered:
            theme = "discovered"
        # The follow-up already explains a discovered capture; do not announce the same attack twice.
        lead_in = head if _follow_theme(boards, line, 3) == "discovered" else head + uncovered
        return Lesson(lead_in + follow + _count_sentence(before, line, human, en, swing),
                      _exchange_habit(theme, field, en), theme=theme)
    head += uncovered
    if not takes:
        return None
    later = any(boards[k].is_capture(line[k]) and line[k].to_square == reply.to_square and boards[k].turn == b.turn
                for k in range(3, len(line)))
    found = next(((m, p) for m in takes if (p := _punish(b, m, human, en))), None)
    if found:
        text, theme = found[1]
    else:
        theme = "discovered" if uncovered else "loose_piece"
        text = "" if later else (" Stockfish would not take back here." if en else " Stockfish tu nedobírá.")
    return Lesson(head + text + _count_sentence(before, line, human, en, swing), _exchange_habit(theme, field, en), theme=theme)


BY_PIECE = {chess.PAWN: "pěšcem", chess.KNIGHT: "jezdcem", chess.BISHOP: "střelcem", chess.ROOK: "věží",
            chess.QUEEN: "dámou", chess.KING: "králem"}
# The player lost material in a played exchange, yet Stockfish barely moved: the number alone would mislead.
STEADY_SWING = 0.05
STEADY_CP = 100


def _human_cp(evaluation: dict, human: chess.Color) -> int | None:
    if evaluation.get("mate") is not None or evaluation.get("cp") is None:
        return None
    return evaluation["cp"] if human == chess.WHITE else -evaluation["cp"]


def _settled_trade(positions: list[dict], moves: list[dict], first: int, last: int, delta: int,
                   human: chess.Color, en: bool) -> str:
    """A played exchange that cost the player material while the engine's verdict stayed about the same: say so,
    and when the player's capturing piece was already attacked by a cheaper one, name that attacker. In a decided
    game the win chance barely moves whatever happens, so there the centipawn score must stay within a pawn and
    the cheaper attacker must explain the trade."""
    if delta >= 0:
        return ""
    color = "white" if human == chess.WHITE else "black"
    start, end = positions[first]["eval"], positions[last + 1]["eval"]
    before = ep(start, color)
    board = chess.Board(positions[first]["fen"])
    move = chess.Move.from_uci(moves[first]["uci"])
    piece = board.piece_type_at(move.from_square)
    cheaper = [] if board.turn != human or piece is None or piece == chess.KING else [
        sq for sq in board.attackers(not human, move.from_square)
        if motifs.VALUES[board.piece_type_at(sq)] < motifs.VALUES[piece]]
    if 0.1 <= before <= 0.9:
        if ep(end, color) - before < -STEADY_SWING:
            return ""
    else:
        cp_before, cp_after = _human_cp(start, human), _human_cp(end, human)
        if not cheaper or cp_before is None or cp_after is None or cp_after - cp_before < -STEADY_CP:
            return ""
    n = abs(delta)
    if en:
        text = (f" In that trade you give up {n} {_units(delta, en)} of material, yet Stockfish rates the position "
                "about the same as before.")
    else:
        text = f" V té výměně přijdeš o {n} {_units(delta, en)} materiálu, Stockfish ale hodnotí pozici zhruba stejně jako předtím."
    if not cheaper:
        return text
    attacker = min(board.piece_type_at(sq) for sq in cheaper)
    field = chess.square_name(move.from_square)
    if en:
        return text + f" Your {_piece(piece, en)} on {field} was already attacked by a {_piece(attacker, en)}."
    if C.CS[piece][4] == "m":
        return text + f" Tvůj {_piece(piece, en)} na {field} byl totiž napadený {BY_PIECE[attacker]}."
    return text + f" Tvoje {_piece(piece, en)} na {field} byla totiž napadená {BY_PIECE[attacker]}."


def _exchange(analysis: dict, ply: int, en: bool) -> Lesson | None:
    """Count the entire recorded sequence on this square, separately from unplayed captures."""
    moves, positions = analysis["moves"], analysis["positions"]
    square = moves[ply]["captureSquare"]
    first = last = ply
    while first and moves[first-1]["captureSquare"] == square:
        first -= 1
    while last + 1 < len(moves) and moves[last+1]["captureSquare"] == square:
        last += 1
    if first == last or (ply == first and not positions[ply+1].get("played")):
        return None
    m = moves[ply]
    before = chess.Board(positions[ply]["fen"])
    move = before.parse_uci(m["uci"])
    player = before.turn if m["by"] == "human" else not before.turn
    start, end = (chess.Board(positions[i]["fen"]) for i in (first, last+1))
    delta = motifs.balance(end, player) - motifs.balance(start, player)
    actor = _actor(before, move, en, player == before.turn).capitalize()
    taken = _target(before, C.capture_square(before, move), en)
    final = _target(end, square, en, False)
    point = f"{actor} takes {taken}." if en else f"{actor} bere {taken}."
    if ply == first and last == first + 1:
        middle = chess.Board(positions[last]["fen"])
        reply = middle.parse_uci(moves[last]["uci"])
        second = _actor(middle, reply, en, player == middle.turn).capitalize()
        recaptured = _piece(middle.piece_type_at(square), en, True)
        point += (f" {second} takes the {recaptured} back." if en else f" {second} dobírá {recaptured}.")
        if _recapture(end, square, None):
            point += (" The exchange stopped there in the game." if en else " Tím v partii výměna skončila.")
    elif ply != last:
        point += (f" In the game, the exchange ends with {final}." if en else
                  f" V partii po všech braních zůstává {final}.")
    elif last == first + 1:
        point = (f"{actor} takes {taken} in return, ending the exchange in the game." if en else
                 f"{actor} dobírá {taken}. Tím v partii výměna skončila.")
    white_gain = None
    if not delta:
        white_gain = white_ep(positions[last+1]["eval"]) - white_ep(positions[first]["eval"])
    point += _settled_trade(positions, moves, first, last, delta, player, en) or \
        _balance(delta, en, True, start, end, player, white_gain)
    if ply == last:
        take = _recapture(end, square, None)
        if take:
            option = end.copy(stack=False)
            option.push(take)
            reply = _recapture(option, take.to_square, None)
            if reply:
                point += " " + _capture_risk(end, take, option, reply, end.turn == player, en)
                return Lesson(point, "Before taking again, compare the value of the target with the piece you would risk." if en else
                              "Než budeš brát dál, porovnej cenu cíle s hodnotou figury, kterou riskuješ.", theme="exchange_count")
        habit = ("After the last capture, check whether the piece left on the square is safe." if en else
                 "Po posledním braní zkontroluj, jestli figura, která na poli zůstala, stojí bezpečně.")
    elif ply == first:
        habit = ("Before starting an exchange, count how many pieces on each side can join in." if en else
                 "Než začneš měnit, spočítej, kolik figur na každé straně se může do výměny zapojit.")
    elif ply == last - 1:
        habit = ("Before counting a gain, check which piece can take back last." if en else
                 "Než si započítáš zisk, ověř si, která figura může dobrat jako poslední.")
    else:
        field = chess.square_name(square)
        habit = (f"Which piece could take on {field} next? Follow the exchange until neither side wants to take again." if en else
                 f"Která figura může na {field} brát teď? Počítej dál, dokud se ještě někomu vyplatí brát.") if (ply - first) % 2 else (
                     "Has the last capture opened a line for a piece behind it?" if en else
                     "Neotevřelo poslední braní cestu další figuře v pozadí?")
    return Lesson(point, habit, theme="exchange_count")


def _recapture(after: chess.Board, square: int, played: str | None) -> chess.Move | None:
    candidates = [m for m in after.generate_legal_captures() if C.capture_square(after, m) == square]
    return next((m for m in candidates if m.uci() == played), candidates[0] if candidates else None)


def _exposed_move(after: chess.Board, move: chess.Move, mine: bool, en: bool) -> Lesson | None:
    """The piece that moved can now be taken, not a second piece on the same square."""
    square = move.to_square
    unit = after.piece_type_at(square)
    if unit in (chess.PAWN, chess.KING) or after.is_attacked_by(not after.turn, square):
        return None
    attackers = {m.from_square for m in after.generate_legal_captures(to_mask=1 << square)}
    if not attackers:
        return None
    field = chess.square_name(square)
    pawn_pair = len(attackers.intersection(after.pieces(chess.PAWN, after.turn))) == 2
    if en:
        owner = "You left your" if mine else "Your opponent left their"
        risk = "two pawns could take it" if pawn_pair else f"{_target(after, min(attackers), en)} could take it"
        point = f"{owner} {_piece(unit, en)} undefended on {field}, where {risk}."
    else:
        owner = "jsi postavil" if mine else "soupeř postavil"
        risk = "dvou pěšců" if pawn_pair else "soupeřovy figury" if mine else "tvé figury"
        pronoun = "ho" if C.CS[unit][4] == "m" else "ji"
        point = f"Na {field} {owner} {_piece(unit, en, True)} na dosah {risk} a nikdo {pronoun} nekryl."
    return Lesson(point, "Before moving, check who can take your piece on its new square and who protects it." if en else
                  "Než táhneš, ověř si, kdo může tvou figuru na novém poli vzít a kdo ji kryje.", theme="unguarded")


def _missed_capture(before: chess.Board, move: chess.Move, best: chess.Move, after: chess.Board,
                    played: str | None, mine: bool, en: bool) -> Lesson | None:
    """The engine could take an unguarded piece which actually escaped on the next move."""
    if not before.is_capture(best) or not played:
        return None
    square = C.capture_square(before, best)
    piece = before.piece_type_at(square)
    reply = after.parse_uci(played)
    if (piece == chess.PAWN or before.is_attacked_by(not before.turn, square)
            or reply.from_square != square or _recapture_after(after, reply)):
        return None
    target = _target(before, square, en)
    field = chess.square_name(reply.to_square)
    san = before.san(move)
    if en:
        who, owner = ("You", "your opponent’s") if mine else ("Your opponent", "your")
        point = f"{who} could have taken {owner} undefended {target.removeprefix('the ')} instead of playing {san}."
        point += f" The {_piece(piece, en)} escaped to {field}."
    else:
        who = "Mohl jsi" if mine else "Soupeř mohl"
        owner = ("soupeřova" if mine else "tvého") if C.CS[piece][4] == "m" else ("soupeřovu" if mine else "tvou")
        adjective = "nekrytého" if C.CS[piece][4] == "m" else "nekrytou"
        verb = "unikl" if C.CS[piece][4] == "m" else "unikla"
        point = f"{who} místo {to_czech(san)} vzít {owner} {adjective} {target}."
        point += f" {_piece(piece, en).capitalize()} tak {verb} na {field}."
    return Lesson(point, ("Before starting your plan, check for unguarded enemy pieces." if en else
                          "Než začneš vlastní plán, podívej se, které soupeřovy figury zůstaly bez krytí.") if mine else
                  ("Before relying on an escape next turn, check if your piece is already undefended." if en else
                   "Nespoléhej na to, že příště uhneš. Ověř si, jestli už teď nenecháváš figuru bez krytí."), theme="free_piece")


def _recapture_after(board: chess.Board, move: chess.Move) -> chess.Move | None:
    position = board.copy(stack=False)
    position.push(move)
    return _recapture(position, move.to_square, None)


def _escape(board: chess.Board, previous: chess.Move, move: chess.Move, after: chess.Board, en: bool,
            line: list[str] | None = None) -> Lesson | None:
    attacker = previous.to_square
    if move.from_square not in board.attacks(attacker) or board.is_capture(move) or board.is_check():
        return None
    piece = board.piece_type_at(move.from_square)
    if piece in (chess.PAWN, chess.KING) or board.is_castling(move):
        return None
    origin, destination = chess.square_name(move.from_square), chess.square_name(move.to_square)
    who = _target(board, attacker, en, False).capitalize()
    target = _target(board, move.from_square, en)
    if move.to_square in after.attacks(attacker):
        take = chess.Move(attacker, move.to_square)
        if not after.is_legal(take) or motifs.VALUES[after.piece_type_at(attacker)] <= motifs.VALUES[piece]:
            return None
        back = _recapture_after(after, take)
        if not back:
            return None
        guard = _target(after, back.from_square, en, False)
        capturer = _piece(board.piece_type_at(attacker), en, True)
        return Lesson(f"{who} attacked {target}. If the {_piece(piece, en)} is taken on {destination}, {guard} can take the {capturer} back." if en else
                      f"{who} napadá {target}. Po ústupu na {destination} už může {capturer} při výměně vzít {guard}.",
                      "A retreat need not leave the line of attack if taking would cost the attacker more." if en else
                      "Při ústupu hledej i krytá pole, kde by soupeř za braní zaplatil dražší figurou.")
    fork = motifs.fork_targets(board, attacker)
    other_targets = [t for t in fork if t != move.from_square and after.is_legal(chess.Move(attacker, t))
                     and motifs.is_fork_target(after, attacker, t)]
    if move.from_square in fork and other_targets and not _recapture(after, move.to_square, None):
        other_target = _target(board, other_targets[0], en)
        other_field = chess.square_name(other_targets[0])
        return Lesson(f"{who} forked {target} and {other_target}. Moving from {origin} to {destination} saves one, but the other on {other_field} is still attacked." if en else
                      f"{who} napadá vidličkou {target} i {other_target}. Přesun z {origin} na {destination} zachránil jednu figuru, ale druhá na {other_field} je dál v ohrožení.",
                      "When two pieces are attacked, look for a forcing counterattack before deciding which one to save." if en else
                      "Při vidličce nejdřív hledej vlastní šach nebo silný protiútok. Teprve pak vybírej, kterou figuru zachránit.", theme="fork")
    left = {s for s in board.attacks(move.from_square) if s != move.to_square
            and s not in after.attacks(move.to_square) and not after.attackers(board.turn, s)}
    used = _used(after, left, line, en)
    if used:
        field, san = chess.square_name(used[0]), used[1]
        return Lesson(f"{who} attacked {target}. Moving to {destination} gets it out of reach, but it no longer covers {field}, "
                      f"which the reply {san} uses." if en else
                      f"{who} napadá {target}. Po ústupu na {destination} ale {'přestal' if _gender(piece) else 'přestala'} "
                      f"krýt pole {field} a ve variantě ho hned využije tah {san}.",
                      "Before retreating, check which squares the piece stops guarding." if en else
                      "Při ústupu zkontroluj, která pole figura přestane krýt.")
    # A plain retreat only names the attack it answers; no claim about squares it gives up.
    return Lesson(f"{who} attacked {target}, so it steps back to {destination}." if en else
                  f"{who} napadá {target}, {_piece(piece, en)} proto ustupuje na {destination}.",
                  "Before retreating, find a square where the piece can still do a job." if en else
                  "Při ústupu hledej pole, odkud bude figura dál užitečná.")


def _danger(after: chess.Board, reply: chess.Move, played: bool, en: bool, mine: bool,
            next_uci: str | None, *, before: chess.Board | None = None, move: chess.Move | None = None,
            pv: list[str] | None = None, swing: float | None = None) -> Lesson | None:
    """State exactly what the *first* engine reply does, and whether it actually happened.

    With ``before``/``move`` and Stockfish's ``pv`` (starting with ``reply``) an exchange that was not played
    is counted along the engine line until the position is quiet, not by one recapture on the same square.
    """
    actor = _actor(after, reply, en, not mine)
    lead = (f"In the game {actor} " if played else f"One possible reply: {actor} ") if en else (
        f"V partii {actor} " if played else f"Jedna možná odpověď: {actor} ")
    targets = motifs.forks(after, reply)
    b = after.copy(stack=False)
    b.push(reply)
    goes = _goes(after, reply, en)
    if b.is_checkmate():
        return Lesson(lead + (f"{goes} with checkmate." if en else f"{goes} a dává mat."),
                      "Before you move, look at every enemy check. Can the king escape, block or capture?" if en else
                      "Než táhneš, projdi všechny soupeřovy šachy. Může král uhnout, dá se šach zakrýt nebo útočník vzít?", theme="mate_check")
    if targets:
        a, c = (_target(b, s, en) for s in targets[:2])
        return Lesson(lead + (f"{goes}, attacking {a} and {c} at once." if en else
                              f"{goes} a napadá zároveň {a} i {c}."),
                      "Look for a square from which one enemy piece could attack two targets." if en else
                      "Hledej pole, odkud by jedna soupeřova figura dosáhla na dva cíle najednou.", theme="fork")
    if after.is_capture(reply):
        square = C.capture_square(after, reply)
        target = _target(after, square, en)
        defended = bool(after.attackers(not after.turn, square))
        recapture = _recapture(b, reply.to_square, next_uci if played else None)
        capturer = _target(b, reply.to_square, en)
        king_takes = b.piece_type_at(reply.to_square) == chess.KING
        defender = ("You" if mine else "Your opponent") if en else ("nemůžeš" if mine else "soupeř nemůže")
        targets = [t for t in _threats(b, reply.to_square) if b.piece_type_at(t) != chess.KING]
        check = (" with check" if en else " se šachem") if b.is_check() else ""
        no_take = "" if king_takes else (f" {defender} cannot immediately take {capturer}." if en else
                                         f" {capturer.capitalize()} {defender} hned vzít.")
        if targets and not recapture:
            victim = _target(b, targets[0], en)
            return Lesson(lead + (f"takes {target}{check} and attacks {victim}.{no_take}" if en else
                                  f"bere {target}{check} a napadá {victim}.{no_take}"),
                          f"Before starting an attack, check which of your pieces a counterattack could hit – here {target}." if en else
                          f"Než zaútočíš, podívej se i na svou polovinu desky: co ti může soupeř vzít protiútokem – tady {target}.",
                          "After a capture, look beyond the first target. What else can the attacker reach?" if en else
                          "Po braní se podívej i za první cíl. Kam ještě útočník dosáhne?", theme="counterattack")
        if not played and before is not None and move is not None and pv and pv[0] == reply.uci():
            engine = _engine_exchange(before, move, after, reply, pv, mine, en, swing, lead, target, check)
            if engine:
                return engine
        if recapture:
            pair = _trade(after, reply, b, recapture, not mine, played and recapture.uci() == next_uci, en, swing=swing)
            if not played:
                pair = ("One possible line: " if en else "Jedna možnost: ") + pair[:1].lower() + pair[1:]
            field = chess.square_name(reply.to_square)
            return Lesson(pair, f"Before captures on {field}, compare the value of the pieces that come off, not just the number of captures." if en else
                          f"Před braním na {field} porovnej hodnotu figur, které se vymění, ne jen počet braní.", theme="exchange_count")
        if not defended and not after.is_en_passant(reply):
            why = f" Nothing guards {target}." if en else f" {target.capitalize()} nic nekryje."
        else:
            why = no_take
        return Lesson(lead + (f"takes {target}{check}." if en else f"bere {target}{check}.") + why,
                      f"Before moving, check what your opponent can take – here {target} – and whether you can take back." if en else
                      f"Než táhneš, zkontroluj, co může soupeř vzít – tady {target} – a jestli to máš čím dobrat.",
                      "Before a trade, count the attackers and defenders of the capture square." if en else
                      "Před výměnou spočítej útočníky i obránce na poli, kde se bude brát.", theme="hanging")
    attacked = [t for t in _threats(b, reply.to_square) if b.piece_type_at(t) != chess.KING]
    if attacked:
        victim = _target(b, attacked[0], en)
        if len(attacked) > 1:
            victim += (" and " if en else " i ") + _target(b, attacked[1], en)
        check = (" gives check" if en else " dává šach") if b.is_check() else ""
        shown = after.san(reply) if en else to_czech(after.san(reply))
        return Lesson(lead + (f"{goes},{check} and attacks {victim}." if en and check else
                              f"{goes} and attacks {victim}." if en else
                              f"{goes},{check} a napadá {victim}." if check else
                              f"{goes} a napadá {victim}."),
                      f"Before you move, check whether your opponent can attack {victim} while improving their position (here {shown}). Find a safe square for it in advance." if en else
                      f"Než táhneš, podívej se, jestli soupeř nemůže napadnout {victim} a přitom zlepšit svou pozici (tady {shown}). Předem si najdi bezpečné pole.",
                      "Before developing a piece, look for pawn pushes that would drive it away." if en and b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Než vyvineš figuru, zkontroluj, jestli ji soupeř nemůže zahnat pěšcem." if b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Can you protect the target and make a threat of your own?" if en else
                      "Můžeš napadenou figuru krýt a zároveň sám něco pohrozit?", theme="tempo_attack")
    return None


def _pinned_defence(board: chess.Board, en: bool, *, summary: bool = False) -> Lesson | None:
    """A geometric capture of the checking piece would expose the king to a slider."""
    if len(board.checkers()) != 1:
        return None
    checker = next(iter(board.checkers()))
    king = chess.square_name(board.king(board.turn))
    for source in board.attackers(board.turn, checker):
        ray = board.pin(board.turn, source)
        if checker in ray or not board.is_pseudo_legal(chess.Move(source, checker)):
            continue
        for pin in board.attackers(not board.turn, source) & ray:
            if board.piece_type_at(pin) not in (chess.ROOK, chess.BISHOP, chess.QUEEN):
                continue
            guard = _target(board, source, en, False).capitalize()
            attacker = _target(board, checker, en)
            slider = _target(board, pin, en, False)
            verb = "napadl" if C.CS[board.piece_type_at(pin)][4] == "m" else "napadla"
            king_escape = "neměl" if summary else "nemá"
            capture = ("nemohl" if C.CS[board.piece_type_at(source)][4] == "m" else "nemohla") if summary else "nemůže"
            return Lesson(f"Checkmate. The king cannot move away. {guard} cannot take {attacker}: {slider} would then attack the king on {king}. This is a pin." if en else
                          f"Mat. Král {king_escape} kam uhnout. {guard} {capture} vzít {attacker}: {slider} by pak {verb} krále na {king}. To pravidla nedovolí. Tomu se říká vazba.",
                          "When counting defenders, leave out any piece that would expose its own king by moving." if en else
                          "Při počítání obránců vynech figuru, která by svým tahem vystavila vlastního krále šachu.", theme="pin")
    return None


def _mate_in_one(board: chess.Board, before: chess.Board | None = None) -> chess.Move | None:
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        board.pop()
        if mate and not (before and before.is_legal(move) and before.san(move).endswith("#")):
            return move
    return None


def _mate_cover(board: chess.Board, defended: chess.Board, defence: chess.Move, mate: chess.Move, en: bool) -> str:
    cover = defended.attacks(defence.to_square)
    if mate.to_square not in cover or defended.color_at(mate.to_square) != board.turn:
        return ""
    piece = defended.piece_type_at(defence.to_square)
    where = chess.square_name(defence.to_square)
    field = chess.square_name(mate.to_square)
    other_targets = [sq for sq in cover & board.attacks(mate.from_square)
                     if sq != mate.to_square and defended.color_at(sq) == board.turn]
    extra = ((" and " if en else " i ") + chess.square_name(other_targets[0])) if other_targets else ""
    verb = "kryl" if C.CS[piece][4] == "m" else "kryla"
    return (f" Moving the {_piece(piece, en)} to {where} would guard {field}{extra}." if en else
            f" Po přesunu na {where} by {_piece(piece, en)} {verb} {field}{extra}.")


def _mate_threat(before: chess.Board, after: chess.Board, following: dict, en: bool) -> Lesson | None:
    """A null move probes a threat, never a displayed variation. Verify the defence separately."""
    if after.is_check() or after.is_game_over():
        return None
    probe = after.copy(stack=False)
    probe.push(chess.Move.null())
    mate = _mate_in_one(probe, before)
    if not mate:
        return None
    san = probe.san(mate)
    field = chess.square_name(mate.to_square)
    point = f"The threat is checkmate in one with {san}." if en else f"Hrozí mat jediným tahem: {to_czech(san)}."
    probe.push(mate)
    guards = probe.attackers(not probe.turn, mate.to_square)
    if guards and mate.to_square in probe.checkers():
        guard = _target(probe, next(iter(guards)), en, False).capitalize()
        point += f" {guard} protects {field}" if en else f" {guard} kryje {field}"
        if chess.square_distance(probe.king(probe.turn), mate.to_square) == 1:
            piece = _piece(probe.piece_type_at(mate.to_square), en, True)
            point += (f", so the king cannot take the {piece} there" if en else
                      f", takže král tam {piece} nemůže vzít")
        point += "."
    for line in following["lines"]:
        defence = after.parse_uci(line["uci"])
        defended = after.copy(stack=False)
        defended.push(defence)
        if _mate_in_one(defended):
            continue
        if cover := _mate_cover(after, defended, defence, mate, en):
            point += cover
        else:
            san = after.san(defence)
            point += (f" The engine's {san} stops the immediate mate." if en else
                      f" Okamžitý mat podle enginu odvrací {to_czech(san)}.")
        break
    return Lesson(point, "When two pieces aim at your king, look for mate before worrying about the material." if en and guards else
                  "Když dvě figury míří ke králi, prověř nejdřív mat a až potom ztrátu materiálu." if guards else
                  "Imagine passing a turn. Which check would leave the king without an escape?" if en else
                  "Představ si, že vynecháš tah. Po kterém šachu by už král neměl únik?", theme="mate_threat")


# The card already explains a discovered attack, so the generic technique sentence would only repeat it.
DISCOVERED_SAID = ("odkryl", "uncovers an attack", "opened that line", "odchodem z")
DISCOVERED_EXTRA = ("odtažn", "discovered")


def _lesson(analysis: dict, ply: int, lang: str) -> Lesson:
    """The verified card plus at most two named techniques it does not already mention."""
    card = _base_lesson(analysis, ply, lang)
    try:
        more = techniques.extras(analysis, ply, lang, card.point)
    except (ValueError, KeyError, IndexError):  # a malformed stored line never blocks the card
        more = []
    if not more:
        return card
    if any(x in card.point for x in DISCOVERED_SAID):
        more = [x for x in more if not any(y in x for y in DISCOVERED_EXTRA)]
        if not more:
            return card
    base = "" if card.point in NEUTRAL else card.point
    tail = ""
    if card.contrast and base.endswith(card.contrast):
        base, tail = base[:len(base) - len(card.contrast)].rstrip(), card.contrast
    # Close the played line first, then the better alternative and what would follow it.
    now = [x for x in more if not any(mark in x for mark in card.marks)]
    later = [x for x in more if any(mark in x for mark in card.marks)]
    point = " ".join(filter(None, [base, *now, tail, *later]))
    alternative = " ".join(filter(None, [card.alternative_point, *more])) if card.alternative_point else ""
    return Lesson(point, card.habit, card.alternative, alternative, card.theme)


def _base_lesson(analysis: dict, ply: int, lang: str) -> Lesson:
    m = analysis["moves"][ply]
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = board.parse_uci(m["uci"])
    after = board.copy(stack=False)
    after.push(move)
    en = lang == "en"
    if not (m["missedMate"] or "allowed_mate" in m["reasons"] or mate_for(following["eval"], other(m["color"]))):
        threat = _mate_threat(board, after, following, en)
        if threat:
            return threat
    pattern = _pattern(analysis, ply)
    if pattern and not (m["forced"] or m["missedMate"] or "allowed_mate" in m["reasons"] or after.is_game_over()):
        named = _named_lesson(pattern, board, move, after, following, en, m["by"] == "human")
        if named:
            return named
    exchange = None
    if (m["captureSquare"] is not None and not m["missedMate"]
            and not after.is_check() and not following["eval"].get("mate")):
        exchange = _exchange(analysis, ply, en)
        if exchange and m["cls"] not in BAD and m["cls"] != "brilliant":
            return exchange
    previous = chess.Move.from_uci(analysis["moves"][ply-1]["uci"]) if ply else None
    next_uci = analysis["moves"][ply+2]["uci"] if ply+2 < len(analysis["moves"]) else None
    card = _move_lesson(m, board, move, after, following, en, _name_at(analysis, ply, lang) if m["cls"] == "book" else None,
                        previous, next_uci, exchange, bool(mate_for(pos["eval"], m["color"])),
                        chess.Move.from_uci(analysis["moves"][ply-2]["uci"]) if ply >= 2 else None)
    if pattern:
        title = localize(pattern[1], lang)
        if not card.point.startswith(title):
            return Lesson(f"{title}. {card.point}", card.habit, card.alternative,
                          f"{title}. {card.alternative_point}" if card.alternative_point else "", card.theme,
                          card.contrast, card.marks)
    return card


# A mechanism counts once while it keeps coming back within this many plies.
EPISODE_PLIES = 6
# A game gets a "next time" tip only for a mechanism that cost at least this much (expected points, summed).
MAIN_LESSON_WEIGHT = 0.08
# A second tip only for an independent mechanism this significant; never a third.
EXTRA_LESSON_WEIGHT = 0.15
# A missed short mate is a lesson even when the game was won anyway.
MISSED_MATE_WEIGHT = {1: 0.3, 2: 0.3, 3: 0.15}
# Tip themes the player saw in this many previous games are not repeated unless they are the main cause.
RECENT_GAMES = 3
# Below this final expected score the player did not win the game (lost, drew or let the win slip).
NOT_WON_EP = 0.6
_PLANS: dict[tuple, dict[int, tuple[str, str]]] = {}


def _recent(analysis: dict) -> list[set[str]]:
    """``recentTips``: tip themes of the player's previous games, newest first (one list per game)."""
    raw = analysis.get("recentTips") or []
    if raw and all(isinstance(x, str) for x in raw):
        raw = [raw]
    return [set(x) for x in raw[:RECENT_GAMES] if isinstance(x, (list, tuple, set))]


def _plan(analysis: dict, lang: str) -> dict[int, tuple[str, str]]:
    """The game's main lesson and at most one more, each shown once on its most costly decision.

    Only the player's own decisions qualify: a real mistake or miss with a transferable mechanism, or a
    well-found technique. Routine moves, forced replies and repeated situations get no habit. A theme from
    ``analysis["recentTips"]`` is skipped unless it is clearly the main cause of a game the player did not win;
    then it is acknowledged.
    """
    moves = analysis["moves"]
    recent = _recent(analysis)
    key = (id(analysis), lang, analysis["positions"][-1]["fen"] if analysis["positions"] else "",
           hash(tuple((m["uci"], m["cls"], m["loss"], m["missedMate"]) for m in moves)),
           tuple(tuple(sorted(themes)) for themes in recent))
    if key in _PLANS:
        return _PLANS[key]
    episodes: dict[str, list[dict]] = {}
    for m in moves:
        if m["by"] != "human" or m["forced"]:
            continue
        if m["cls"] in BAD or m["missedMate"]:
            weight = max(m["loss"], 0.05, MISSED_MATE_WEIGHT.get(m["missedMate"] or 0, 0))
        elif m["cls"] in ("brilliant", "great"):
            weight = 0.03
        else:
            continue
        card = _lesson(analysis, m["ply"], lang)
        if not card.theme or not card.habit:
            continue
        runs = episodes.setdefault(card.theme, [])
        if runs and m["ply"] - runs[-1]["last"] <= EPISODE_PLIES:
            run = runs[-1]
            run["last"] = m["ply"]
            if weight > run["weight"]:
                run.update(weight=weight, ply=m["ply"], habit=card.habit)
        else:
            runs.append({"weight": weight, "ply": m["ply"], "last": m["ply"], "habit": card.habit, "theme": card.theme})
    ranked = sorted(((sum(r["weight"] for r in runs), max(runs, key=lambda r: r["weight"]))
                     for runs in episodes.values()), key=lambda item: (-item[0], item[1]["ply"]))
    en = lang == "en"
    human = next((m["color"] for m in moves if m["by"] == "human"), None)
    final = analysis["positions"][-1]["eval"] if analysis["positions"] else None
    # A repeated theme may come back only as the main cause of a game the player did not win.
    not_won = human is not None and final is not None and ep(final, human) < NOT_WON_EP
    plan: dict[int, tuple[str, str]] = {}
    chosen: list[dict] = []
    for n, (total, run) in enumerate(ranked):
        if len(chosen) == 2 or total < (EXTRA_LESSON_WEIGHT if chosen else MAIN_LESSON_WEIGHT):
            break
        if chosen and run["habit"] == chosen[0]["habit"]:
            continue
        habit = run["habit"]
        seen = [age for age, themes in enumerate(recent) if run["theme"] in themes]
        if seen:
            if n or total < EXTRA_LESSON_WEIGHT or not not_won:
                continue
            habit += ((" This happened last time too." if seen[0] == 0 else " This happened recently too.") if en else
                      (" Tohle se ti stalo i minule." if seen[0] == 0 else " Tohle se ti stalo i nedávno."))
        chosen.append(run)
        plan[run["ply"]] = (run["theme"], habit)
    if len(_PLANS) > 64:
        _PLANS.clear()
    _PLANS[key] = plan
    return plan


def game_lessons(analysis: dict, lang: str) -> list[tuple[str, str]]:
    """The selected ``(theme, habit)`` pairs in order of importance (main lesson first)."""
    return list(_plan(analysis, lang).values())


def lesson(analysis: dict, ply: int, lang: str) -> Lesson:
    """A move card. A "next time" habit appears only where the game plan put one of its lessons."""
    card = _lesson(analysis, ply, lang)
    _, habit = _plan(analysis, lang).get(ply, ("", ""))
    return Lesson(card.point, habit, "", card.alternative_point, card.theme)


def card(analysis: dict, ply: int, lang: str) -> Lesson:
    """The verified card for one ply without the game-level lesson plan (live comments).

    ``analysis`` needs ``positions`` up to ``ply + 1`` and ``moves`` up to ``ply``; earlier moves only need
    ``uci``, ``san``, ``by``, ``color``, ``ply``, ``cls`` and ``captureSquare``.
    """
    return _lesson(analysis, ply, lang)


def _inbetween(board: chess.Board, move: chess.Move, moves: list[str], mine: bool, en: bool) -> tuple[str, str] | None:
    """Stockfish first gives check and only then makes the played capture: an in-between check (zwischenzug)."""
    if len(moves) < 3 or not board.is_capture(move):
        return None
    b = board.copy(stack=False)
    try:
        best = b.parse_uci(moves[0])
        if not b.gives_check(best):
            return None
        b.push(best)
        answer = b.parse_uci(moves[1])
        lured = b.piece_type_at(answer.from_square) == chess.KING
        took = answer.to_square == best.to_square
        b.push(answer)
        later = b.parse_uci(moves[2])
    except ValueError:
        return None
    field = C.capture_square(board, move)
    if not b.is_capture(later) or C.capture_square(b, later) != field:
        return None
    b.push(later)
    open_square = not any(C.capture_square(b, m) == later.to_square for m in b.generate_legal_captures())
    san = board.san(best) if en else to_czech(board.san(best))
    tool = board.piece_type_at(best.from_square)
    square = chess.square_name(best.to_square)
    name = chess.square_name(field)
    taker, victim = board.piece_type_at(move.from_square), board.piece_type_at(field)
    reply = board.copy(stack=False)
    reply.push(best)
    answer_san = reply.san(answer) if en else to_czech(reply.san(answer))
    if en:
        first = (f"take {_target(board, best.to_square, en)} with check" if board.is_capture(best) else
                 f"give check with the {C.EN[tool]} on {square}")
        king = (" to lure the king away" if took else " to drive the king away") if lured else ""
        then = f"trade {C.EN[taker]}s" if taker == victim else f"take on {name}"
        text = (f" {'Better was to' if mine else 'Your opponent could'} first {first} ({san}){king}, and only then {then}.")
        if open_square:
            text += f" After {answer_san} nothing could take back on {name}."
        habit = f"Before you start trading on {name}, check whether a check can disrupt your opponent first – here {san}."
    else:
        first = (f"vzít {_target(board, best.to_square, en)} se šachem" if board.is_capture(best) else
                 f"dát šach {INSTRUMENTAL[tool]} na {square}")
        king = (" a odlákat krále" if took else " a vyhnat krále") if lured else ""
        then = f"měnit {C.CS[taker][2]}" if taker == victim else f"brát na {name}"
        text = f" {'Lepší bylo nejdřív' if mine else 'Soupeř mohl nejdřív'} {first} ({san}){king}, teprve pak {then}."
        if open_square:
            text += f" Po {answer_san} by na {name} už nebylo čím dobrat."
        habit = f"Než začneš měnit na {name}, zkontroluj, jestli nemáš šach, který soupeře vyruší – tady {san}."
    return text, habit


def _contrast(board: chess.Board, move: chess.Move, best: chess.Move, moves: list[str], reasons: list[str],
              mine: bool, en: bool) -> str:
    """The better move with the concrete reason that is verified on the board, and whose move it was."""
    inbetween = _inbetween(board, move, moves, mine, en)
    if inbetween:
        return inbetween[0]
    color = board.turn
    san = board.san(best) if en else to_czech(board.san(best))
    b = board.copy(stack=False)
    b.push(best)
    hits = _attacks(b, best.to_square)
    better = "Lepší bylo" if mine else "Pro soupeře bylo lepší"
    if board.is_castling(best):
        cover = chess.G2 if color else chess.G7
        if (b.piece_at(cover) == chess.Piece(chess.PAWN, color) and cover in b.attacks(best.to_square)
                and b.is_attacked_by(not color, cover) and cover not in board.attacks(best.from_square)):
            pawn = _target(b, cover, en)
            return (f" {'Castling would have sheltered your king' if mine else 'Your opponent should have castled to shelter the king'} and let it defend {pawn}." if en else
                    f" {'Lepší byla rošáda' if mine else 'Pro soupeře bylo lepší udělat rošádu'}: král by se schoval a kryl {pawn}.")
        return ((" Castling instead would move your king away from the centre." if mine else
                 " Your opponent should have castled instead, moving the king away from the centre.") if en else
                (" Lepší byla rošáda, která by odvedla krále ze středu." if mine else
                 " Pro soupeře bylo lepší udělat rošádu a odvést krále ze středu."))
    if board.is_en_passant(best):
        origin, to = chess.square_name(best.from_square), chess.square_name(best.to_square)
        taken = chess.square_name(C.capture_square(board, best))
        if en:
            return (f" {'Better was' if mine else 'Better for your opponent was'} to take en passant ({san}): "
                    f"{'your' if mine else 'their'} pawn on {origin} lands on {to} and removes the pawn from {taken}.")
        return (f" {better} vzít mimochodem ({san}): {'tvůj' if mine else 'jeho'} pěšec z {origin} skočí na {to} "
                f"a sebere pěšce z {taken}.")
    if board.is_capture(best):
        square = C.capture_square(board, best)
        target = _target(board, square, en)
        if board.is_capture(move) and C.capture_square(board, move) == square and best.from_square != move.from_square:
            tool = board.piece_type_at(best.from_square)
            field = chess.square_name(square)
            origin = "" if tool != board.piece_type_at(move.from_square) else chess.square_name(best.from_square)
            if en:
                text = (f" Taking on {field} with the {C.EN[tool]}{' from ' + origin if origin else ''} ({san}) was better"
                        f"{'' if mine else ' for your opponent'}")
            else:
                text = f" {better} brát na {field} {INSTRUMENTAL[tool]}{' z ' + origin if origin else ''} ({san})"
            return text + ((": it comes with check." if en else ", protože to přijde se šachem.") if b.is_check() else ".")
        if not board.attackers(not color, square):
            noun = board.piece_type_at(square)
            target = (f"the undefended {C.EN[noun]} on {chess.square_name(square)}" if en else
                      f"{'nekrytého' if C.CS[noun][4] == 'm' else 'nekrytou'} {target}")
        return (f" {'You' if mine else 'Your opponent'} could have played {san}, taking {target}." if en else
                f" Lepší bylo vzít {target}." if mine else f" Soupeř mohl místo toho vzít {target}.")
    if hits and "missed_fork" not in reasons:
        if b.piece_type_at(hits[0]) == chess.KING:
            also = f", which also attacks {_target(b, hits[1], en)}" if en and len(hits) > 1 else (
                f", který zároveň napadne {_target(b, hits[1], en)}" if len(hits) > 1 else "")
            return (f" {'Better was' if mine else 'Better for your opponent was'} the check {san}{also}." if en else
                    f" {'Lepší byl' if mine else 'Pro soupeře bylo lepší dát'} šach {san}{also}.")
        target = _target(b, hits[0], en)
        text = (f" {'Better was' if mine else 'Better for your opponent was'} {san}, attacking {target}." if en else
                f" {better} zahrát {san} a napadnout {target}.")
        if len(moves) > 1:
            try:
                response = b.parse_uci(moves[1])
            except ValueError:
                return text
            if response.from_square == hits[0] and not b.is_capture(response):
                field = chess.square_name(response.to_square)
                unit = b.piece_type_at(hits[0])
                if unit == chess.PAWN:
                    text += f" In that line the pawn advances to {field}." if en else f" Ve variantě pak pěšec postoupí na {field}."
                else:
                    text += (f" In that line the {C.EN[unit]} moves away to {field}." if en else
                             f" Ve variantě pak {C.CS[unit][0]} uhne na {field}.")
        return text
    tool, played = board.piece_type_at(best.from_square), board.piece_type_at(move.from_square)
    to = chess.square_name(best.to_square)
    if tool == chess.PAWN:
        return f" Better was {san}." if en and mine else f" Your opponent should have played {san} instead." if en else (
            f" Lepší bylo zahrát {san}." if mine else f" Soupeř měl místo toho zahrát {san}.")
    back = chess.square_rank(best.to_square) < chess.square_rank(best.from_square) if color else (
        chess.square_rank(best.to_square) > chess.square_rank(best.from_square))
    if en:
        verb = "retreat" if back else "move"
        return (f" Better was to {verb} the {C.EN[tool]} to {to} ({san})." if mine else
                f" Your opponent should have {verb}{'ed' if back else 'd'} the {C.EN[tool]} to {to} ({san}) instead.")
    action = f"stáhnout {C.CS[tool][1]} na {to} ({san})" if back else f"táhnout {INSTRUMENTAL[tool]} na {to} ({san})"
    if mine:
        return f" Lepší bylo {action}."
    if played != tool:
        return f" Soupeř měl místo tahu {INSTRUMENTAL[played]} raději {action}."
    return f" Soupeř měl raději {action}."


def _mate_habit(board: chess.Board, move: chess.Move, mate: list[str], mine: bool, en: bool) -> str:
    """Tip for a missed mate, tied to what was played (retreat / capture by the king / other) and to the mating move."""
    king = board.king(not board.turn)
    near = lambda sq: king is not None and chess.square_distance(sq, king) <= 2  # noqa: E731
    piece = board.piece_type_at(move.from_square)
    rank = chess.square_rank
    retreat = (piece != chess.PAWN and not board.is_capture(move)
               and (rank(move.to_square) < rank(move.from_square) if board.turn else rank(move.to_square) > rank(move.from_square)))
    first = board.parse_uci(mate[0]) if mate else None
    check = first is not None and board.gives_check(first)
    if retreat:
        lead = (("Before retreating, look for a check that mates" if check else "Before retreating, check whether you have mate")
                if en else ("Před ústupem se nejdřív podívej po šachu, který matuje" if check else
                            "Před ústupem se nejdřív podívej, jestli nemáš mat"))
    elif board.is_capture(move) and near(move.to_square):
        lead = (("Before taking a piece near the king, look for a check that cuts off the last escape" if check else
                 "Before taking a piece near the king, check whether you have mate") if en else
                ("Než vezmeš figuru u krále, hledej šach, který mu zavře poslední cestu ven" if check else
                 "Než vezmeš figuru u krále, podívej se, jestli nemáš mat"))
    else:
        lead = (("Before you move, go through every check first" if check else "Before you move, check whether you have mate")
                if en else ("Než táhneš, projdi nejdřív všechny šachy" if check else "Než táhneš, podívej se, jestli nemáš mat"))
    if first is None:
        return f"{lead}."
    square = chess.square_name(first.to_square)
    san = board.san(first)
    if board.is_capture(first) and near(first.to_square):
        if len(mate) == 1:
            detail = (f"taking on {square} was mate" if en else
                      f"na {square} jsi mohl dát mat braním" if mine else f"na {square} šlo dát mat braním")
        else:
            detail = f"the mate started by taking on {square} ({san})" if en else f"mat začínal braním na {square} ({to_czech(san)})"
    else:
        detail = f"here {san} led to mate" if en else f"tady k matu vedl tah {to_czech(san)}"
    return f"{lead}: {detail}."


def _move_lesson(m: dict, board: chess.Board, move: chess.Move, after: chess.Board, following: dict,
                 en: bool, opening: str | None, previous: chess.Move | None, next_uci: str | None,
                 exchange: Lesson | None, mating: bool = False, own_previous: chess.Move | None = None) -> Lesson:
    card = _move_body(m, board, move, after, following, en, opening, previous, next_uci, exchange, mating, own_previous)
    better = m.get("better") or {}
    if m["cls"] in BAD and m["by"] == "human" and better.get("moves"):
        found = _inbetween(board, move, better["moves"], True, en)
        if found and found[0].strip() in card.point:
            card = Lesson(card.point, found[1], card.alternative, card.alternative_point, "zwischenzug")
    if better.get("moves") and (m["cls"] in BAD or m["missedMate"]) and not m["forced"]:
        try:
            best = board.parse_uci(better["moves"][0])
        except ValueError:
            return card
        marks = (board.san(best) if en else to_czech(board.san(best)),)
        tail = card.point if m["missedMate"] else ""
        if not tail:
            contrast = _contrast(board, move, best, better["moves"], m["reasons"], m["by"] == "human", en).strip()
            tail = contrast if contrast and card.point.endswith(contrast) else ""
        if tail:
            return Lesson(card.point, card.habit, card.alternative, card.alternative_point, card.theme, tail, marks)
    return card


def _move_body(m: dict, board: chess.Board, move: chess.Move, after: chess.Board, following: dict,
               en: bool, opening: str | None, previous: chess.Move | None, next_uci: str | None,
               exchange: Lesson | None, mating: bool = False, own_previous: chess.Move | None = None) -> Lesson:
    color = board.turn
    side = ("White" if color else "Black") if en else ("Bílý" if color else "Černý")
    piece = after.piece_type_at(move.to_square)
    actor = _piece(piece, en)
    mine = m["by"] == "human"
    moving = _actor(board, move, en, mine).capitalize()
    destination = chess.square_name(move.to_square)
    line = ((following.get("lines") or [{}])[0] or {}).get("pv")
    if after.is_checkmate():
        pin = _pinned_defence(after, en)
        if pin:
            return pin
        goes = _goes(board, move, en)
        return Lesson(f"{moving} {goes} with checkmate. The king has no escape." if en else
                      f"{moving.capitalize()} {goes} a dává mat. Král nemá únikové pole.",
                      "When hunting for mate, count the king's exits before choosing your check." if en else
                      "Když hledáš mat, nejdřív spočítej králi úniková pole a teprve pak vybírej šach.")
    if after.is_stalemate():
        return Lesson("The king is not in check, but there is no legal move. That's stalemate, a draw." if en else
                      "Král není v šachu, ale jeho strana nemá legální tah. To je pat, tedy remíza.",
                      "When ahead, leave the king a move unless you are giving check." if en else
                      "Když vyhráváš a nedáváš šach, ověř si, že soupeři zbývá nějaký tah.", theme="stalemate")
    if m["forced"]:
        return Lesson("This was the only legal move. The real choice came earlier." if en else
                      "Tohle byl jediný legální tah. Tady už nebylo mezi čím vybírat.",
                      "Go back one turn: where could you have kept a second option?" if en else
                      "Vrať se o tah zpět. Kde sis mohl nechat druhou možnost?")
    if m["missedMate"]:
        k = m["missedMate"]
        moves = (m.get("better") or {}).get("moves", [])[:2 * k - 1]
        line = _numbered(board, moves, en, 2 * k - 1) if _mates(board, moves) else ""
        still = m["cls"] == "more"
        if en:
            if still:
                point = (f"{'You' if mine else 'Your opponent'} still {'win' if mine else 'wins'}, but faster was possible: "
                         f"mate in {k}{', for example ' + line if line else ''}.")
            else:
                point = (f"{'You' if mine else 'Your opponent'} had mate in {k}{', for example ' + line if line else ''}. "
                         f"{m['san']} lets it slip.")
        else:
            mate = f"mat {'jedním tahem' if k == 1 else f'do {k} tahů'}"
            example = f", například {line}" if line else ""
            if still:
                point = f"{'Vyhráváš' if mine else 'Soupeř vyhrává'} dál, ale šlo to rychleji: {mate}{example}."
            else:
                point = f"{'Mohl jsi' if mine else 'Soupeř mohl'} dát {mate}{example}. Tah {to_czech(m['san'])} ho minul."
        return Lesson(point, _mate_habit(board, move, moves if line else [], mine, en), theme="missed_mate")
    incoming = mate_for(following["eval"], other(m["color"]))
    if incoming and incoming <= 2:
        where = _target(after, move.to_square, en, False).capitalize()
        point = ((f"{where} blocks the check." if en else f"{where} zakrývá šach.")
                 if board.is_check() and not board.is_capture(move) and piece != chess.KING
                 else (f"{moving} {_goes(board, move, en)}." if en else f"{moving.capitalize()} {_goes(board, move, en)}."))
        point += (" You now face a forced mate." if mine else " You can now force mate.") if en else (
            " Teď ti hrozí vynucený mat." if mine else " Teď můžeš vynutit mat.")
        if "allowed_mate" in m["reasons"] and m.get("better"):
            best = board.parse_uci(m["better"]["moves"][0])
            point += (f" {board.san(best)} would have avoided that mate." if en else
                      f" Mat by odvrátil tah {to_czech(board.san(best))}.")
        if m["epBefore"] <= .25:
            point += (" The position was already difficult." if en else " Pozice už předtím byla těžká.")
        return Lesson(point, "Go back to the first threat against the king. Was there still time to get it to safety?" if en else
                      "Vrať se k první hrozbě proti králi. Byl tam ještě čas dostat ho do bezpečí?", theme="king_safety")
    if board.is_check() and piece == chess.KING and m["cls"] not in BAD:
        origin = chess.square_name(move.from_square)
        if board.is_capture(move):
            victim = _target(board, move.to_square, en)
            point = (f"{moving} escapes check by taking {victim}." if en else f"{moving} uniká ze šachu braním: bere {victim}.")
        else:
            point = (f"{moving} escapes check on {destination}." if en else f"{moving} ustupuje ze šachu na {destination}.")
        if board.has_castling_rights(color):
            point += (" Moving the king rules out castling." if en else " Po tahu králem už nepůjde udělat rošádu.")
        elif not board.is_capture(move):
            point = (f"The king leaves {origin} for {destination}, out of check." if en else point)
        return Lesson(point, "When in check, compare moving the king with blocking or taking the checking piece." if en else
                      "Při šachu porovnej ústup krále se zakrytím šachu nebo braním útočící figury.")
    if m["cls"] == "book":
        return _opening(board, move, after, opening, en, line, mine)
    escape = _escape(board, previous, move, after, en, line) if previous else None
    if m["cls"] in BAD:
        better = m.get("better")
        best = board.parse_uci(better["moves"][0]) if better and better["moves"] else None
        contrast = ""
        swing = None
        if m.get("epBefore") is not None and following.get("eval"):
            swing = ep(following["eval"], m["color"]) - m["epBefore"]
            swing = swing if mine else -swing
        if best:
            san = board.san(best) if en else to_czech(board.san(best))
            b = board.copy(stack=False)
            b.push(best)
            hits = _attacks(b, best.to_square)
            contrast = _contrast(board, move, best, better["moves"], m["reasons"], mine, en)
        if "allowed_mate" in m["reasons"]:
            return Lesson((f"{side} now faces a forced mate. Even the best defence cannot save the king." if en else
                           f"{side} teď čelí vynucenému matu. Krále už nezachrání ani nejlepší obrana.") + contrast,
                          "Before you attack, imagine it's the opponent's turn. Which check would be hardest to meet?" if en else
                          "Před útokem si představ, že táhne soupeř. Který jeho šach by se ti odvracel nejhůř?", theme="mate_check")
        if best and (miss := _missed_capture(board, move, best, after, (following.get("played") or {}).get("uci"), mine, en)):
            return miss
        if best and not board.is_check() and "allowed_fork" in m["reasons"]:
            probe = board.copy(stack=False)
            probe.push(chess.Move.null())
            mate = _mate_in_one(probe)
            if mate and not _mate_in_one(after) and not _mate_in_one(b):
                cover = _mate_cover(board, b, best, mate, en)
                if cover:
                    threat = probe.san(mate)
                    point = (f"{m['san']} stops {threat} but allows a fork." if en else
                             f"Tah {to_czech(m['san'])} odvrací mat {to_czech(threat)}, ale umožňuje vidličku.")
                    return Lesson(point + cover,
                                  "When stopping mate, check the attacker’s other targets too." if en else
                                  "Při obraně proti matu prověř i ostatní cíle útočící figury.", theme="fork")
        if best and "missed_fork" in m["reasons"]:
            targets = motifs.forks(board, best)
            if targets:
                a, second = [_target(board, s, en) for s in targets[:2]]
                who = _target(b, best.to_square, en, False).capitalize()
                field = chess.square_name(best.to_square)
                owner = ("You" if mine else "Your opponent") if en else ("Mohl jsi" if mine else "Soupeř mohl")
                first = (f"{owner} could have played {san} instead." if en else f"{owner} místo toho zahrát {san}.")
                if best.from_square == move.from_square:
                    first = ((f"{moving} took {_target(board, C.capture_square(board, move), en)} instead of going to {field}." if en else
                              f"{moving} bere {_target(board, C.capture_square(board, move), en)} místo tahu na {field}.")
                             if board.is_capture(move) else
                             (f"{moving} went to {destination} instead of {field}." if en else
                              f"{moving} táhne na {destination} místo na {field}."))
                return Lesson(first + (f" {who} would fork {a} and {second}." if en else
                                       f" {who} má na dosah dva cíle: {a} i {second}. To by byla vidlička."),
                              "Look for a check that also attacks a valuable piece." if en and b.is_check() else
                              "Hledej šach, který současně napadne cennou figuru." if b.is_check() else
                              "Which two pieces could be attacked from a single square?" if en else
                              "Které dvě figury se dají napadnout z jediného pole?", theme="fork")
        if following.get("lines") and following["lines"][0]["pv"]:
            first = following["lines"][0]["pv"][0]
            reply = after.parse_uci(first)
            actual = first == (following.get("played") or {}).get("uci")
            if (escape and previous and reply.from_square == previous.to_square and after.is_capture(reply)
                    and reply.to_square != move.to_square and reply.to_square in board.attacks(previous.to_square)
                    and motifs.VALUES[after.piece_type_at(reply.to_square)] >= 3
                    and not _recapture(after, move.to_square, None)
                    and move.to_square not in after.attacks(previous.to_square)):
                guard = next(iter(board.attackers(color, move.from_square)), None)
                if guard is not None and not motifs.is_fork_target(board, previous.to_square, move.from_square):
                    defender = _target(board, guard, en, False).capitalize()
                    protected = _target(board, move.from_square, en)
                    attacker = _target(board, previous.to_square, en, False)
                    target = _target(board, reply.to_square, en)
                    point = (f"{defender} already guards {protected}. After {m['san']}, {attacker} still attacks {target}." if en else
                             f"{defender} už kryje {protected}. Po {to_czech(m['san'])} ale {attacker} dál napadá {target}.")
                    escape = Lesson(point, "When two pieces are attacked, where could you take back without losing material?" if en else
                                    "Když jsou napadené dvě figury, na kterém poli můžeš dobrat beze ztráty?", theme="double_attack")
                if best and board.is_capture(best) and m["materialChange"]["best"] > m["materialChange"]["played"]:
                    contrast = (f" Stockfish prefers {san}: its line leaves {side} better off in material." if en else
                                f" Stockfish doporučuje {san}. V jeho variantě vychází {side.lower()} materiálně lépe.")
                    if motifs.balance(board, color) + m["materialChange"]["best"] <= 0:
                        contrast = (f" Stockfish prefers {san}: {side}’s material balance would be better than after {m['san']} and {after.san(reply)}." if en else
                                    f" Stockfish doporučuje {san}. {side} by na tom byl materiálně lépe než po {to_czech(m['san'])} a {to_czech(after.san(reply))}.")
                    return Lesson(escape.point + contrast, escape.habit, theme=escape.theme)
                return escape
            if ("hanging_piece" in m["reasons"] and after.is_capture(reply) and reply.to_square == move.to_square
                    and not board.is_capture(move) and (exposed := _exposed_move(after, move, mine, en))):
                return Lesson(exposed.point + contrast, exposed.habit, theme=exposed.theme)
            if (not actual and best and board.is_capture(best) and not board.is_capture(move)
                    and (played := following.get("played"))):
                taken = after.parse_uci(played["uci"])
                if (after.is_capture(taken) and C.capture_square(after, taken) == move.to_square
                        and not after.attackers(color, move.to_square)):
                    who = _actor(after, taken, en, not mine).capitalize()
                    target = _target(after, move.to_square, en)
                    return Lesson((f"{who} took {target}, which was undefended." if en else
                                   f"{who} bere {target}. Na tomto poli chybí krytí.") + contrast,
                                  "Before moving a piece, check who attacks its destination and who can take back." if en else
                                  "Než přesuneš figuru, zkontroluj, kdo napadá cílové pole a kdo tam může dobrat.", theme="unguarded")
            if after.is_capture(reply) and C.capture_square(after, reply) == move.to_square and board.is_capture(move):
                point = exchange.point if actual and exchange else _trade(board, move, after, reply, mine, actual, en, swing=swing)
                if best and hits and not board.is_capture(best) and hits[0] in board.attackers(not color, move.to_square):
                    return Lesson(point + contrast,
                                  "Before trading, see if you can first drive away a defender." if en else
                                  "Než začneš měnit, zkus nejdřív zahnat obránce.",
                                  "Before trading, see if you can first drive away a defender." if en else
                                  "Než začneš měnit, zkus nejdřív zahnat obránce.",
                                  point + (f" But {san} would attack a defender: " if en else f" Tah {san} by ale napadl obránce: ")
                                  + _target(b, hits[0], en) + ".", theme="exchange_defender")
                end = after.copy(stack=False)
                end.push(reply)
                human = color if mine else not color
                if motifs.balance(end, human) - motifs.balance(board, human) < 0 and mine:
                    field = chess.square_name(move.to_square)
                    return Lesson(point + contrast,
                                  f"Before captures on {field}, compare the value of the pieces that come off, not just the number of captures." if en else
                                  f"Před braním na {field} porovnej hodnotu figur, které se vymění, ne jen počet braní.", theme="exchange_count")
                return Lesson(point + contrast, "")
            if (previous and reply.from_square == previous.to_square and after.is_capture(reply)
                    and move.from_square not in board.attacks(previous.to_square)
                    and not motifs.forks(board, move) and not motifs.forks(after, reply)):
                victim = C.capture_square(after, reply)
                if (board.piece_at(victim) == after.piece_at(victim) and victim in board.attacks(previous.to_square)
                        and victim != move.to_square and victim != move.from_square):
                    attacker = _target(board, previous.to_square, en, False).capitalize()
                    target = _target(board, victim, en)
                    return Lesson((f"{attacker} was already attacking {target}. Moving to {destination} did nothing to stop that threat." if en else
                                   f"{attacker} už napadá {target}. Tah na {destination} tu hrozbu neřeší.") + contrast,
                                  f"First ask what your opponent’s last move attacks – here {target}. Only then start your own plan." if en else
                                  f"Nejdřív se zeptej, co napadl poslední tah soupeře – tady {target}. Teprve pak začni vlastní plán.", theme="last_move")
            danger = _danger(after, reply, actual, en, mine, next_uci, before=board, move=move,
                             pv=following["lines"][0]["pv"], swing=swing)
            if danger:
                lure = motifs.forks(board, move)
                point = danger.point + contrast
                if lure and after.is_capture(reply):
                    a, b = [_target(after, s, en) for s in lure[:2]]
                    attacker = _target(after, move.to_square, en, False)
                    if reply.from_square in lure:
                        counter = after.copy(stack=False)
                        counter.push(reply)
                        counter_targets = _threats(counter, reply.to_square)
                        if counter_targets:
                            target = _target(counter, counter_targets[0], en)
                            who = _actor(after, reply, en, not mine)
                            threat = ("In the game" if actual else "One possible reply:") if en else (
                                "V partii" if actual else "Jedna možná odpověď:")
                            goes = _goes(after, reply, en)
                            point = (f"{threat} {who} {goes} and attacks {target}." if en else
                                     f"{threat} {who} {goes} a napadá {target}.") + contrast
                    point = (f"{attacker.capitalize()} forks {a} and {b}. " if en else
                             f"{attacker.capitalize()} napadá vidličkou {a} i {b}. ") + point
                    return Lesson(point, "Before counting on a fork, look for a stronger counterattack." if en else
                                  "Než se spolehneš na zisk z vidličky, hledej silnější protiútok.",
                                  danger.habit, theme="fork")
                if (best and not board.is_capture(best) and hits and after.is_capture(reply)
                        and motifs.VALUES[b.piece_type_at(hits[0])] > motifs.VALUES[after.piece_type_at(C.capture_square(after, reply))]):
                    return Lesson(point, "Before trading, look for a way to attack a more valuable piece. Would the opponent have to move it first?" if en else
                                  "Než začneš měnit, hledej útok na cennější figuru. Musel by s ní soupeř nejdřív uhnout?", danger.habit, theme="threat_first")
                return Lesson(point, danger.habit, danger.alternative, theme=danger.theme)
        if best and hits:
            return Lesson(f"{moving} {_goes(board, move, en)}." + contrast,
                          "Compare two candidate moves. Which one makes the opponent deal with a threat?" if en else
                          "Porovnej dvě možnosti. Která z nich nutí soupeře řešit hrozbu?")
        return Lesson(contrast.strip(), "")
    if board.is_castling(move):
        return _castle("", after, move, en)
    if m["cls"] == "brilliant" and motifs.offers_piece(board, move, following["lines"]):
        take = after.parse_uci(following["lines"][0]["uci"])
        who = _actor(after, take, en, not mine)
        target = _target(after, move.to_square, en)
        return Lesson(f"{moving} {_goes(board, move, en)}. Even if {who} takes {target}, Stockfish still gives {side} a playable position." if en else
                      f"{moving} {_goes(board, move, en)}. I když {who} vezme {target}, {side.lower()} má podle enginu dál hratelnou pozici.",
                      "After a sacrifice, look for the opponent's strongest defence. What will you still have if the attack stalls?" if en else
                      "Po oběti hledej nejlepší obranu soupeře. Co ti zůstane, když se útok zastaví?",
                      "Play out the exchange on the board. Who has time to bring another piece into the attack?" if en else
                      "Přehraj si výměnu na desce. Kdo má čas přivést do útoku další figuru?", theme="sacrifice")
    if move.promotion:
        return Lesson(f"The pawn becomes a {actor}. Its new moves matter immediately." if en else
                      f"Pěšec se mění na {_piece(piece, en, True)}. Nová figura může okamžitě ovlivnit okolní pole.",
                      "Before promoting, check for stalemate and knight checks." if en else
                      "Před proměnou prověř pat a zkus i šach jezdcem.", theme="promotion")
    if mate_for(following["eval"], m["color"]):
        if mating:
            n = mate_for(following["eval"], m["color"])
            if n > CHANCE_MATE_MAX:
                return Lesson("The mate is still forced." if en else "Mat je dál vynucený.", "")
            return Lesson(f"The mate is still forced: Stockfish mates in at most {n} more move{'s' if n > 1 else ''}." if en else
                          f"Mat je dál vynucený, podle Stockfishe nejpozději za {n} {'tah' if n == 1 else 'tahy' if n < 5 else 'tahů'}.",
                          "")
        return Lesson(f"After this move {side} has a forced mate. Even the best defence will not stop it." if en else
                      f"Po tomto tahu má {side.lower()} vynucený mat. Ani nejlepší obrana ho neodvrátí.",
                      "Look for the king's escape squares. Which one do you need to cover before giving check?" if en else
                      "Najdi králi úniková pole. Které musíš pokrýt, než dáš šach?")
    if board.is_check() and not board.is_capture(move) and piece != chess.KING:
        return Lesson(f"The {actor} blocks the check. The king can stay where it is." if en else
                      f"{actor.capitalize()} zakrývá šach. Král tak může zůstat na místě.",
                      "When blocking a check, ask what happens if the blocking piece is taken." if en else
                      "Když zakrýváš šach, ověř si, co se stane, když soupeř představenou figuru vezme.")
    targets = _attacks(after, move.to_square)
    forks = motifs.forks(board, move)
    if forks:
        a, b = [_target(after, s, en) for s in forks[:2]]
        source = _target(after, move.to_square, en, False).capitalize()
        return Lesson((f"{source} attacks both {a} and {b}. That double attack is called a fork." if en else
                       f"{source} napadá {a} i {b}. Takový dvojí útok se nazývá vidlička."),
                      "Look for a square that reaches two targets, then check whether the attacker can be taken." if en else
                      "Hledej pole, odkud dosáhneš na dva cíle. Pak ještě ověř, jestli soupeř nemůže útočníka vzít.",
                      "If one target moves away, can the other be saved at the same time?" if en else
                      "Když jeden cíl uhne, může tím zároveň zachránit i druhý?", theme="fork")
    if after.is_check():
        if board.is_capture(move):
            target = _target(board, C.capture_square(board, move), en)
            return Lesson(f"{moving} takes {target} with check. {'Your opponent has' if mine else 'You have'} to deal with the check first." if en else
                          f"{moving} bere {target} se šachem. {'Soupeř musí' if mine else 'Musíš'} nejprve vyřešit šach.",
                          "When you can capture with check, ask whether the reply can also take your attacker." if en else
                          "Když můžeš něco vzít se šachem, ověř si, jestli soupeř neodvrátí šach právě braním tvé figury.")
        attackers = [_target(after, s, en, False) for s in after.checkers()]
        who = (" and " if en else " a ").join(attackers)
        return Lesson((f"{who.capitalize()} gives check." if en and len(attackers) == 1 else f"{who.capitalize()} give double check." if en else
                       f"{who.capitalize()} dává šach." if len(attackers) == 1 else f"{who.capitalize()} dávají dvojitý šach."),
                      "Picture the king after the reply. Will it be more exposed, or did the check help it escape?" if en else
                      "Představ si krále po odpovědi. Bude víc na ráně, nebo mu šach naopak pomůže utéct?",
                      "Compare the ways out of check: can the king move, can the attack be blocked, or can the attacker be taken?" if en else
                      "Porovnej možnosti obrany. Může král uhnout, dá se šach zakrýt nebo jde útočníka vzít?")
    if board.is_capture(move):
        victim = _target(board, C.capture_square(board, move), en)
        played = (following.get("played") or {}).get("uci")
        take = _recapture(after, move.to_square, played)
        lines = following.get("lines") or []
        pv = lines[0].get("pv") or [] if lines else []
        engine = None
        if pv:
            try:
                engine = after.parse_uci(pv[0])
            except ValueError:
                engine = None
        if take and take.uci() != played and engine and after.is_capture(engine) and engine.to_square == move.to_square:
            take = engine
        if take and (take.uci() == played or engine is None or take == engine):
            return Lesson(_trade(board, move, after, take, mine, take.uci() == played, en),
                          "After the exchange, check whether the last piece to capture is safe." if en else
                          "Po výměně ověř, jestli figura, která dobrala jako poslední, stojí bezpečně.")
        if take:
            human = color if mine else not color
            line = _line(board, [move.uci(), *pv])
            count = _line_count(board, line, human)
            text = (f"{moving} takes {victim}." if en else f"{moving} bere {victim}.")
            if count and not _contradicts(count, None):
                text += _count_sentence(board, line, human, en, None)
            return Lesson(text, "Count the whole trade, not just the first capture. Which pieces are left at the end?" if en else
                          "Počítej celou výměnu, ne jen první braní. Které figury zůstanou na konci?")
        recapture = _target(after, move.to_square, en)
        defender = "Your opponent" if mine else "You"
        reply = "" if piece == chess.KING else (f" {defender} cannot immediately take {recapture}." if en else
                                                 f" {recapture.capitalize()} {'soupeř nemůže' if mine else 'nemůžeš'} hned vzít.")
        targets = [t for t in targets if after.piece_type_at(t) != chess.KING]
        if targets:
            target = _target(after, targets[0], en)
            return Lesson(f"{moving} takes {victim} and attacks {target}.{reply}" if en else
                          f"{moving} bere {victim} a napadá {target}.{reply}",
                          "When comparing captures, picture where each piece will land. What will it attack next?" if en else
                          "Když máš na výběr z více braní, představ si cílová pole. Co z nich ještě napadneš?",
                          "Before retreating, look for a capture that makes the opponent defend instead." if en else
                          "Než ustoupíš, zkus najít braní, po kterém se bude muset bránit soupeř.")
        return Lesson((f"{moving} takes {victim}." if en else f"{moving} bere {victim}.") + reply,
                      "Count the whole trade, not just the first capture. Which pieces are left at the end?" if en else
                      "Počítej celou výměnu, ne jen první braní. Které figury zůstanou na konci?",
                      "Before taking back automatically, check for a stronger check of your own." if en else
                      "Než automaticky dobereš, podívej se, jestli nemáš silnější šach.")
    if escape:
        return escape
    if targets:
        victim = _target(after, targets[0], en)
        source = _target(after, move.to_square, en, False).capitalize()
        if piece == chess.PAWN and after.piece_type_at(targets[0]) == chess.PAWN:
            return Lesson(f"{source} challenges {victim}. A trade could open a file for the rooks." if en else
                          f"{source} se opírá do pěšce na {chess.square_name(targets[0])}. Výměna může uvolnit sloupec pro věž.",
                          "Before trading pawns, see which rook could use the open file first." if en else
                          "Před výměnou pěšců si všimni, která věž by se na uvolněný sloupec dostala dřív.")
        if move.to_square in after.attacks(targets[0]):
            return Lesson(f"{source} attacks {victim}, which attacks it in return." if en else
                          f"{source} napadá {victim}. Obě figury teď míří na sebe.",
                          "If either side starts the exchange, who can take back?" if en else
                          "Když začneš měnit ty nebo soupeř, kdo může dobrat?")
        field = chess.square_name(targets[0])
        if insight.must_move(after, targets[0]):
            unit = after.piece_type_at(targets[0])
            loser = ("soupeř přijde" if mine else "přijdeš")
            point = (f"{source} attacks {victim}. It has to move away, otherwise it is lost." if en else
                     f"{source} napadá {victim}. {_piece(unit, en).capitalize()} musí ustoupit, jinak o "
                     f"{'něj' if C.CS[unit][4] == 'm' else 'ni'} {loser}.")
        else:
            point = f"{source} attacks {victim}." if en else f"{source} napadá {victim}."
        return Lesson(point,
                      f"Is {field} already defended, or does the other side have to react?" if en else
                      f"Je pole {field} už kryté, nebo musí druhá strana na útok reagovat?",
                      f"If the piece on {field} moves, which squares will it stop protecting?" if en else
                      f"Když figura z {field} ustoupí, která pole přestane krýt?")
    defended = [s for s in after.attacks(move.to_square) if after.color_at(s) == color
                and s not in board.attacks(move.from_square) and after.is_attacked_by(not color, s)]
    if defended:
        target = _target(after, defended[0], en)
        source = _target(after, move.to_square, en, False).capitalize()
        return Lesson(f"{source} now guards {target}, which is under attack." if en else
                      f"{source} nově kryje {target}. Na toto pole už míří i soupeř.",
                      "When you're attacked, compare retreating with bringing in a defender." if en else
                      "Když tě soupeř napadne, porovnej ústup s možností přivést dalšího obránce.")
    if m["phase"] == "opening":
        return _opening(board, move, after, None, en, line, mine)
    if piece == chess.PAWN and chess.square_name(move.to_square) in C.structure(after, color)["passed"]:
        if (own_previous is not None and own_previous.to_square == move.from_square and not board.is_capture(move)
                and chess.square_name(move.from_square) in C.structure(board, color)["passed"]):
            left = 7 - chess.square_rank(move.to_square) if color == chess.WHITE else chess.square_rank(move.to_square)
            return Lesson(f"The passed pawn keeps going: {left} square{'s' if left > 1 else ''} left to promotion." if en else
                          f"Volný pěšec jde dál, k proměně mu {'zbývá' if left == 1 or left > 4 else 'zbývají'} "
                          f"{left} {'pole' if left < 5 else 'polí'}.", "")
        return Lesson("This pawn has no enemy pawns ahead on its file or either neighbouring file. A piece may have to stop it." if en else
                      "Tomuto pěšci už nestojí v cestě soupeřův pěšec ani na sousedních sloupcích. Zastavit ho proto může být úkol pro figuru.",
                      "Before pushing a passed pawn, check whether your king can escort it." if en else
                      "Než rozběhneš volného pěšce, zkontroluj, jestli ho tvůj král dokáže doprovodit.")
    if piece == chess.PAWN:
        squares = (" and " if en else " a ").join(chess.square_name(s) for s in after.attacks(move.to_square))
        return Lesson((f"The pawn on {destination} now controls {squares}." if en else
                       f"Pěšec na {destination} teď hlídá {squares}.") + _given_up(board, move, after, line, en, mine),
                      "Before a pawn push, look for a square an enemy knight could use behind it." if en else
                      "Před postupem pěšce se podívej, jestli za ním nezbude místo pro soupeřova jezdce.")
    before = board.attacks(move.from_square) - chess.SquareSet(board.occupied_co[color])
    now = after.attacks(move.to_square) - chess.SquareSet(after.occupied_co[color])
    if piece not in (chess.PAWN, chess.KING) and len(now) > len(before):
        return Lesson(f"The {actor} now controls more squares not occupied by friendly pieces. That gives it more scope." if en else
                      f"{actor.capitalize()} teď kontroluje víc polí, na kterých nestojí vlastní figury. Má tak větší prostor pro hru.",
                      "When you have no direct threat, compare the space available to your least active piece." if en else
                      "Když nemáš přímou hrozbu, vyber nejméně aktivní figuru. Kde by dostala víc prostoru?")
    neutral = NEUTRAL_BY_CLASS.get(m["cls"], NEUTRAL_BY_CLASS["good"])
    return Lesson(neutral[0] if en else neutral[1], "")


def _ending(result: dict, human: str, en: bool) -> str:
    won = result.get("winner") == human
    if not result.get("winner"):
        endings = {
            "stalemate": ("Partie skončila patem. Král nebyl v šachu, ale nebylo čím táhnout.", "It was stalemate: no check, but no legal move."),
            "timeout_insufficient": ("Čas vypršel, ale druhá strana nemohla dát mat. Proto remíza.", "Time ran out, but the other side could not give mate. A draw."),
            "insufficient_material": ("Na mat už nezbyl materiál. Partie skončila remízou.", "Neither side had enough material for mate, so the game was drawn."),
            "draw_agreed": ("Na remíze jste se dohodli.", "You agreed a draw."),
        }
        if "repetition" in result.get("reason", ""):
            return "The game was drawn by repetition." if en else "Partie skončila remízou opakováním pozice."
        if result.get("reason") in ("fifty_moves", "seventyfive_moves"):
            return "The long stretch without a pawn move or capture led to a draw." if en else "Po dlouhé hře bez braní a bez tahu pěšcem přišla remíza."
        return endings.get(result.get("reason"), ("Partie skončila remízou.", "The game ended in a draw."))[en]
    endings = {
        "checkmate": (("Soupeř ti dal mat.", "Your opponent checkmated you."), ("Soupeři jsi dal mat.", "You checkmated your opponent.")),
        "timeout": (("Prohrál jsi na čas.", "You lost on time."), ("Soupeři vypršel čas, takže jsi vyhrál.", "You won on time.")),
        "resign": (("Partii jsi vzdal.", "You resigned."), ("Soupeř se vzdal.", "Your opponent resigned.")),
        "abandoned": (("Partii jsi opustil.", "You left the game."), ("Soupeř partii opustil.", "Your opponent left the game.")),
    }
    return endings.get(result.get("reason"), (("Prohrál jsi.", "You lost."), ("Vyhrál jsi.", "You won.")))[won][en]


def _start(analysis: dict, lang: str, pattern: tuple[str, str] | None) -> str:
    en = lang == "en"
    if analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        return "You started from a set position." if en else "Začínal jsi z rozehrané pozice."
    opening = analysis.get("opening")
    if pattern and pattern[1] == BLACKBURNE:
        return ("In the Italian Game, White's bishop on c4 put pressure on f7. Black set the Blackburne-Kostić trap: the knight went to d4, leaving the pawn on e5 as bait." if en else
                "V italské hře bílý střelcem z c4 zatlačil na f7. Černý nastražil past Blackburne-Kostić: jezdcem skočil na d4 a nechal pěšce na e5 bez krytí jako návnadu.")
    if opening and "Colle" in opening["name"] and any(m["uci"] == "d7d5" for m in analysis["moves"][:opening["ply"]]):
        return ("White used the Colle System: secure d4, prepare e4 and give the bishop on c1 room. Black challenged that plan by controlling e4 with the pawn on d5." if en else
                "Bílý zvolil systém Colle. Chtěl zpevnit d4, připravit postup na e4 a uvolnit střelce z c1. Černý proti tomu postavil pěšce na d5, který hlídal právě e4.")
    if opening and opening["name"] == "Italian Game":
        return ("In the Italian Game, White develops quickly and eyes f7 with the bishop on c4. Black's knight on c6 guards e5. Going for f7 too early can leave White's own king exposed." if en else
                "Italská hra umožňuje bílému rychlý vývin a tlak střelcem z c4 na f7. Černý jezdcem z c6 kryje e5. Při předčasném útoku na f7 může zůstat v nebezpečí vlastní král.")
    if opening and opening["name"] == "Bishop's Opening: Boi Variation":
        return ("In the Boi Variation of the Bishop’s Opening the bishops on c4 and c5 aim at f7 and f2. Both sides have to weigh an early attack against getting their king to safety." if en else
                "Ve Střelcově hře s variantou Boi mířil bílý střelcem z c4 na f7 a černý z c5 na f2. Oba tak řešili stejnou otázku: zaútočit hned, nebo nejdřív dostat do bezpečí vlastního krále?")
    if opening and opening["name"] == "King's Knight Opening: Normal Variation":
        return ("In the King’s Knight Opening, White put pressure on e5 with the knight on f3. Black’s knight on c6 both protected the pawn and joined the fight for the centre." if en else
                "V zahájení královým jezdcem bílý z f3 napadl pěšce na e5. Černý jezdcem z c6 pěšce pokryl a zároveň zapojil novou figuru do boje o střed.")
    if pattern:
        title = localize(pattern[1], lang)
        if pattern[0] == "trap":
            return f"The opening reached a known trap: {title}." if en else f"V zahájení vznikla známá past: {title}."
        return (f"{title}. The early pawn offer sets up a race between material and development." if en else
                f"{title}. Nabídka pěšce hned v zahájení postavila obě strany před volbu mezi materiálem a rychlým vývinem.")
    name = localize(opening["name"], lang) if opening else None
    b = chess.Board()
    first = b.parse_uci(analysis["moves"][0]["uci"])
    if not name:
        return f"White opened with {b.san(first)}." if en else f"Bílý začal tahem {to_czech(b.san(first))}."
    centre = []
    for color in ("white", "black"):
        for m in analysis["moves"][:8]:
            if m["color"] != color:
                continue
            move = chess.Move.from_uci(m["uci"])
            board = chess.Board(analysis["positions"][m["ply"]+1]["fen"])
            if board.piece_type_at(move.to_square) != chess.PAWN:
                continue
            sq = chess.square_name(move.to_square)
            subject = ("White" if color == "white" else "Black") if en else ("bílý" if color == "white" else "černý")
            if sq in ("d4", "e4", "d5", "e5"):
                centre.append(f"{subject} claimed space with the pawn on {sq}" if en else f"{subject} obsadil střed pěšcem na {sq}")
                break
            control = [chess.square_name(s) for s in board.attacks(move.to_square) if s in chess.SquareSet(chess.BB_CENTER)]
            if control:
                centre.append(f"{subject} used the pawn on {sq} to control {control[0]}" if en else f"{subject} pěšcem z {sq} hlídal {control[0]}")
                break
    if len(centre) == 2:
        return f"{name}. {centre[0]}, while {centre[1]}." if en else f"{name}. {centre[0].capitalize()}, zatímco {centre[1]}."
    return f"Opening: {name}." if en else f"Zahájení: {name}."


def _quality(accuracy: float | None, mine: bool, en: bool, count: int) -> str:
    if accuracy is None or count < 3:
        return ""
    if en:
        quality = ("very accurately" if accuracy >= 90 else "accurately for most of the game" if accuracy >= 80
                   else "unevenly" if accuracy >= 60 else "inconsistently")
        return ("You played " if mine else "Your opponent played ") + quality + "."
    quality = ("velmi přesně" if accuracy >= 90 else "většinou přesně" if accuracy >= 80
               else "nevyrovnaně" if accuracy >= 60 else "s velkými výkyvy")
    return ("Hrál jsi " if mine else "Soupeř hrál ") + quality + "."


def _went(before: chess.Board, move: chess.Move, en: bool, end: str) -> str:
    """The past-tense verb phrase for a decision: took a piece, castled, or went to a square."""
    if before.is_castling(move):
        return "castled" if en else "udělal rošádu"
    if before.is_capture(move):
        victim = _target(before, C.capture_square(before, move), en)
        return f"took {victim}" if en else f"vzal{end} {victim}"
    square = chess.square_name(move.to_square)
    return f"went to {square}" if en else f"táhl{end} na {square}"


def _decision(analysis: dict, m: dict, turn: bool, mine: bool, en: bool) -> str:
    i = m["ply"]
    before = chess.Board(analysis["positions"][i]["fen"])
    move = before.parse_uci(m["uci"])
    label = C.label(before, move)
    actor = _actor(before, move, en, mine)
    end = "" if C.CS[before.piece_type_at(move.from_square)][4] == "m" else "a"
    if turn:
        lead = f"The turning point was {english_text(label)}. " if en else f"Zlom přišel po {label}. "
    else:
        lead = ""
    if _pattern(analysis, i) == ("accept", BLACKBURNE):
        return lead + (f"{actor.capitalize()} took the bait on e5, inviting a double attack on the knight and the pawn on g2." if en else
                       f"{actor.capitalize()} vzal návnadu na e5. Tím umožnil dvojí útok na jezdce a na pěšce u krále na g2.")
    square = chess.square_name(move.to_square)
    if m["missedMate"]:
        k = m["missedMate"]
        who = ("You" if mine else "Your opponent") if en else ("Minul jsi" if mine else "Soupeř minul")
        moves = (m.get("better") or {}).get("moves", [])[:2 * k - 1]
        line = _numbered(before, moves, en, 2 * k - 1) if _mates(before, moves) else ""
        if en:
            return lead + f"{who} missed mate {'in one' if k == 1 else f'in {k}'}{': ' + line if line else ''}."
        return lead + f"{who} mat {'jedním tahem' if k == 1 else f'do {k} tahů'}{': ' + line if line else ''}."
    went = _went(before, move, en, end)
    if "allowed_mate" in m["reasons"]:
        return lead + (f"{actor.capitalize()} {went}, allowing a forced mate." if en else
                       f"{actor.capitalize()} {went} a umožnil{end} vynucený mat.")
    after = chess.Board(analysis["positions"][i+1]["fen"])
    if m["best"]:
        best = before.parse_uci(m["best"]["uci"])
        played = (analysis["positions"][i+1].get("played") or {}).get("uci")
        if miss := _missed_capture(before, move, best, after, played, mine, en):
            return lead + miss.point
    if "missed_fork" in m["reasons"] and m["best"]:
        best = before.parse_uci(m["best"]["uci"])
        if motifs.forks(before, best):
            field = chess.square_name(best.to_square)
            return lead + (f"{actor.capitalize()} {went}, missing a fork on {field}." if en else
                           f"{actor.capitalize()} {went}, takže vidlička na {field} zůstala nevyužitá.")
    if "allowed_fork" in m["reasons"] and m["best"]:
        best = before.parse_uci(m["best"]["uci"])
        reply = analysis["positions"][i+1]["lines"][0]
        fork = chess.square_name(chess.Move.from_uci(reply["uci"]).to_square)
        if before.piece_type_at(best.from_square) == chess.KING:
            field = chess.square_name(best.to_square)
            piece = C.EN[before.piece_type_at(move.from_square)]
            return lead + (f"{'You' if mine else 'Your opponent'} moved the {piece} to {square} instead of moving the king to {field}, allowing a fork on {fork}." if en else
                           f"{actor.capitalize()} {went} a umožnil{end} vidličku na {fork}. Lepší bylo pohnout králem na {field}.")
        return lead + (f"{actor.capitalize()} {went}, allowing a fork on {fork}." if en else
                       f"{actor.capitalize()} {went} a umožnil{end} vidličku na {fork}.")
    if i + 2 < len(analysis["moves"]):
        take = after.parse_uci(analysis["moves"][i+1]["uci"])
        if after.is_capture(take) and C.capture_square(after, take) == move.to_square:
            next_board = chess.Board(analysis["positions"][i+2]["fen"])
            back = next_board.parse_uci(analysis["moves"][i+2]["uci"])
            if next_board.is_capture(back) and C.capture_square(next_board, back) == take.to_square:
                lost, got = after.piece_type_at(move.to_square), next_board.piece_type_at(take.to_square)
                if motifs.VALUES[lost] > motifs.VALUES[got] and not before.is_capture(move):
                    return lead + (f"On {square}, {'you' if mine else 'your opponent'} traded a {C.EN[lost]} for a {C.EN[got]}." if en else
                                   f"Na {square} {'jsi vyměnil' if mine else 'soupeř vyměnil'} {_piece(lost, False, True)} za {_piece(got, False, True)}.")
    if before.is_capture(move):
        victim = _target(before, C.capture_square(before, move), en)
        if _recapture(after, move.to_square, None) and m["best"]:
            best = before.parse_uci(m["best"]["uci"])
            option = before.copy(stack=False)
            option.push(best)
            defenders = option.attacks(best.to_square) & before.attackers(not before.turn, move.to_square)
            if defenders and not before.is_capture(best):
                target = _target(option, next(iter(defenders)), en)
                return lead + (f"{actor.capitalize()} took {victim} too soon. It was stronger to attack {target} first and challenge the defence." if en else
                               f"{actor.capitalize()} vzal{end} {victim} příliš brzy. Lepší bylo nejdřív napadnout obránce: {target}.")
    if "hanging_piece" in m["reasons"]:
        reply = (analysis["positions"][i+1]["lines"] or [None])[0]
        if reply and before.is_capture(move):
            return lead + _lesson(analysis, i, "en" if en else "cs").point
        if reply:
            take = after.parse_uci(reply["uci"])
            if after.is_capture(take):
                victim = _target(after, C.capture_square(after, take), en)
                if take.to_square == move.to_square:
                    if exposed := _exposed_move(after, move, mine, en):
                        return lead + exposed.point
                    return lead + (f"{actor.capitalize()} could be taken on {square}." if en else
                                   f"Po přesunu na {square} {'mohl soupeř' if mine else 'jsi mohl'} vzít {victim}.")
                return lead + (f"{actor.capitalize()} {went}, leaving {victim} exposed." if en else
                               f"{actor.capitalize()} {went} a nechal{end} v ohrožení {victim}.")
    if turn:
        return lead + ("The initiative changed hands." if en else "Hra se překlopila na opačnou stranu.")
    return (f"The engine saw the biggest setback after {english_text(label)}." if en else
            f"Nejvíc se pozice zhoršila po {label}.")


def _finish(result: dict, human: str, analysis: dict, en: bool) -> str:
    text = _ending(result, human, en)
    last = analysis["positions"][-1]
    score = last["eval"]
    if result.get("reason") == "checkmate":
        board = chess.Board(last["fen"])
        if board.is_checkmate() and len(board.checkers()) == 1:
            checker = next(iter(board.checkers()))
            who = _target(board, checker, en, False).capitalize()
            if pin := _pinned_defence(board, en, summary=True):
                return text + " " + pin.point.split(". ", 1)[1]
            verb = "dal" if C.CS[board.piece_type_at(checker)][4] == "m" else "dala"
            return text + (f" {who} gave the final check." if en else f" {who} {verb} poslední šach.")
    if result.get("reason") not in ("timeout", "resign"):
        return text
    if result["reason"] == "resign" and result.get("winner") == other(human) and ep(score, human) >= .6:
        return ("You resigned even though Stockfish gave you a clear advantage." if en else
                "Partii jsi vzdal, přestože jsi podle Stockfishe stál výrazně lépe.")
    cp = score.get("cp") or 0
    if abs(cp) <= 30 and not score.get("mate"):
        if result["reason"] != "resign":
            return text
        explanation = ("Stockfish still judged the position equal." if en else "Podle Stockfishe byla pozice pořád vyrovnaná.")
        board = chess.Board(last["fen"])
        if last["lines"] and last["turn"] == human:
            best = board.parse_uci(last["lines"][0]["uci"])
            if board.is_capture(best):
                target = _target(board, C.capture_square(board, best), en)
                actor = _actor(board, best, en, True).capitalize()
                verb = "mohl" if C.CS[board.piece_type_at(best.from_square)][4] == "m" else "mohla"
                explanation += f" {actor} could have taken {target}." if en else f" {actor} ještě {verb} vzít {target}."
        return f"{text} {explanation}"
    better = "white" if white_ep(score) > .5 else "black"
    side = ("White" if better == "white" else "Black") if en else ("bílý" if better == "white" else "černý")
    lead = ("a decisive advantage" if abs(cp) > 300 else "an advantage" if abs(cp) > 100 else "a slight edge") if en else (
        "rozhodující převahu" if abs(cp) > 300 else "převahu" if abs(cp) > 100 else "mírnou převahu")
    if score.get("mate"):
        lead = "a forced mate" if en else "vynucený mat"
    if result["reason"] == "timeout" and result.get("winner") != better:
        return (f"Stockfish gave {side} {lead}, but the clock decided the game. " if en else
                f"Podle Stockfishe měl {side} {lead}, ale rozhodly hodiny. ") + text
    return (f"Stockfish gave {side} {lead} on the final board. " if en else
            f"Na konci měl podle Stockfishe {side} {lead}. ") + text


def overview(game: dict, analysis: dict, lang: str) -> dict[str, list[str]]:
    """The game story keyed by paragraph (see :mod:`story`); each paragraph is one verified reading."""
    from . import story

    return {p.key: [p.text] for p in story.story(game, analysis, lang)}