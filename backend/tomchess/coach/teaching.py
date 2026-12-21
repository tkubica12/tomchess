"""Beginner lessons. Each selectable card binds a verified observation to a transferable habit.

Only the game and a legal engine reply can supply concrete events. Advice is phrased as a
question or a plan, not a prediction. The model chooses between complete, compatible readings.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis import motifs, openings
from ..analysis.classify import BAD, BLUNDER, BOOK_MAX_PLY, MISTAKE, ep, mate_for, other, white_ep
from ..analysis.opening_names import localize
from . import claims as C
from .notation import english_text, to_czech


@dataclass(frozen=True)
class Lesson:
    point: str
    habit: str
    alternative: str = ""
    alternative_point: str = ""

    def readings(self) -> list[str]:
        options = [self.point + "\n\n" + self.habit]
        if self.alternative:
            options.append((self.alternative_point or self.point) + "\n\n" + self.alternative)
        return options


BLACKBURNE = "Italian Game: Blackburne-Kostić Gambit"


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
                          "Když obránce ustoupí, hledej před braním pěšce možný protiútok.")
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
                          "Než vezmeš pěšce zadarmo, zkus najít dvojí útok na svou figuru a pěšce před králem.")
        return Lesson("Blackburne-Kostić trap. The queen on g5 attacks the knight on e5 and the pawn on g2. From g2 the queen would also attack the rook on h1." if en else
                      "Past Blackburne-Kostić. Dáma na g5 napadá jezdce na e5 i pěšce na g2. Z pole g2 by dáma dosáhla i na věž na h1.",
                      "When the queen attacks twice, check the squares next to your king before saving a piece." if en else
                      "Při dvojím útoku dámy si před záchranou figury prohlédni pole kolem svého krále.")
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


def _attacks(board: chess.Board, square: int) -> list[int]:
    enemy = not board.color_at(square)
    return sorted((s for s in board.attacks(square) if board.color_at(s) == enemy),
                  key=lambda s: (board.piece_type_at(s) == chess.KING, motifs.VALUES[board.piece_type_at(s)]),
                  reverse=True)


def _threats(board: chess.Board, square: int) -> list[int]:
    return [s for s in _attacks(board, square) if board.piece_type_at(s) != chess.PAWN
            or s in (chess.F2, chess.G2, chess.F7, chess.G7)]


def _opening(board: chess.Board, move: chess.Move, after: chess.Board, name: str | None, en: bool) -> Lesson:
    """Teach the position reached, never the last name or a future variation from the game."""
    start = f"{name}. " if name else ""
    side = ("White" if board.turn else "Black") if en else ("Bílý" if board.turn else "Černý")
    piece = board.piece_type_at(move.from_square)
    sq = move.to_square
    target = _attacks(after, sq)
    if board.is_castling(move):
        return _castle(start, en)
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
            return Lesson(start + (f"The {actor} targets {chess.square_name(weak)}, a pawn only the king guards. Taking it too soon can cost a whole piece for a pawn." if en else
                                   f"{actor.capitalize()} míří na pěšce na {chess.square_name(weak)}. Kryje ho jen král. Při ukvapeném braní ale můžeš dát za pěšce celou figuru."),
                          "Before attacking a weak square near the king, check whether your own king is safe." if en else
                          "Než se pustíš do útoku na slabé pole u krále, zkontroluj bezpečí vlastního krále.")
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
        return Lesson(start + idea,
                      "When developing a piece, look for two jobs: what can it attack and what can it protect?" if en else
                      "Při vývinu hledej pro figuru dva úkoly. Co může napadnout a co přitom krýt?",
                      "If a pawn chases the piece, where could it go without losing time?" if en else
                      "Kdyby na figuru zaútočil pěšec, kam se může stáhnout a zůstat užitečná?")
    if piece == chess.PAWN:
        controlled = [chess.square_name(s) for s in after.attacks(sq)]
        if controlled:
            squares = (" and " if en else " a ").join(controlled)
            return Lesson(start + (f"The pawn controls {squares}. That can keep a piece out, but the pawn cannot return to defend its old squares." if en else
                                   f"Pěšec teď hlídá {squares}. Může tím omezit soupeřovy figury, ale na obranu původních polí se už nevrátí."),
                          "Before a pawn move, compare the squares it will guard with the ones it gives up." if en else
                          "Před tahem pěšcem porovnej pole, která začne krýt, s těmi, která opustí.")
    return Lesson(start + (f"{side} brings the {_piece(piece, en)} to {chess.square_name(sq)}. A piece can be active here, but moving it again may delay development." if en else
                           f"{side} staví {_piece(piece, en, True)} na {chess.square_name(sq)}. Aktivní postavení má cenu, další tah stejnou figurou ale může zdržet vývin."),
                  "Which piece is still waiting to join the game?" if en else "Která figura ještě čeká na zapojení do hry?")


def _castle(start: str, en: bool) -> Lesson:
    return Lesson(start + ("Castling moves the king away from the centre and brings the rook closer to it. "
                           "Pushing pawns in front of that king can open gaps." if en else
                           "Rošáda odvádí krále ze středu a přibližuje k němu věž. Postup pěšců před králem ale může otevřít mezery."),
                  "Before moving a pawn in front of your king, check which squares it will stop guarding." if en else
                  "Než pohneš pěšcem před králem, podívej se, která pole přestane krýt.",
                  "After castling, which open file could the rook use?" if en else
                  "Který otevřený sloupec by mohla po rošádě využít věž?")


def _trade(before: chess.Board, take: chess.Move, after: chess.Board, reply: chess.Move,
           mine: bool, actual: bool, en: bool) -> str:
    """Name both participants and count just these two captures, never a presumed lasting gain."""
    first = _actor(before, take, en, mine).capitalize()
    second = _actor(after, reply, en, not mine)
    victim = _target(before, C.capture_square(before, take), en)
    recaptured = _piece(after.piece_type_at(take.to_square), en, True)
    end = after.copy(stack=False)
    end.push(reply)
    player = before.turn if mine else not before.turn
    delta = motifs.balance(end, player) - motifs.balance(before, player)
    point = (f"{first} takes {victim}. {second.capitalize()} {'takes' if actual else 'could take'} the {recaptured} back." if en else
             f"{first} bere {victim}. {second.capitalize()} {'dobírá' if actual else 'může dobrat'} {recaptured}.")
    if delta and _recapture(end, reply.to_square, None):
        return point + (" Another capture is possible, so the count is not final." if en else
                        " Na stejném poli se dá brát dál, takže výměna ještě není u konce.")
    return point + _balance(delta, en, actual)


def _balance(delta: int, en: bool, actual: bool) -> str:
    if not delta:
        return " That trade is even." if en else " Je to rovná výměna."
    if en:
        units = "point" if abs(delta) == 1 else "points"
        return f" In that trade you {'' if actual else 'would '}{'gain' if delta > 0 else 'lose'} {abs(delta)} {units} of material."
    units = "bod" if abs(delta) == 1 else "body" if abs(delta) < 5 else "bodů"
    verb = ("získáš" if delta > 0 else "ztratíš") if actual else ("bys získal" if delta > 0 else "bys ztratil")
    return f" V té výměně {verb} {abs(delta)} {units} materiálu."


def _exchange(analysis: dict, ply: int, en: bool) -> Lesson | None:
    """In a longer exchange, counting only the next two captures can invent a queen win."""
    moves, positions = analysis["moves"], analysis["positions"]
    square = moves[ply]["captureSquare"]
    first = last = ply
    while first and moves[first-1]["captureSquare"] == square:
        first -= 1
    while last + 1 < len(moves) and moves[last+1]["captureSquare"] == square:
        last += 1
    if last - first < 2:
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
    point = (f"{actor} takes {taken}. The exchange ends with {final}." if en else
             f"{actor} bere {taken}. Po celé sérii braní zůstává {final}.")
    return Lesson(point + _balance(delta, en, True),
                  "Count from the first capture to the last. Which pieces did each side give up?" if en else
                  "Počítej od prvního braní až po poslední. O které figury přišla každá strana?")


def _recapture(after: chess.Board, square: int, played: str | None) -> chess.Move | None:
    candidates = [m for m in after.generate_legal_captures() if C.capture_square(after, m) == square]
    return next((m for m in candidates if m.uci() == played), candidates[0] if candidates else None)


def _danger(after: chess.Board, reply: chess.Move, played: bool, en: bool, mine: bool,
            next_uci: str | None) -> Lesson | None:
    """State exactly what the *first* engine reply does, and whether it actually happened."""
    actor = _actor(after, reply, en, not mine)
    lead = (f"In the game {actor} " if played else f"One possible reply: {actor} ") if en else (
        f"V partii {actor} " if played else f"Jedna možná odpověď: {actor} ")
    targets = motifs.forks(after, reply)
    b = after.copy(stack=False)
    b.push(reply)
    if b.is_checkmate():
        where = chess.square_name(reply.to_square)
        return Lesson(lead + (f"moves to {where} with checkmate." if en else f"táhne na {where} a dává mat."),
                      "Before you move, look at every enemy check. Can the king escape, block or capture?" if en else
                      "Než táhneš, projdi všechny soupeřovy šachy. Může král uhnout, dá se šach zakrýt nebo útočník vzít?")
    if targets:
        a, c = (_target(b, s, en) for s in targets[:2])
        where = chess.square_name(reply.to_square)
        return Lesson(lead + (f"moves to {where}, attacking {a} and {c} at once." if en else
                              f"táhne na {where} a napadá zároveň {a} i {c}."),
                      "Look for a square from which one enemy piece could attack two targets." if en else
                      "Hledej pole, odkud by jedna soupeřova figura dosáhla na dva cíle najednou.")
    if after.is_capture(reply):
        square = C.capture_square(after, reply)
        target = _target(after, square, en)
        defended = bool(after.attackers(not after.turn, square))
        recapture = _recapture(b, reply.to_square, next_uci if played else None)
        capturer = _target(b, reply.to_square, en)
        defender = ("You" if mine else "Your opponent") if en else ("nemůžeš" if mine else "soupeř nemůže")
        targets = _threats(b, reply.to_square)
        if targets and not recapture:
            victim = _target(b, targets[0], en)
            return Lesson(lead + (f"takes {target} and attacks {victim}. {defender} cannot immediately take {capturer}." if en else
                                  f"bere {target} a napadá {victim}. {capturer.capitalize()} {defender} hned vzít."),
                          "Before starting an attack, check which of your own pieces a counterattack could hit." if en else
                          "Než zaútočíš, podívej se i na svou polovinu desky. Co ti může soupeř napadnout protiútokem?",
                          "After a capture, look beyond the first target. What else can the attacker reach?" if en else
                          "Po braní se podívej i za první cíl. Kam ještě útočník dosáhne?")
        if recapture:
            pair = _trade(after, reply, b, recapture, not mine, played and recapture.uci() == next_uci, en)
            if not played:
                pair = ("One possible line: " if en else "Jedna možnost: ") + pair
            return Lesson(pair, "Compare the value of the pieces, not just the number of captures." if en else
                          "Porovnej hodnotu figur, ne jen počet braní.")
        if not defended and not after.is_en_passant(reply):
            why = f"Nothing guards {target}." if en else f"{target.capitalize()} nic nekryje."
        else:
            why = f"{defender} cannot immediately take {capturer}." if en else f"{capturer.capitalize()} {defender} hned vzít."
        return Lesson(lead + (f"takes {target}. " if en else f"bere {target}. ") + why,
                      "Before you let a piece go, ask who can take back and what will be left." if en else
                      "Než něco nabídneš k výměně, zkus si říct, kdo dobere a co pak na desce zbude.",
                      "Before a trade, count the attackers and defenders of the capture square." if en else
                      "Před výměnou spočítej útočníky i obránce na poli, kde se bude brát.")
    attacked = _threats(b, reply.to_square)
    if attacked:
        victim = _target(b, attacked[0], en)
        if len(attacked) > 1:
            victim += (" and " if en else " i ") + _target(b, attacked[1], en)
        return Lesson(lead + (f"moves to {chess.square_name(reply.to_square)} and attacks {victim}." if en else
                              f"táhne na {chess.square_name(reply.to_square)} a napadá {victim}."),
                      "Can your opponent attack a piece while improving their own position? Check its escape squares first." if en else
                      "Může soupeř vylepšit svoji pozici a přitom něco napadnout? Předem si najdi ústupové pole.",
                      "Before developing a piece, look for pawn pushes that would drive it away." if en and b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Než vyvineš figuru, zkontroluj, jestli ji soupeř nemůže zahnat pěšcem." if b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Can you protect the target and make a threat of your own?" if en else
                      "Můžeš napadenou figuru krýt a zároveň sám něco pohrozit?")
    return None


def _pinned_defence(board: chess.Board, en: bool) -> Lesson | None:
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
            return Lesson(f"Checkmate. {guard} cannot take {attacker}: {slider} would then attack the king on {king}. This is a pin." if en else
                          f"Mat. {guard} nemůže vzít {attacker}. Po odkrytí dá {slider} šach králi na {king}. Tomu se říká vazba.",
                          "When counting defenders, leave out any piece that would expose its own king by moving." if en else
                          "Při počítání obránců vynech figuru, která by svým tahem vystavila vlastního krále šachu.")
    return None


def lesson(analysis: dict, ply: int, lang: str) -> Lesson:
    m = analysis["moves"][ply]
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = board.parse_uci(m["uci"])
    after = board.copy(stack=False)
    after.push(move)
    en = lang == "en"
    pattern = _pattern(analysis, ply)
    if pattern and not (m["forced"] or m["missedMate"] or "allowed_mate" in m["reasons"] or after.is_game_over()):
        named = _named_lesson(pattern, board, move, after, following, en, m["by"] == "human")
        if named:
            return named
    if (m["captureSquare"] is not None and m["cls"] not in BAD and not m["missedMate"]
            and not after.is_check() and not following["eval"].get("mate")):
        exchange = _exchange(analysis, ply, en)
        if exchange:
            return exchange
    previous = chess.Move.from_uci(analysis["moves"][ply-1]["uci"]) if ply else None
    next_uci = analysis["moves"][ply+2]["uci"] if ply+2 < len(analysis["moves"]) else None
    card = _move_lesson(m, board, move, after, following, en, _name_at(analysis, ply, lang) if m["cls"] == "book" else None,
                        previous, next_uci)
    if pattern:
        title = localize(pattern[1], lang)
        if not card.point.startswith(title):
            return Lesson(f"{title}. {card.point}", card.habit, card.alternative,
                          f"{title}. {card.alternative_point}" if card.alternative_point else "")
    return card


def _move_lesson(m: dict, board: chess.Board, move: chess.Move, after: chess.Board, following: dict,
                 en: bool, opening: str | None, previous: chess.Move | None, next_uci: str | None) -> Lesson:
    color = board.turn
    side = ("White" if color else "Black") if en else ("Bílý" if color else "Černý")
    piece = after.piece_type_at(move.to_square)
    actor = _piece(piece, en)
    mine = m["by"] == "human"
    moving = _actor(board, move, en, mine).capitalize()
    destination = chess.square_name(move.to_square)
    if after.is_checkmate():
        pin = _pinned_defence(after, en)
        if pin:
            return pin
        return Lesson(f"{moving} moves to {destination} with checkmate. The king has no escape." if en else
                      f"{moving.capitalize()} táhne na {destination} a dává mat. Král nemá únikové pole.",
                      "When hunting for mate, count the king's exits before choosing your check." if en else
                      "Když hledáš mat, nejdřív spočítej králi úniková pole a teprve pak vybírej šach.")
    if after.is_stalemate():
        return Lesson("The king is not in check, but there is no legal move. That's stalemate, a draw." if en else
                      "Král není v šachu, ale jeho strana nemá legální tah. To je pat, tedy remíza.",
                      "When ahead, leave the king a move unless you are giving check." if en else
                      "Když vyhráváš a nedáváš šach, ověř si, že soupeři zbývá nějaký tah.")
    if m["forced"]:
        return Lesson("This was the only legal move. The real choice came earlier." if en else
                      "Tohle byl jediný legální tah. Tady už nebylo mezi čím vybírat.",
                      "Go back one turn: where could you have kept a second option?" if en else
                      "Vrať se o tah zpět. Kde sis mohl nechat druhou možnost?")
    if m["missedMate"]:
        return Lesson(f"{side} had a forced mate, but this move lets it slip. A material gain matters less than ending the game." if en else
                      f"{side} měl vynucený mat, tímto tahem ho ale minul. Ukončit partii je cennější než získat materiál.",
                      "Before taking a piece near the king, look for a check that cuts off the last escape." if en else
                      "Než vezmeš figuru u krále, hledej šach, který mu zavře poslední cestu ven.",
                      "Imagine the king's best escape after each check. Can a second piece cover it?" if en else
                      "Představ si po každém šachu nejlepší únik krále. Může ho pokrýt druhá figura?")
    incoming = mate_for(following["eval"], other(m["color"]))
    if incoming and incoming <= 2:
        where = _target(after, move.to_square, en, False).capitalize()
        point = ((f"{where} blocks the check." if en else f"{where} zakrývá šach.")
                 if board.is_check() and not board.is_capture(move) and piece != chess.KING
                 else (f"{moving} moves to {destination}." if en else f"{moving.capitalize()} táhne na {destination}."))
        point += (" You now face a forced mate." if mine else " You can now force mate.") if en else (
            " Teď ti hrozí vynucený mat." if mine else " Teď můžeš vynutit mat.")
        if "allowed_mate" in m["reasons"] and m.get("better"):
            best = board.parse_uci(m["better"]["moves"][0])
            point += (f" {board.san(best)} would have avoided that mate." if en else
                      f" Mat by odvrátil tah {to_czech(board.san(best))}.")
        if m["epBefore"] <= .25:
            point += (" The position was already difficult." if en else " Pozice už předtím byla těžká.")
        return Lesson(point, "Go back to the first threat against the king. Was there still time to get it to safety?" if en else
                      "Vrať se k první hrozbě proti králi. Byl tam ještě čas dostat ho do bezpečí?")
    if board.is_check() and piece == chess.KING and m["cls"] not in BAD:
        origin = chess.square_name(move.from_square)
        point = (f"{moving} escapes check on {destination}." if en else f"{moving} ustupuje ze šachu na {destination}.")
        if board.has_castling_rights(color):
            point += (" Moving the king rules out castling." if en else " Po tahu králem už nepůjde udělat rošádu.")
        else:
            point = (f"The king leaves {origin} for {destination}, out of check." if en else point)
        return Lesson(point, "When in check, compare moving the king with blocking or taking the checking piece." if en else
                      "Při šachu porovnej ústup krále se zakrytím šachu nebo braním útočící figury.")
    if m["cls"] == "book":
        return _opening(board, move, after, opening, en)
    if m["cls"] in BAD:
        better = m.get("better")
        best = board.parse_uci(better["moves"][0]) if better and better["moves"] else None
        contrast = ""
        if best:
            san = board.san(best) if en else to_czech(board.san(best))
            b = board.copy(stack=False)
            b.push(best)
            hits = _attacks(b, best.to_square)
            if board.is_castling(best):
                contrast = " Castling instead would move the king away from the centre." if en else " Lepší byla rošáda, která by odvedla krále ze středu."
                cover = chess.G2 if color else chess.G7
                if (b.piece_at(cover) == chess.Piece(chess.PAWN, color) and cover in b.attacks(best.to_square)
                        and b.is_attacked_by(not color, cover) and cover not in board.attacks(best.from_square)):
                    pawn = _target(b, cover, en)
                    contrast = f" Castling would have sheltered the king and let it defend {pawn}." if en else f" Lepší byla rošáda: král by se schoval a kryl {pawn}."
            elif board.is_capture(best):
                square = C.capture_square(board, best)
                target = _target(board, square, en)
                if not board.attackers(not color, square) and not board.is_en_passant(best):
                    noun = board.piece_type_at(square)
                    target = (f"the undefended {C.EN[noun]} on {chess.square_name(square)}" if en else
                              f"{'nekrytého' if C.CS[noun][4] == 'm' else 'nekrytou'} {target}")
                contrast = f" Better was {san}, taking {target}." if en else f" Lepší bylo vzít {target}."
            elif hits and "missed_fork" not in m["reasons"]:
                target = _target(b, hits[0], en)
                contrast = f" The stronger {san} would attack {target}." if en else f" Lepší bylo zahrát {san} a napadnout {target}."
                if len(better["moves"]) > 1:
                    response = b.parse_uci(better["moves"][1])
                    if response.from_square == hits[0] and not b.is_capture(response):
                        field = chess.square_name(response.to_square)
                        contrast += (f" In that line it retreats to {field}." if en else f" Ve variantě následuje ústup na {field}.")
            else:
                contrast = f" The engine prefers {san}." if en else f" Podle enginu bylo lepší {san}."
        if "allowed_mate" in m["reasons"]:
            return Lesson((f"{side} now faces a forced mate. Even the best defence cannot save the king." if en else
                           f"{side} teď čelí vynucenému matu. Krále už nezachrání ani nejlepší obrana.") + contrast,
                          "Before you attack, imagine it's the opponent's turn. Which check would be hardest to meet?" if en else
                          "Před útokem si představ, že táhne soupeř. Který jeho šach by se ti odvracel nejhůř?")
        if best and "missed_fork" in m["reasons"]:
            targets = motifs.forks(board, best)
            if targets:
                a, second = [_target(board, s, en) for s in targets[:2]]
                who = _target(b, best.to_square, en, False).capitalize()
                field = chess.square_name(best.to_square)
                owner = ("You" if mine else "Your opponent") if en else ("Mohl jsi" if mine else "Soupeř mohl")
                first = (f"{owner} could have played {san} instead." if en else f"{owner} místo toho zahrát {san}.")
                if best.from_square == move.from_square:
                    first = (f"{moving} went to {destination} instead of {field}." if en else
                             f"{moving} míří na {destination} místo na {field}.")
                return Lesson(first + (f" {who} would fork {a} and {second}." if en else
                                       f" {who} má na dosah dva cíle: {a} i {second}. To by byla vidlička."),
                              "Look for a check that also attacks a valuable piece." if en and b.is_check() else
                              "Hledej šach, který současně napadne cennou figuru." if b.is_check() else
                              "Which two pieces could be attacked from a single square?" if en else
                              "Které dvě figury se dají napadnout z jediného pole?")
        if following.get("lines") and following["lines"][0]["pv"]:
            first = following["lines"][0]["pv"][0]
            reply = after.parse_uci(first)
            actual = first == (following.get("played") or {}).get("uci")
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
                                  "Než přesuneš figuru, zkontroluj, kdo napadá cílové pole a kdo tam může dobrat.")
            if after.is_capture(reply) and C.capture_square(after, reply) == move.to_square and board.is_capture(move):
                point = _trade(board, move, after, reply, mine, actual, en)
                if best and hits and not board.is_capture(best) and hits[0] in board.attackers(not color, move.to_square):
                    return Lesson(point + contrast,
                                  "Before trading, see if you can first drive away a defender." if en else
                                  "Než začneš měnit, zkus nejdřív zahnat obránce.",
                                  "Count the defenders again after the bishop moves." if en and b.piece_type_at(hits[0]) == chess.BISHOP else
                                  "Po ústupu střelce znovu spočítej obránce." if b.piece_type_at(hits[0]) == chess.BISHOP else
                                  "How would the trade change if a defender moved?" if en else "Jak by se výměna změnila po ústupu obránce?",
                                  point + (f" But {san} would attack a defender: " if en else f" Tah {san} by ale napadl obránce: ")
                                  + _target(b, hits[0], en) + ".")
                return Lesson(point + contrast,
                              "Look one capture further. Which piece would be left on the square?" if en else
                              "Podívej se o jedno braní dál. Která figura na poli zůstane?")
            if (previous and reply.from_square == previous.to_square and after.is_capture(reply)
                    and not motifs.forks(board, move) and not motifs.forks(after, reply)):
                victim = C.capture_square(after, reply)
                if (board.piece_at(victim) == after.piece_at(victim) and victim in board.attacks(previous.to_square)
                        and victim != move.to_square and victim != move.from_square):
                    attacker = _target(board, previous.to_square, en, False).capitalize()
                    target = _target(board, victim, en)
                    return Lesson((f"{attacker} was already attacking {target}. Moving to {destination} did nothing to stop that threat." if en else
                                   f"{attacker} už napadá {target}. Tah na {destination} tu hrozbu neřeší.") + contrast,
                                  "What did your opponent’s last move attack? Check that before starting your own plan." if en else
                                  "Co napadl poslední tah soupeře? Zkontroluj to dřív, než začneš vlastní plán.")
            danger = _danger(after, reply, actual, en, mine, next_uci)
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
                            to = chess.square_name(reply.to_square)
                            threat = ("In the game" if actual else "One possible reply:") if en else (
                                "V partii" if actual else "Jedna možná odpověď:")
                            point = (f"{threat} {who} escapes to {to} and attacks {target}." if en else
                                     f"{threat} {who} uniká na {to} a napadá {target}.") + contrast
                    point = (f"{attacker.capitalize()} forks {a} and {b}. " if en else
                             f"{attacker.capitalize()} napadá vidličkou {a} i {b}. ") + point
                    return Lesson(point, "Before counting a fork as a win, ask if the other player can ignore it and threaten more." if en else
                                  "Než si započítáš zisk z vidličky, zeptej se: může ji soupeř ignorovat a pohrozit něčím horším?",
                                  danger.habit)
                if (best and not board.is_capture(best) and hits and after.is_capture(reply)
                        and motifs.VALUES[b.piece_type_at(hits[0])] > motifs.VALUES[after.piece_type_at(C.capture_square(after, reply))]):
                    return Lesson(point, "Before trading, look for a way to attack a more valuable piece. Would the opponent have to move it first?" if en else
                                  "Než začneš měnit, hledej útok na cennější figuru. Musel by s ní soupeř nejdřív uhnout?", danger.habit)
                return Lesson(point, danger.habit, danger.alternative)
        if best and hits:
            return Lesson((f"{moving} went to {destination} and missed a chance to create a threat." if en else
                           f"{moving} míří na {destination}. Šlo ale vytvořit hrozbu.") + contrast,
                          "Compare two candidate moves. Which one makes the opponent deal with a threat?" if en else
                          "Porovnej dvě možnosti. Která z nich nutí soupeře řešit hrozbu?")
        return Lesson((f"The engine's assessment got worse for {side}. It does not point to a single clear tactical reason." if en else
                       f"Podle enginu si {side.lower()} pohoršil. Jednoznačný taktický důvod tu nevidím.") + contrast,
                      "Replay both choices for one reply. Which one leaves fewer pieces needing protection?" if en else
                      "Přehraj si obě možnosti o jednu odpověď dál. Kde ti zbývá méně figur, které musíš bránit?")
    if board.is_castling(move):
        return _castle("", en)
    if m["cls"] == "brilliant" and piece == chess.PAWN and not board.is_capture(move):
        threats = _threats(after, move.to_square)
        if threats and after.piece_type_at(threats[0]) != chess.PAWN:
            target = _target(after, threats[0], en)
            return Lesson(f"The pawn on {destination} attacks {target}. If the piece retreats, {side} gains time to develop." if en else
                          f"Pěšec na {destination} napadá {target}. Když napadená figura ustoupí, {side.lower()} získá čas na vývin.",
                          "Before retreating from a pawn, check if you can trade your piece instead." if en else
                          "Když tě napadne pěšec, zvaž před ústupem, jestli nemůžeš svou figuru vyměnit.")
    if m["cls"] == "brilliant" and m["materialChange"]["played"] < 0:
        return Lesson(f"In the engine line {side} gives up material but keeps a playable position. Piece activity and king safety can outweigh the count." if en else
                      f"Ve variantě enginu {side.lower()} odevzdává materiál, přesto má dál hratelnou pozici. Aktivita figur a bezpečí krále mohou být důležitější než počet bodů.",
                      "After a sacrifice, look for the opponent's strongest defence. What will you still have if the attack stalls?" if en else
                      "Po oběti hledej nejlepší obranu soupeře. Co ti zůstane, když se útok zastaví?",
                      "Play out the exchange on the board. Who has time to bring another piece into the attack?" if en else
                      "Přehraj si výměnu na desce. Kdo má čas přivést do útoku další figuru?")
    if move.promotion:
        return Lesson(f"The pawn becomes a {actor}. Its new moves matter immediately." if en else
                      f"Pěšec se mění na {_piece(piece, en, True)}. Nová figura může okamžitě ovlivnit okolní pole.",
                      "Before promoting, check for stalemate and knight checks." if en else
                      "Před proměnou prověř pat a zkus i šach jezdcem.")
    if mate_for(following["eval"], m["color"]):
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
                      "Když jeden cíl uhne, může tím zároveň zachránit i druhý?")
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
        if take:
            return Lesson(_trade(board, move, after, take, mine, take.uci() == played, en),
                          "After the exchange, check whether the last piece to capture is safe." if en else
                          "Po výměně ověř, jestli figura, která dobrala jako poslední, stojí bezpečně.")
        recapture = _target(after, move.to_square, en)
        defender = "Your opponent" if mine else "You"
        if targets:
            target = _target(after, targets[0], en)
            return Lesson(f"{moving} takes {victim} and attacks {target}. {defender} cannot take {recapture} immediately." if en else
                          f"{moving} bere {victim} a napadá {target}. {recapture.capitalize()} {'soupeř nemůže' if mine else 'nemůžeš'} hned vzít.",
                          "When comparing captures, picture where each piece will land. What will it attack next?" if en else
                          "Když máš na výběr z více braní, představ si cílová pole. Co z nich ještě napadneš?",
                          "Before retreating, look for a capture that makes the opponent defend instead." if en else
                          "Než ustoupíš, zkus najít braní, po kterém se bude muset bránit soupeř.")
        reply = f"{defender} cannot immediately take {recapture}." if en else (
            f"{recapture.capitalize()} {'soupeř nemůže' if mine else 'nemůžeš'} hned vzít.")
        return Lesson((f"{moving} takes {victim}. " if en else f"{moving} bere {victim}. ") + reply,
                      "Count the whole trade, not just the first capture. Which pieces are left at the end?" if en else
                      "Počítej celou výměnu, ne jen první braní. Které figury zůstanou na konci?",
                      "Before taking back automatically, check for a stronger check of your own." if en else
                      "Než automaticky dobereš, podívej se, jestli nemáš silnější šach.")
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
        return Lesson(f"{source} attacks {victim}. Defending it can cost time." if en else
                      f"{source} napadá {victim}. Obrana může stát čas.",
                      "Is the target already defended, or does the opponent have to react?" if en else
                      "Je cíl už krytý, nebo musí soupeř na útok reagovat?",
                      "If the target moves, which squares will it stop protecting?" if en else
                      "Když napadená figura ustoupí, která pole přestane krýt?")
    defended = [s for s in after.attacks(move.to_square) if after.color_at(s) == color
                and s not in board.attacks(move.from_square) and after.is_attacked_by(not color, s)]
    if defended:
        target = _target(after, defended[0], en)
        source = _target(after, move.to_square, en, False).capitalize()
        return Lesson(f"{source} now guards {target}. That piece is under attack, so the extra defender matters." if en else
                      f"{source} nově kryje {target}. Na toto pole už míří i soupeř.",
                      "When you're attacked, compare retreating with bringing in a defender." if en else
                      "Když tě soupeř napadne, porovnej ústup s možností přivést dalšího obránce.")
    if m["phase"] == "opening":
        return _opening(board, move, after, None, en)
    if piece == chess.PAWN and chess.square_name(move.to_square) in C.structure(after, color)["passed"]:
        return Lesson("This pawn has no enemy pawns ahead on its file or either neighbouring file. A piece may have to stop it." if en else
                      "Tomuto pěšci už nestojí v cestě soupeřův pěšec ani na sousedních sloupcích. Zastavit ho proto může být úkol pro figuru.",
                      "Before pushing a passed pawn, check whether your king can escort it." if en else
                      "Než rozběhneš volného pěšce, zkontroluj, jestli ho tvůj král dokáže doprovodit.")
    if piece == chess.PAWN:
        squares = (" and " if en else " a ").join(chess.square_name(s) for s in after.attacks(move.to_square))
        return Lesson(f"The pawn on {destination} now controls {squares}. It cannot go back to cover its old squares." if en else
                      f"Pěšec na {destination} teď hlídá {squares}. K obraně původních polí se už nevrátí.",
                      "Before a pawn push, look for a square an enemy knight could use behind it." if en else
                      "Před postupem pěšce se podívej, jestli za ním nezbude místo pro soupeřova jezdce.")
    before = board.attacks(move.from_square) - chess.SquareSet(board.occupied_co[color])
    now = after.attacks(move.to_square) - chess.SquareSet(after.occupied_co[color])
    if piece not in (chess.PAWN, chess.KING) and len(now) > len(before):
        return Lesson(f"The {actor} now controls more squares not occupied by friendly pieces. That gives it more scope." if en else
                      f"{actor.capitalize()} teď kontroluje víc polí, na kterých nestojí vlastní figury. Má tak větší prostor pro hru.",
                      "When you have no direct threat, compare the space available to your least active piece." if en else
                      "Když nemáš přímou hrozbu, vyber nejméně aktivní figuru. Kde by dostala víc prostoru?")
    return Lesson(f"The engine sees no major drop for {side}. The move does not have a clear tactical explanation." if en else
                  f"Podle enginu si {side.lower()} výrazně nepohoršil. Jasný taktický důvod tu nevidím.",
                  "Which king can get to the important squares first? Count the steps." if en and m["phase"] == "endgame" else
                  "Který král to má ke klíčovým polím blíž? Zkus si spočítat kroky." if m["phase"] == "endgame" else
                  "Find the piece with the least room. Which exchange would open a route for it?" if en else
                  "Najdi figuru s nejmenším prostorem. Která výměna by jí otevřela cestu?")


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


def _turn(analysis: dict) -> int | None:
    """The first big swing that hands over the initiative, not the final blow or a transient dip."""
    scores = [white_ep(p["eval"]) for p in analysis["positions"]]
    for i in range(1, len(scores) - 1):
        before, after = scores[i-1:i+1]
        if abs(after - before) < .15:
            continue
        if ((before <= .6 and after > .53 and min(scores[i:]) > .5 and scores[-1] >= .6)
                or (before >= .4 and after < .47 and max(scores[i:]) < .5 and scores[-1] <= .4)):
            return i - 1
    return None


def _early_loss(analysis: dict, weak: list[dict], worst: dict, mine: bool, en: bool) -> tuple[int, str] | None:
    """An earlier piece lost to a pawn, without implying this decided the game."""
    for m in weak:
        i = m["ply"]
        if i >= worst["ply"]:
            break
        if m["loss"] < BLUNDER or "hanging_piece" not in m["reasons"]:
            continue
        before = chess.Board(analysis["positions"][i]["fen"])
        after = chess.Board(analysis["positions"][i+1]["fen"])
        move = before.parse_uci(m["uci"])
        reply = after.parse_uci(analysis["moves"][i+1]["uci"])
        victim = C.capture_square(after, reply)
        if (not after.is_capture(reply) or before.piece_at(reply.from_square) != chess.Piece(chess.PAWN, not before.turn)
                or victim not in motifs.hanging(before, before.turn) or before.piece_at(victim) != after.piece_at(victim)):
            continue
        label = C.label(before, move)
        lost = _target(after, victim, en)
        pawn = chess.square_name(reply.from_square)
        return i, (f"After {english_text(label)}, {'you' if mine else 'your opponent'} lost {lost} to the pawn on {pawn}." if en else
                   f"Po {label} {'jsi ztratil' if mine else 'soupeř ztratil'} {lost}. Pěšec z {pawn} tohle pole napadal už před tahem.")
    return None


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
                "Bílý zvolil systém Colle. Plán je zpevnit d4, připravit postup na e4 a uvolnit střelce z c1. Černý proti tomu postavil pěšce na d5, který hlídá právě e4.")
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


def _strength(analysis: dict, m: dict, mine: bool, en: bool) -> str:
    """A played, non-routine move serving two purposes. No PV text or inferred material gains."""
    i = m["ply"]
    if i < 2 or m["cls"] not in ("great", "brilliant", "best", "excellent", "book") or m["san"].endswith("#"):
        return ""
    if m["captureSquare"] is not None and m["captureSquare"] == analysis["moves"][i-1]["captureSquare"]:
        return ""
    before = chess.Board(analysis["positions"][i]["fen"])
    after = chess.Board(analysis["positions"][i+1]["fen"])
    move = before.parse_uci(m["uci"])
    actor = _actor(before, move, en, mine).capitalize()
    sq = chess.square_name(move.to_square)
    if m["cls"] == "book":
        if (before.piece_type_at(move.from_square) in (chess.KNIGHT, chess.BISHOP)
                and chess.square_rank(move.from_square) in (0, 7)
                and after.attacks(move.to_square) & chess.SquareSet(chess.BB_CENTER)):
            return (f"{actor} came to {sq} and helped control the centre." if en else
                    f"{actor} se na {sq} hned zapojil do boje o střed.")
        return ""
    if before.is_castling(move):
        return ("You brought your king to safety by castling." if mine else "Your opponent castled to protect the king.") if en else (
            "Rošádou jsi dostal krále ze středu." if mine else "Soupeř rošádou odvedl krále ze středu.")
    threats = _attacks(after, move.to_square)
    if any(C.capture_square(after, reply) == move.to_square for reply in after.generate_legal_captures()):
        return ""
    if not threats:
        return ""
    target = _target(after, threats[0], en)
    if len(threats) >= 2 and motifs.forks(before, move):
        second = _target(after, threats[1], en)
        return (f"{actor} reached {sq} and attacked both {target} and {second}." if en else
                f"{actor} po přesunu na {sq} napadá {target} i {second}.")
    if before.piece_type_at(move.from_square) == chess.PAWN and threats[0] in chess.SquareSet(chess.BB_CENTER):
        return (f"{actor} challenged the centre by attacking {target}." if en else
                f"{actor} se zapojil do boje o střed útokem na {target}.")
    if before.piece_type_at(move.from_square) in (chess.KNIGHT, chess.BISHOP) and m["phase"] == "opening":
        return f"{actor} came to {sq} with pressure on {target}." if en else f"{actor} se na {sq} zapojil do útoku na {target}."
    if before.is_capture(move):
        taken = _target(before, C.capture_square(before, move), en)
        return f"{actor} took {taken} and attacked {target}." if en else f"{actor} bere {taken} a zároveň napadá {target}."
    return ""


def _decision(analysis: dict, m: dict, turn: bool, mine: bool, en: bool) -> str:
    i = m["ply"]
    before = chess.Board(analysis["positions"][i]["fen"])
    move = before.parse_uci(m["uci"])
    label = C.label(before, move)
    actor = _actor(before, move, en, mine)
    if turn:
        lead = f"The turning point was {english_text(label)}. " if en else f"Zlom přišel po {label}. "
    else:
        lead = ""
    if _pattern(analysis, i) == ("accept", BLACKBURNE):
        return lead + (f"{actor.capitalize()} took the bait on e5, inviting a double attack on the knight and the pawn on g2." if en else
                       f"{actor.capitalize()} vzal návnadu na e5. Tím umožnil dvojí útok na jezdce a na pěšce u krále na g2.")
    square = chess.square_name(move.to_square)
    if m["missedMate"]:
        return lead + (f"{actor.capitalize()} went to {square} instead of pursuing a forced mate." if en else
                       f"Po tahu na {square} zůstala nevyužitá možnost vynutit mat.")
    if "allowed_mate" in m["reasons"]:
        return lead + (f"{actor.capitalize()} went to {square}, allowing a forced mate." if en else
                       f"{actor.capitalize()} jde na {square} a umožňuje vynucený mat.")
    after = chess.Board(analysis["positions"][i+1]["fen"])
    if "missed_fork" in m["reasons"] and m["best"]:
        best = before.parse_uci(m["best"]["uci"])
        if motifs.forks(before, best):
            field = chess.square_name(best.to_square)
            return lead + (f"{actor.capitalize()} went to {square}, missing a fork on {field}." if en else
                           f"{actor.capitalize()} míří na {square}, takže vidlička na {field} zůstala nevyužitá.")
    if "allowed_fork" in m["reasons"] and m["best"]:
        best = before.parse_uci(m["best"]["uci"])
        if before.piece_type_at(best.from_square) == chess.KING:
            field = chess.square_name(best.to_square)
            piece = C.EN[before.piece_type_at(move.from_square)]
            return lead + (f"{'You' if mine else 'Your opponent'} moved the {piece} to {square} instead of moving the king to {field}." if en else
                           f"{actor.capitalize()} míří na {square}. Lepší bylo pohnout králem na {field}.")
        return lead + (f"{actor.capitalize()} went to {square}, allowing a fork." if en else
                       f"{actor.capitalize()} míří na {square} a umožňuje vidličku.")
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
                               f"{actor.capitalize()} bere {victim} příliš brzy. Lepší bylo nejdřív napadnout obránce: {target}.")
    if "hanging_piece" in m["reasons"]:
        reply = (analysis["positions"][i+1]["lines"] or [None])[0]
        if reply:
            take = after.parse_uci(reply["uci"])
            if after.is_capture(take):
                victim = _target(after, C.capture_square(after, take), en)
                return lead + (f"{actor.capitalize()} went to {square}, leaving {victim} exposed." if en else
                               f"{actor.capitalize()} míří na {square} a nechává v ohrožení {victim}.")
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
            if pin := _pinned_defence(board, en):
                return text + " " + pin.point.split(". ", 1)[1]
            return text + (f" {who} gave the final check." if en else f" {who} dává poslední šach.")
    if result.get("reason") not in ("timeout", "resign"):
        return text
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
                explanation += f" {actor} could have taken {target}." if en else f" {actor} ještě může vzít {target}."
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
    """Select evidence about each player independently; never infer the result from an evaluation."""
    en = lang == "en"
    human = game["humanColor"]
    moves = analysis["moves"]
    parts = {}
    if not moves:
        return {"end": [_ending(game["result"], human, en)]}
    patterns = {i: p for i in range(min(len(moves), BOOK_MAX_PLY)) if (p := _pattern(analysis, i))}
    pattern = next((p for p in reversed(patterns.values()) if p[0] in ("trap", "offer")), None)
    parts["start"] = [_start(analysis, lang, pattern)]
    turn = _turn(analysis)
    for color in ("white", "black"):
        mine = color == human
        own = [m for m in moves if m["color"] == color and not m["forced"]]
        if not own:
            continue
        weak = [m for m in own if m["cls"] in BAD]
        grade = _quality(analysis["accuracy"][color], mine, en, len(own))
        highlights = []
        for m in sorted(own, key=lambda x: (x["cls"] == "book", x["cls"] not in ("great", "brilliant"), not x["chances"])):
            fact = _strength(analysis, m, mine, en)
            if fact:
                if highlights and m["cls"] == "book":
                    break
                highlights.append((m["ply"], fact))
            if len(highlights) == 2:
                break
        worst = max(weak, key=lambda m: m["loss"], default=None)
        key = moves[turn] if turn is not None and moves[turn]["color"] == color else worst
        if key and patterns.get(key["ply"]) == ("offer", BLACKBURNE):
            setback = ("The gambit was risky: the knight on d4 could be exchanged." if en else
                       "Gambit byl riskantní, protože jezdec na d4 se dal vyměnit.")
        else:
            setback = _decision(analysis, key, key["ply"] == turn, mine, en) if key else ""
        if key and worst and worst["ply"] > key["ply"] and worst["cls"] == "blunder":
            board = chess.Board(analysis["positions"][worst["ply"]]["fen"])
            move = board.parse_uci(worst["uci"])
            if motifs.forks(board, move) and any(board.generate_castling_moves()) and board.king(board.turn) in (chess.E1, chess.E8):
                sq = chess.square_name(move.to_square)
                setback += (f" Going for the fork on {sq} instead of castling left the king in the centre." if en else
                            f" Pak místo rošády přišla vidlička na {sq} a král zůstal ve středu.")
        if not weak and len(own) >= 4:
            setback = ("Stockfish found no significant mistakes in those moves." if en else
                       "Stockfish v těchto tazích nenašel výraznou chybu.")
        early = _early_loss(analysis, weak, worst, mine, en) if turn is None and worst and len(weak) > 1 else None
        options = []
        for i, fact in highlights or [(0, "")]:
            examples = [(i, fact), (key["ply"] if key else len(moves), setback)]
            if early:
                examples.append(early)
            paragraph = " ".join(filter(None, [grade, *(text for _, text in sorted(examples))]))
            if paragraph:
                options.append(paragraph)
        if options:
            parts[color] = options
    parts["end"] = [_finish(game["result"], human, analysis, en)]
    tips = []
    if game["result"].get("reason") == "resign" and game["result"].get("winner") != human and abs(ep(analysis["positions"][-1]["eval"], human) - .5) < .03:
        tips.append("Before resigning, check your forcing moves, especially checks and captures." if en else
                    "Než se vzdáš, projdi si vlastní šachy a braní. Najdeš ještě protiútok?")
    if ("accept", BLACKBURNE) in patterns.values():
        tips.append("Before taking a free pawn, look for a counterattack near your own king." if en else
                    "Než vezmeš nabízeného pěšce, hledej protiútok u vlastního krále.")
    last = chess.Board(analysis["positions"][-1]["fen"])
    if last.is_checkmate() and _pinned_defence(last, en):
        tips.append("Check whether a defender is pinned before counting on it." if en else
                    "U každého obránce si ověř, jestli není ve vazbě.")
    if game["result"].get("reason") == "timeout":
        tips.append("Keep a reserve on the clock. An advantage on the board is not enough if time runs out." if en else
                    "Nech si rezervu na hodinách. Převaha na desce nestačí, když dojde čas.")
    if len(tips) < 2:
        worst = max((m for m in moves if m["color"] == human and m["cls"] in BAD), key=lambda m: m["loss"], default=None)
        if worst:
            tips.append(lesson(analysis, worst["ply"], lang).habit)
    if not tips:
        tips.append(lesson(analysis, moves[-1]["ply"], lang).habit)
    parts["plan"] = [("Next time: " if en else "Pro příště: ") + " ".join(tips[:2])]
    return parts
