"""Plain-language sentences for verified positional effects (``analysis.insight.Effect``).

Every sentence restates one effect the code measured on the board. A verdict about who profited is only
added when every listed effect favours the same side and Stockfish confirms that side gained.
"""

from __future__ import annotations

import chess

from ..analysis.insight import Effect
from . import claims as C

# Most instructive first; a card names at most two.
ORDER = ("castling_lost", "shelter", "doubled", "isolated", "bishop_pair", "file", "centre", "development", "tempo")
STRUCTURAL = {"castling_lost", "shelter", "doubled", "isolated", "bishop_pair", "file", "centre"}
# Expected-score gain over the whole exchange (3 percentage points) before a trade is called favourable.
VERDICT_GAIN = 0.03


def _file(f: int) -> str:
    return chess.FILE_NAMES[f]


def _target(effect: Effect, good: bool, en: bool) -> str:
    """The enemy piece a rook on a file aims at, owned by the side that does not profit."""
    if len(effect.squares) < 2 or effect.piece is None:
        return ""
    square = chess.square_name(effect.squares[1])
    if en:
        return f"{'your opponent’s' if good else 'your'} {C.EN[effect.piece]} on {square}"
    male = C.CS[effect.piece][4] == "m"
    owner = ("soupeřova" if male else "soupeřovu") if good else ("tvého" if male else "tvou")
    return f"{owner} {C.CS[effect.piece][1]} na {square}"


def sentence(effect: Effect, human: chess.Color, en: bool, *, actual: bool | None = None) -> str:
    """One effect in words. ``actual=False`` words an effect of a line that was not played (would/by)."""
    good = effect.side == human
    would = actual is False
    files = ", ".join(_file(f) for f in effect.files)
    many = len(effect.files) > 1
    if effect.kind == "doubled":
        if en:
            who = "Your opponent" if good else "You"
            verb = "would be" if would else ("is" if good else "are")
            return f"{who} {verb} left with doubled pawns on the {files}-file{'s' if many else ''}."
        who = "Soupeři" if good else "Tobě"
        return f"{who} {'by zůstali' if would else 'zůstali'} zdvojení pěšci na sloupci {files}."
    if effect.kind == "isolated":
        if en:
            who = "Your opponent’s" if good else "Your"
            if would:
                return (f"{who} pawn on the {files}-file would be isolated: no friendly pawn could protect it." if not many else
                        f"{who} pawns on the {files}-files would be isolated: no friendly pawn could protect them.")
            return (f"{who} pawn on the {files}-file is now isolated: no friendly pawn can protect it." if not many else
                    f"{who} pawns on the {files}-files are now isolated: no friendly pawn can protect them.")
        who = "Soupeřův" if good else "Tvůj"
        many_who = "Soupeřovi" if good else "Tvoji"
        if would:
            return (f"{who} pěšec na sloupci {files} by byl izolovaný, žádný vlastní pěšec by ho nemohl krýt." if not many else
                    f"{many_who} pěšci na sloupcích {files} by byli izolovaní, žádný vlastní pěšec by je nemohl krýt.")
        return (f"{who} pěšec na sloupci {files} je teď izolovaný, žádný vlastní pěšec ho nemůže krýt." if not many else
                f"{many_who} pěšci na sloupcích {files} jsou teď izolovaní, žádný vlastní pěšec je nemůže krýt.")
    if effect.kind == "bishop_pair":
        if en:
            if would:
                return ("You would keep the pair of bishops; your opponent would no longer have it." if good else
                        "Your opponent would keep the pair of bishops; you would no longer have it.")
            return ("You keep the pair of bishops; your opponent no longer has it." if good else
                    "Your opponent keeps the pair of bishops; you no longer have it.")
        if would:
            return "Ty bys měl dvojici střelců, soupeř už ne." if good else "Soupeř by měl dvojici střelců, ty už ne."
        return "Ty máš teď dvojici střelců, soupeř už ne." if good else "Soupeř má teď dvojici střelců, ty už ne."
    if effect.kind == "shelter":
        if en:
            who = "Your opponent’s king" if good else "Your king"
            return f"{who} {'would have' if would else 'has'} fewer pawns in front of it."
        who = "soupeřovým králem" if good else "tvým králem"
        return (f"Před {who} by ubyli pěšci, kteří ho chrání." if would else
                f"Před {who} ubyli pěšci, kteří ho chránili.")
    if effect.kind == "castling_lost":
        if en:
            who = "Your opponent" if good else "You"
            return f"{who} {'could' if would else 'can'} no longer castle."
        if would:
            return "Soupeř by už nemohl udělat rošádu." if good else "Už bys nemohl udělat rošádu."
        return "Soupeř už nemůže udělat rošádu." if good else "Už nemůžeš udělat rošádu."
    if effect.kind == "file":
        rook = chess.square_name(effect.squares[0])
        target = _target(effect, good, en)
        semi = effect.state == "semi"
        if en:
            owner = "Your" if good else "Your opponent’s"
            kind = f"the half-open {files}-file" if semi else f"the open {files}-file"
            if would:
                text = f"{owner} rook on {rook} would {'have' if semi else 'stand on'} {kind}"
                return text + (f" and would aim down it at {target}." if target else ".")
            text = f"{owner} rook on {rook} now {'has' if semi else 'stands on'} {kind}"
            return text + (f" and aims down it at {target}." if target else ".")
        owner = "Tvoje" if good else "Soupeřova"
        if semi:
            text = (f"{owner} věž na {rook} by měla polootevřený sloupec {files}" if would else
                    f"{owner} věž na {rook} má teď polootevřený sloupec {files}")
        else:
            text = (f"{owner} věž na {rook} by stála na otevřeném sloupci {files}" if would else
                    f"{owner} věž na {rook} teď stojí na otevřeném sloupci {files}")
        if not target:
            return text + "."
        return text + (f" a mířila by po něm až na {target}." if would else f" a míří po něm až na {target}.")
    if effect.kind == "centre":
        squares = ", ".join(chess.square_name(s) for s in effect.squares)
        if en:
            who = "You" if good else "Your opponent"
            verb = "would have" if would else ("now have" if good else "now has")
            return f"{who} {verb} more pawns in the centre ({squares})."
        if would:
            return f"{'Ty bys měl' if good else 'Soupeř by měl'} víc pěšců ve středu ({squares})."
        return f"{'Ty máš' if good else 'Soupeř má'} teď víc pěšců ve středu ({squares})."
    if effect.kind == "development":
        if en:
            verb = "would help" if would else "helped"
            return (f"That {verb} your development compared with your opponent’s." if good else
                    f"That {verb} your opponent’s development compared with yours.")
        if would:
            return ("Ve vývinu figur by sis tím vůči soupeři polepšil." if good else
                    "Ve vývinu figur by si tím vůči tobě polepšil soupeř.")
        return ("Ve vývinu figur sis tím vůči soupeři polepšil." if good else
                "Ve vývinu figur si tím vůči tobě polepšil soupeř.")
    if effect.kind == "tempo":
        if effect.squares:
            return ""  # an attacked piece alone does not show who wins the tempo
        if en:
            if would:
                return ("Your opponent would have to deal with a check first, so you would gain a tempo." if good else
                        "You would have to deal with a check first, so your opponent would gain a tempo.")
            return ("Your opponent must deal with a check first, so you gain a tempo." if good else
                    "You must deal with a check first, so your opponent gains a tempo.")
        if would:
            return ("Soupeř by musel nejdřív řešit šach, takže bys získal tempo." if good else
                    "Nejdřív bys musel řešit šach, takže by tempo získal soupeř.")
        return ("Soupeř musí nejdřív řešit šach, takže získáváš tempo." if good else
                "Nejdřív musíš řešit šach, takže tempo získává soupeř.")
    return ""


