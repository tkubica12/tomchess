"""Plain-language sentences for verified positional effects (``analysis.insight.Effect``).

Every sentence restates one effect the code measured on the board. A verdict about who profited is only
added when every listed effect favours the same side and Stockfish confirms that side gained.
"""

from __future__ import annotations

import chess

from ..analysis.insight import Effect

# Most instructive first; a card names at most two.
ORDER = ("castling_lost", "shelter", "doubled", "isolated", "bishop_pair", "file", "centre", "development", "tempo")
STRUCTURAL = {"castling_lost", "shelter", "doubled", "isolated", "bishop_pair", "file", "centre"}
# Expected-score gain over the whole exchange (3 percentage points) before a trade is called favourable.
VERDICT_GAIN = 0.03


def _file(f: int) -> str:
    return chess.FILE_NAMES[f]


def sentence(effect: Effect, human: chess.Color, en: bool) -> str:
    good = effect.side == human
    files = ", ".join(_file(f) for f in effect.files)
    many = len(effect.files) > 1
    if effect.kind == "doubled":
        if en:
            who = "Your opponent is" if good else "You are"
            return f"{who} left with doubled pawns on the {files}-file{'s' if many else ''}."
        who = "Soupeři" if good else "Tobě"
        return f"{who} zůstali zdvojení pěšci na sloupci {files}."
    if effect.kind == "isolated":
        if en:
            who = "Your opponent’s" if good else "Your"
            return f"{who} pawn on the {files}-file is now isolated: no friendly pawn can protect it." if not many else (
                f"{who} pawns on the {files}-files are now isolated: no friendly pawn can protect them.")
        who = "Soupeřův" if good else "Tvůj"
        return (f"{who} pěšec na sloupci {files} je teď izolovaný, žádný vlastní pěšec ho nemůže krýt." if not many else
                f"{'Soupeřovi' if good else 'Tvoji'} pěšci na sloupcích {files} jsou teď izolovaní, žádný vlastní pěšec je nemůže krýt.")
    if effect.kind == "bishop_pair":
        return ("You keep the pair of bishops; your opponent no longer has it." if good else
                "Your opponent keeps the pair of bishops; you no longer have it.") if en else (
            "Ty máš teď dvojici střelců, soupeř už ne." if good else "Soupeř má teď dvojici střelců, ty už ne.")
    if effect.kind == "shelter":
        return ("Your opponent’s king has fewer pawns in front of it." if good else
                "Your king has fewer pawns in front of it.") if en else (
            "Před soupeřovým králem ubyli pěšci, kteří ho chránili." if good else
            "Před tvým králem ubyli pěšci, kteří ho chránili.")
    if effect.kind == "castling_lost":
        return ("Your opponent can no longer castle." if good else "You can no longer castle.") if en else (
            "Soupeř už nemůže udělat rošádu." if good else "Už nemůžeš udělat rošádu.")
    if effect.kind == "file":
        square = chess.square_name(effect.squares[0])
        return (f"{'Your' if good else 'Your opponent’s'} rook on {square} now stands on the opened {files}-file." if en else
                f"{'Tvoje' if good else 'Soupeřova'} věž na {square} teď stojí na uvolněném sloupci {files}.")
    if effect.kind == "centre":
        squares = ", ".join(chess.square_name(s) for s in effect.squares)
        return (f"{'You' if good else 'Your opponent'} now {'have' if good else 'has'} more pawns in the centre ({squares})." if en else
                f"{'Ty máš' if good else 'Soupeř má'} teď víc pěšců ve středu ({squares}).")
    if effect.kind == "development":
        return ("That helped your development compared with your opponent’s." if good else
                "That helped your opponent’s development compared with yours.") if en else (
            "Ve vývinu figur sis tím vůči soupeři polepšil." if good else
            "Ve vývinu figur si tím vůči tobě polepšil soupeř.")
    if effect.kind == "tempo":
        what = ("a check" if en else "šach") if not effect.squares else ("an attacked piece" if en else "napadenou figuru")
        if en:
            return f"{'Your opponent' if good else 'You'} must deal with {what} first, so {'you gain' if good else 'your opponent gains'} a tempo."
        return (f"Soupeř musí nejdřív řešit {what}, takže získáváš tempo." if good else
                f"Nejdřív musíš řešit {what}, takže tempo získává soupeř.")
    return ""


def describe(effects: list[Effect], human: chess.Color, en: bool, *, engine_gain: float | None = None,
             limit: int = 2) -> str:
    """Up to ``limit`` effects and, if they all favour one side, who profited.

    ``engine_gain`` is the change of the winning chances of the side that profits, when known. A verdict
    needs a structural effect and Stockfish's agreement: the side's chances must have grown over the exchange.
    """
    ranked = sorted((e for e in effects if e.kind in ORDER), key=lambda e: ORDER.index(e.kind))
    chosen = ranked[:limit]
    if not chosen:
        return ""
    text = " ".join(sentence(e, human, en) for e in chosen)
    sides = {e.side for e in ranked}
    if (len(sides) == 1 and any(e.kind in STRUCTURAL for e in ranked)
            and engine_gain is not None and engine_gain >= VERDICT_GAIN):
        good = next(iter(sides)) == human
        text += (" So the trade favoured you." if good else " So the trade favoured your opponent.") if en else (
            " Výměna tedy prospěla tobě." if good else " Výměna tedy prospěla soupeři.")
    return text
