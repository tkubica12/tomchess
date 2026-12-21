"""Beginner lessons. Each selectable card binds a verified observation to a transferable habit.

Only the game and a legal engine reply can supply concrete events. Advice is phrased as a
question or a plan, not a prediction. The model chooses between complete, compatible readings.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from ..analysis import motifs, openings
from ..analysis.classify import BAD, BOOK_MAX_PLY, MISTAKE, ep, mate_for, white_ep
from ..analysis.opening_names import localize
from . import claims as C
from .notation import to_czech


@dataclass(frozen=True)
class Lesson:
    point: str
    habit: str
    alternative: str = ""

    def readings(self) -> list[str]:
        return [self.point + "\n\n" + tip for tip in (self.habit, self.alternative) if tip]


def important(analysis: dict) -> list[int]:
    """Both sides, independent of the three practice cards. Prioritise costly mistakes on long games."""
    selected = []
    for m in analysis["moves"]:
        if m["forced"]:
            continue
        i = m["ply"]
        if m["cls"] in ("brilliant", "great", "miss", "mistake", "blunder") or m["missedMate"]:
            priority = 0
        elif m["cls"] == "book":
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
    if analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        return None
    for pos in reversed(analysis["positions"][1:min(ply + 2, BOOK_MAX_PLY + 1)]):
        opening = openings.name_of(chess.Board(pos["fen"]))
        if opening:
            return localize(opening.name, lang)
    return None


def _piece(piece: int, en: bool, obj: bool = False) -> str:
    return C.EN[piece] if en else C.CS[piece][int(obj)]


def _target(board: chess.Board, square: int, en: bool, obj: bool = True) -> str:
    piece = _piece(board.piece_type_at(square), en, obj)
    return f"the {piece} on {chess.square_name(square)}" if en else f"{piece} na {chess.square_name(square)}"


def _attacks(board: chess.Board, square: int) -> list[int]:
    enemy = not board.color_at(square)
    return sorted((s for s in board.attacks(square) if board.color_at(s) == enemy),
                  key=lambda s: (board.piece_type_at(s) == chess.KING, motifs.VALUES[board.piece_type_at(s)]),
                  reverse=True)


def _opening(board: chess.Board, move: chess.Move, after: chess.Board, name: str | None, en: bool) -> Lesson:
    """Teach the position reached, never the last name or a future variation from the game."""
    start = f"{name}. " if name else ""
    side = ("White" if board.turn else "Black") if en else ("Bílý" if board.turn else "Černý")
    piece = board.piece_type_at(move.from_square)
    sq = move.to_square
    target = _attacks(after, sq)
    if board.is_castling(move):
        return _castle(start, en)
    if piece == chess.PAWN and sq in (chess.E4, chess.E5, chess.D4, chess.D5) and not board.is_capture(move):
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
                              "Before bringing out the queen, check whether a minor piece can do the same job." if en else
                              "Než vyrazíš dámou, zkus najít jezdce nebo střelce, který zvládne totéž.")
        support = chess.D1 if board.turn else chess.D8
        if (after.piece_at(support) == chess.Piece(chess.QUEEN, board.turn)
                and support in after.attackers(board.turn, sq)):
            return Lesson(start + (f"{side} claims space in the centre with a pawn the queen already defends. Relying on the queen for cover can tie her down." if en else
                                   f"{side} zabírá střed pěšcem, kterého už kryje dáma. Kdyby ho ale musela hlídat sama, nemohla by se tak snadno zapojit jinde."),
                          "Which other piece could take over the queen's defensive job?" if en else
                          "Která další figura by mohla převzít obranu pěšce od dámy?")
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
                      "Is a recapture possible? Whose pieces would get more room?" if en else
                      "Dá se dobrat? Čí figury by pak dostaly víc prostoru?")
    if piece in (chess.KNIGHT, chess.BISHOP):
        actor = _piece(piece, en)
        weak = chess.F7 if board.turn else chess.F2
        if (weak in target and after.piece_type_at(weak) == chess.PAWN
                and after.attackers(not board.turn, weak) == after.pieces(chess.KING, not board.turn)):
            return Lesson(start + (f"The {actor} targets {chess.square_name(weak)}, a pawn only the king guards. Taking it too soon can cost a whole piece for a pawn." if en else
                                   f"{actor.capitalize()} míří na pěšce na {chess.square_name(weak)}. Kryje ho jen král. Při ukvapeném braní ale můžeš dát za pěšce celou figuru."),
                          "Find a second attacker. Can the king still take back safely?" if en else
                          "Zkus najít druhého útočníka. Mohl by pak král ještě bezpečně dobrat?",
                          "Count attackers and defenders again after each move. Castling can change who guards the pawn." if en else
                          "Po každém tahu znovu spočítej útočníky a obránce. Rošáda může krytí pěšce změnit.")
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


def _danger(after: chess.Board, reply: chess.Move, played: bool, en: bool) -> Lesson | None:
    """State exactly what the *first* engine reply does, and whether it actually happened."""
    side = ("White" if after.turn else "Black") if en else ("Bílý" if after.turn else "Černý")
    lead = (f"In the game {side} " if played else f"One possible reply: {side} ") if en else (
        f"V partii {side.lower()} " if played else f"Jedna možná odpověď: {side.lower()} ")
    targets = motifs.forks(after, reply)
    b = after.copy(stack=False)
    b.push(reply)
    if b.is_checkmate():
        return Lesson(lead + ("delivers checkmate. There is no legal way to stop the check." if en else
                              "dává mat. Z šachu už nevede žádná legální cesta."),
                      "Before you move, look at every enemy check. Can the king escape, block or capture?" if en else
                      "Než táhneš, projdi všechny soupeřovy šachy. Může král uhnout, dá se šach zakrýt nebo útočník vzít?")
    if targets:
        a, c = (_target(b, s, en) for s in targets[:2])
        return Lesson(lead + (f"attacks {a} and {c} with one piece. Saving both can be hard." if en else
                              f"napadá jedinou figurou {a} i {c}. Při takové vidličce je těžké zachránit obojí."),
                      "Look for a square from which one enemy piece could attack two targets." if en else
                      "Hledej pole, odkud by jedna soupeřova figura dosáhla na dva cíle najednou.")
    if after.is_capture(reply):
        square = C.capture_square(after, reply)
        target = _target(after, square, en)
        defended = bool(after.attackers(not after.turn, square))
        recapture = any(m.to_square == reply.to_square and b.is_capture(m) for m in b.legal_moves)
        targets = [s for s in _attacks(b, reply.to_square) if b.piece_type_at(s) != chess.PAWN]
        if targets and not recapture:
            victim = _target(b, targets[0], en)
            return Lesson(lead + (f"takes {target} and attacks {victim}. The capturing piece cannot be taken back immediately." if en else
                                  f"bere {target} a zároveň napadá {victim}. Útočníka nejde hned vzít."),
                          "Before starting an attack, check which of your own pieces a counterattack could hit." if en else
                          "Než zaútočíš, podívej se i na svou polovinu desky. Co ti může soupeř napadnout protiútokem?",
                          "After a capture, look beyond the first target. What else can the attacker reach?" if en else
                          "Po braní se podívej i za první cíl. Kam ještě útočník dosáhne?")
        if not defended and not after.is_en_passant(reply):
            why = "Nothing guards that piece." if en else "Na tomto poli chybí obránce."
        elif not recapture:
            why = "There is no legal recapture on that square." if en else "Na stejném poli se nedá hned dobrat."
        else:
            why = "A recapture is possible, so count the whole exchange." if en else "Dá se dobrat, proto záleží na celé výměně."
        return Lesson(lead + (f"takes {target}. " if en else f"bere {target}. ") + why,
                      "Before you let a piece go, ask who can take back and what will be left." if en else
                      "Než něco nabídneš k výměně, zkus si říct, kdo dobere a co pak na desce zbude.",
                      "After moving a defender, check what it has left behind." if en else
                      "Když odcházíš s obráncem, zkontroluj, co za sebou nechává bez ochrany.")
    attacked = [s for s in _attacks(b, reply.to_square) if b.piece_type_at(s) != chess.PAWN]
    if attacked:
        victim = _target(b, attacked[0], en)
        attacker = _piece(b.piece_type_at(reply.to_square), en, True)
        return Lesson(lead + (f"moves a {attacker} to {chess.square_name(reply.to_square)} and attacks {victim}." if en else
                              f"staví {attacker} na {chess.square_name(reply.to_square)} a napadá {victim}."),
                      "Can your opponent attack a piece while improving their own position? Check its escape squares first." if en else
                      "Může soupeř vylepšit svoji pozici a přitom něco napadnout? Předem si najdi ústupové pole.",
                      "Before developing a piece, look for pawn pushes that would drive it away." if en and b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Než vyvineš figuru, zkontroluj, jestli ji soupeř nemůže zahnat pěšcem." if b.piece_type_at(reply.to_square) == chess.PAWN else
                      "Can you protect the target and make a threat of your own?" if en else
                      "Můžeš napadenou figuru krýt a zároveň sám něco pohrozit?")
    return None


def lesson(analysis: dict, ply: int, lang: str) -> Lesson:
    m = analysis["moves"][ply]
    pos, following = analysis["positions"][ply:ply + 2]
    board = chess.Board(pos["fen"])
    move = board.parse_uci(m["uci"])
    after = board.copy(stack=False)
    after.push(move)
    en = lang == "en"
    color = board.turn
    side = ("White" if color else "Black") if en else ("Bílý" if color else "Černý")
    piece = after.piece_type_at(move.to_square)
    actor = _piece(piece, en)
    if after.is_checkmate():
        return Lesson(f"{side} gives checkmate. The king cannot escape, and the check cannot be blocked or the attacker taken." if en else
                      f"{side} dává mat. Král nemá kam uhnout, šach nejde zakrýt a útočníka nejde vzít.",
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
    if m["cls"] == "book":
        return _opening(board, move, after, _name_at(analysis, ply, lang), en)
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
            elif board.is_capture(best):
                target = _target(board, C.capture_square(board, best), en)
                contrast = f" A stronger option was {san}, taking {target}." if en else f" Lepší bylo {san}, tedy vzít {target}."
            elif hits and "missed_fork" not in m["reasons"]:
                target = _target(b, hits[0], en)
                contrast = f" The stronger {san} would attack {target}." if en else f" Lepší bylo zahrát {san} a napadnout {target}."
                if len(better["moves"]) > 1:
                    response = b.parse_uci(better["moves"][1])
                    if response.from_square == hits[0] and not b.is_capture(response):
                        contrast += (" In that line the opponent spends a turn moving it away." if en else
                                     " V této variantě pak soupeř věnuje tah ústupu.")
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
                a, b = [_target(board, s, en) for s in targets[:2]]
                return Lesson((f"Instead, {side} could have attacked both {a} and {b} with one move." if en else
                               f"Místo toho mohl {side.lower()} jediným tahem napadnout {a} i {b}.") + contrast,
                              "Look at pairs of valuable targets. Can a knight or pawn attack both at once?" if en else
                              "Všímej si dvojic cenných cílů. Může je jezdec nebo pěšec napadnout najednou?")
        if following.get("lines") and following["lines"][0]["pv"]:
            first = following["lines"][0]["pv"][0]
            reply = after.parse_uci(first)
            actual = first == (following.get("played") or {}).get("uci")
            danger = _danger(after, reply, actual, en)
            if danger:
                lure = motifs.forks(board, move)
                point = danger.point + contrast
                if lure and after.is_capture(reply):
                    a, b = [_target(after, s, en) for s in lure[:2]]
                    if C.capture_square(after, reply) == move.to_square:
                        taker = _piece(after.piece_type_at(reply.from_square), en)
                        origin = chess.square_name(reply.from_square)
                        if en:
                            answer = f"In the game the {taker} from {origin} took" if actual else f"But the {taker} from {origin} could take"
                            point = f"The fork targets {a} and {b}. {answer} the attacker, ending both threats."
                        else:
                            answer = f"V partii ale {taker} z {origin} bere" if actual else f"Jenže {taker} z {origin} může vzít"
                            point = f"Vidlička míří na {a} i {b}. {answer} přímo útočníka a tím obě hrozby ruší."
                        point += contrast
                        return Lesson(point,
                                      "Before playing a fork, check if the attacking piece can survive one reply." if en else
                                      "Než zahraješ vidličku, ověř si, jestli tvůj útočník přežije první odpověď.",
                                      "If the attacker is taken, what is left of the double threat?" if en else
                                      "Co z dvojí hrozby zbude, když soupeř vezme útočníka?")
                    point = (f"The fork attacks {a} and {b}, but it doesn't guarantee a gain. " if en else
                             f"Vidlička napadá {a} i {b}, ale sama o sobě zisk nezaručí. ") + point
                    return Lesson(point, "Before counting a fork as a win, ask if the other player can ignore it and threaten more." if en else
                                  "Než si započítáš zisk z vidličky, zeptej se: může ji soupeř ignorovat a pohrozit něčím horším?",
                                  danger.habit)
                if (best and not board.is_capture(best) and hits and after.is_capture(reply)
                        and motifs.VALUES[b.piece_type_at(hits[0])] > motifs.VALUES[after.piece_type_at(C.capture_square(after, reply))]):
                    return Lesson(point, "Before trading, look for a way to attack a more valuable piece. Would the opponent have to move it first?" if en else
                                  "Než začneš měnit, hledej útok na cennější figuru. Musel by s ní soupeř nejdřív uhnout?", danger.habit)
                return Lesson(point, danger.habit, danger.alternative)
        if best and hits:
            return Lesson((f"{side} missed a chance to put the other side under pressure." if en else
                           f"{side} mohl druhou stranu dostat pod tlak.") + contrast,
                          "Compare two candidate moves. Which one makes the opponent deal with a threat?" if en else
                          "Porovnej dvě možnosti. Která z nich nutí druhou stranu řešit hrozbu?")
        return Lesson((f"The engine's assessment got worse for {side}. It does not point to a single clear tactical reason." if en else
                       f"Podle enginu si {side.lower()} pohoršil. Jednoznačný taktický důvod tu nevidím.") + contrast,
                      "Replay both choices for one reply. Which one leaves fewer pieces needing protection?" if en else
                      "Přehraj si obě možnosti o jednu odpověď dál. Kde ti zbývá méně figur, které musíš bránit?")
    if m["cls"] == "brilliant" and m["materialChange"]["played"] < 0:
        return Lesson(f"In the engine line {side} gives up material but keeps a playable position. Piece activity and king safety can outweigh the count." if en else
                      f"Ve variantě enginu {side.lower()} odevzdává materiál, přesto má dál hratelnou pozici. Aktivita figur a bezpečí krále mohou být důležitější než počet bodů.",
                      "After a sacrifice, look for the opponent's strongest defence. What will you still have if the attack stalls?" if en else
                      "Po oběti hledej nejlepší obranu soupeře. Co ti zůstane, když se útok zastaví?",
                      "Play out the exchange on the board. Who has time to bring another piece into the attack?" if en else
                      "Přehraj si výměnu na desce. Kdo má čas přivést do útoku další figuru?")
    if board.is_castling(move):
        return _castle("", en)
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
        return Lesson((f"The {actor} attacks both {a} and {b}. One move creates two problems." if en else
                       f"{actor.capitalize()} napadá {a} i {b}. Jedním tahem tak vznikají dvě hrozby."),
                      "Look for a square that reaches two targets, then check whether the attacker can be taken." if en else
                      "Hledej pole, odkud dosáhneš na dva cíle. Pak ještě ověř, jestli soupeř nemůže útočníka vzít.",
                      "If one target moves away, can the other be saved at the same time?" if en else
                      "Když jeden cíl uhne, může tím zároveň zachránit i druhý?")
    if after.is_check():
        if board.is_capture(move):
            target = _target(board, C.capture_square(board, move), en)
            return Lesson(f"{side} takes {target} with check. Before striking back elsewhere, the other side must deal with the check." if en else
                          f"{side} bere {target} se šachem. Než soupeř zaútočí jinde, musí vyřešit šach.",
                          "When you can capture with check, ask whether the reply can also take your attacker." if en else
                          "Když můžeš něco vzít se šachem, ověř si, jestli soupeř neodvrátí šach právě braním tvé figury.")
        attackers = [_piece(after.piece_type_at(s), en) for s in after.checkers()]
        who = (" and " if en else " a ").join(attackers)
        return Lesson((f"The {who} gives check." if en and len(attackers) == 1 else "This is a double check." if en else
                       f"{who.capitalize()} dává šach." if len(attackers) == 1 else "Tohle je dvojitý šach.") +
                      (" The other side must deal with the king's safety first." if en else " Soupeř se nejdřív musí postarat o krále."),
                      "Picture the king after the reply. Will it be more exposed, or did the check help it escape?" if en else
                      "Představ si krále po odpovědi. Bude víc na ráně, nebo mu šach naopak pomůže utéct?",
                      "Compare the ways out of check: can the king move, can the attack be blocked, or can the attacker be taken?" if en else
                      "Porovnej možnosti obrany. Může král uhnout, dá se šach zakrýt nebo jde útočníka vzít?")
    if board.is_capture(move):
        victim = _target(board, C.capture_square(board, move), en)
        can = any(mv.to_square == move.to_square and after.is_capture(mv) for mv in after.legal_moves)
        if targets and not can:
            target = _target(after, targets[0], en)
            return Lesson(f"{side} takes {victim} and attacks {target}. The other side cannot take back immediately." if en else
                          f"{side} bere {victim} a zároveň napadá {target}. Soupeř nemůže hned dobrat.",
                          "When comparing captures, picture where each piece will land. What will it attack next?" if en else
                          "Když máš na výběr z více braní, představ si cílová pole. Co z nich ještě napadneš?",
                          "Before retreating, look for a capture that makes the opponent defend instead." if en else
                          "Než ustoupíš, zkus najít braní, po kterém se bude muset bránit soupeř.")
        reply = ("The other side can take back straight away." if can else "There is no immediate recapture on that square.") if en else (
            "Druhá strana může hned dobrat." if can else "Na stejném poli se nedá hned dobrat.")
        return Lesson((f"{side} takes {victim}. " if en else f"{side} bere {victim}. ") + reply,
                      "Count the whole trade, not just the first capture. Which pieces are left at the end?" if en else
                      "Počítej celou výměnu, ne jen první braní. Které figury zůstanou na konci?",
                      "Before taking back automatically, check for a stronger check of your own." if en else
                      "Než automaticky dobereš, podívej se, jestli nemáš silnější šach.")
    if targets:
        victim = _target(after, targets[0], en)
        return Lesson(f"The {actor} attacks {victim}. The defender may need to spend a move dealing with it." if en else
                      f"{actor.capitalize()} napadá {victim}. Obrana tak může stát druhou stranu čas.",
                      "Can you attack something while improving the position of your least active piece?" if en else
                      "Zkus při útoku zároveň vylepšit postavení své nejméně aktivní figury.",
                      "If the target moves, which squares will it stop protecting?" if en else
                      "Když napadená figura ustoupí, která pole přestane krýt?")
    defended = [s for s in after.attacks(move.to_square) if after.color_at(s) == color
                and s not in board.attacks(move.from_square) and after.is_attacked_by(not color, s)]
    if defended:
        target = _target(after, defended[0], en)
        return Lesson(f"The {actor} now guards {target}. That piece is under attack, so the extra defender matters." if en else
                      f"{actor.capitalize()} nově kryje {target}. Na tomto poli už působí i soupeř, takže obránce má konkrétní úkol.",
                      "When you're attacked, compare retreating with bringing in a defender." if en else
                      "Když tě soupeř napadne, porovnej ústup s možností přivést dalšího obránce.")
    if m["phase"] == "opening":
        return _opening(board, move, after, None, en)
    if piece == chess.PAWN and chess.square_name(move.to_square) in C.structure(after, color)["passed"]:
        return Lesson("This pawn has no enemy pawns ahead on its file or either neighbouring file. A piece may have to stop it." if en else
                      "Tomuto pěšci už nestojí v cestě soupeřův pěšec ani na sousedních sloupcích. Zastavit ho proto může být úkol pro figuru.",
                      "Before pushing a passed pawn, check whether your king can escort it." if en else
                      "Než rozběhneš volného pěšce, zkontroluj, jestli ho tvůj král dokáže doprovodit.")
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


def _turn(analysis: dict, en: bool) -> str:
    """Only call a substantial change a turning point if the new edge survives to the last board."""
    scores = [white_ep(p["eval"]) for p in analysis["positions"]]
    for i in range(len(scores) - 2, 0, -1):
        before, after = scores[i-1:i+1]
        if abs(after - before) < 0.15 or (not 0.35 <= before <= 0.65 and (after - .5) * (before - .5) >= 0):
            continue
        if after >= .7 and min(scores[i:]) >= .6:
            side = "White" if en else "bílý"
        elif after <= .3 and max(scores[i:]) <= .4:
            side = "Black" if en else "černý"
        else:
            continue
        board = chess.Board(analysis["positions"][i-1]["fen"])
        played = C.label(board, board.parse_uci(analysis["moves"][i-1]["uci"]))
        return (f"The turning point was {C.english_text(played)}. From then on the engine consistently favoured {side}." if en else
                f"Zlom přišel po {played}. Od té chvíle stál podle enginu až do konce lépe {side}.")
    return ""


def _setback(analysis: dict, m: dict, lang: str) -> str:
    """In the story, connect a decision with its consequence instead of replaying the entire move card."""
    en = lang == "en"
    i = m["ply"]
    pos, following = analysis["positions"][i:i+2]
    board = chess.Board(pos["fen"])
    number = board.fullmove_number
    move = board.parse_uci(m["uci"])
    after = chess.Board(following["fen"])
    lead = f"On move {number}, " if en else f"V {number}. tahu "
    if m["missedMate"]:
        return lead + ("a forced mate slipped away." if en else "zůstala nevyužitá možnost vynutit mat.")
    if "allowed_mate" in m["reasons"]:
        return lead + ("the other side got a forced mate." if en else "dostala druhá strana možnost vynutit mat.")
    if following["lines"] and following["lines"][0]["pv"]:
        reply = after.parse_uci(following["lines"][0]["pv"][0])
        played = reply.uci() == (following.get("played") or {}).get("uci")
        if motifs.forks(board, move) and after.is_capture(reply):
            if C.capture_square(after, reply) == move.to_square:
                if played:
                    return lead + ("the double attack came to nothing: the attacker was taken immediately." if en else
                                   "dvojí útok nevyšel, protože útočník hned padl.")
                return lead + ("the double attack could be stopped by taking the attacker." if en else
                               "šlo dvojí útok zastavit prostým braním útočníka.")
            if played:
                target = _target(after, C.capture_square(after, reply), en)
                side = ("White" if after.turn else "Black") if en else ("bílý" if after.turn else "černý")
                return lead + (f"{side} answered the fork by taking {target}." if en else
                               f"odpověděl {side} na vidličku tím, že vzal {target}.")
    note = lesson(analysis, i, lang).point
    return (f"The difficulty came on move {number}. " if en else f"Potíže přišly v {number}. tahu. ") + note


def overview(game: dict, analysis: dict, lang: str) -> dict[str, list[str]]:
    """Select evidence about each player independently; never infer the result from an evaluation."""
    en = lang == "en"
    human = game["humanColor"]
    moves = analysis["moves"]
    parts = {}
    if not moves:
        return {"end": [_ending(game["result"], human, en)]}
    opening = analysis.get("opening")
    if opening and opening.get("ply"):
        at = opening["ply"] - 1
        name = localize(opening["name"], lang)
        # Only use a textbook lesson if that position really occurred during the book sequence.
        start = next((m for m in reversed(moves[:at+1]) if m["cls"] == "book" and _name_at(analysis, m["ply"], lang)), None)
        parts["start"] = [lesson(analysis, start["ply"], lang).point if start else
                          f"The game opened with the {name}." if en else f"Zahájení: {name}."]
    elif analysis["positions"][0]["fen"] != chess.STARTING_FEN:
        parts["start"] = ["You started from a set position." if en else "Začínal jsi z rozehrané pozice."]
    else:
        b = chess.Board()
        move = b.parse_uci(moves[0]["uci"])
        parts["start"] = [f"White opened with {b.san(move)}." if en else f"Bílý začal tahem {to_czech(b.san(move))}."]
    for color in (human, "black" if human == "white" else "white"):
        mine = color == human
        own = [m for m in moves if m["color"] == color and not m["forced"]]
        if not own:
            continue
        good = [m for m in own if m["cls"] in ("great", "brilliant", "best", "excellent", "book")]
        weak = [m for m in own if m["cls"] in BAD]
        subject = ("You" if mine else "Your opponent") if en else ("Ty" if mine else "Soupeř")
        if not weak:
            grade = (f"{subject} made no significant mistakes." if en else
                     "Tvoje hra se obešla bez výraznější chyby." if mine else "Soupeř se vyhnul výraznějším chybám.")
        elif any(m["cls"] == "blunder" for m in weak):
            grade = ("A serious mistake cost you dearly." if mine else "Your opponent made a serious mistake.") if en else (
                "Doplatil jsi na hrubou chybu." if mine else "Soupeř se dopustil hrubé chyby.")
        elif len(weak) == 1:
            grade = (f"{subject} had one weaker moment." if en else
                     "Zaváhal jsi jen jednou." if mine else "Soupeř zaváhal jen jednou.")
        elif len(weak) * 3 >= len(own):
            grade = (f"{subject} often gave ground." if en else
                     "Často sis zhoršil pozici." if mine else "Soupeř si často zhoršoval pozici.")
        else:
            grade = (f"{subject} mostly kept the position on track." if en else
                     "Většinou ses vyhnul chybám." if mine else "Soupeř se většinou vyhnul chybám.")
        highlights = []
        # A reply already described in the other player's setback would tell the same story twice.
        other_weak = [m for m in moves if m["color"] != color and m["cls"] in BAD]
        response = max(other_weak, key=lambda m: m["loss"])["ply"] + 1 if other_weak else None
        for m in sorted(good, key=lambda x: (x["cls"] not in ("great", "brilliant"), x["cls"] == "book",
                                             not x["chances"], -x["accuracy"])):
            if m["san"].endswith("#") or m["ply"] == response:
                continue
            number = chess.Board(analysis["positions"][m["ply"]]["fen"]).fullmove_number
            reason = lesson(analysis, m["ply"], lang).point
            if "engine" in reason or "enginu" in reason or reason == parts["start"][0]:
                continue
            if m["cls"] == "book":
                reason = reason.removeprefix(f"{_name_at(analysis, m['ply'], lang)}. ")
            fact = reason.partition(". ")[0].rstrip(".")
            if not fact.startswith(("White ", "Black ")):
                fact = fact[:1].lower() + fact[1:]
            highlights.append((m["ply"], f"A strength on move {number}: {fact}." if en else f"Povedl se {number}. tah: {fact}."))
            if len(highlights) == 2:
                break
        worst = max(weak, key=lambda m: m["loss"], default=None)
        setback = _setback(analysis, worst, lang) if worst else ""
        parts[color] = []
        for i, highlight in highlights or [(0, "")]:
            examples = [setback, highlight] if worst and worst["ply"] < i else [highlight, setback]
            parts[color].append(" ".join(filter(None, [grade, *examples])))
    turn = _turn(analysis, en)
    parts["end"] = [" ".join(filter(None, [turn, _ending(game["result"], human, en)]))]
    habits = []
    if game["result"].get("reason") == "timeout" and game["result"].get("winner") != human:
        habits.append("Keep a reserve on the clock. When time gets short, check for immediate threats before comparing plans." if en else
                      "Nech si rezervu na hodinách. V časové tísni nejdřív zkontroluj přímé hrozby a teprve potom porovnávej plány.")
    mine = [m for m in moves if m["color"] == human and not m["forced"]]
    for m in sorted(mine, key=lambda x: (x["loss"], bool(x["chances"]), x["ply"]), reverse=True):
        if habits and m["cls"] not in BAD:
            break
        tip = lesson(analysis, m["ply"], lang).habit
        if tip not in habits:
            habits.append(tip)
        if len(habits) >= 2:
            break
    if habits:
        parts["plan"] = [("Next time: " if en else "Pro příště: ") + tip for tip in habits]
    return parts