def describe(effects: list[Effect], human: chess.Color, en: bool, *, engine_gain: float | None = None,
             limit: int = 2, actual: bool | None = None) -> str:
    """Up to ``limit`` effects and, if they all favour one side, who profited.

    ``engine_gain`` is the change of the winning chances of the side that profits, when known. A verdict
    needs a structural effect and Stockfish's agreement: the side's chances must have grown over the exchange.
    ``actual=False`` marks the effects of a line that was not played, worded as would/by.
    """
    ranked = sorted((e for e in effects if e.kind in ORDER and sentence(e, human, en, actual=actual)),
                    key=lambda e: ORDER.index(e.kind))
    chosen = ranked[:limit]
    if not chosen:
        return ""
    text = " ".join(sentence(e, human, en, actual=actual) for e in chosen)
    sides = {e.side for e in ranked}
    if (len(sides) == 1 and any(e.kind in STRUCTURAL for e in ranked)
            and engine_gain is not None and engine_gain >= VERDICT_GAIN):
        good = next(iter(sides)) == human
        if actual is False:
            text += (" So the trade would favour you." if good else " So the trade would favour your opponent.") if en else (
                " Výměna by tedy prospěla tobě." if good else " Výměna by tedy prospěla soupeři.")
        else:
            text += (" So the trade favoured you." if good else " So the trade favoured your opponent.") if en else (
                " Výměna tedy prospěla tobě." if good else " Výměna tedy prospěla soupeři.")
    return text
