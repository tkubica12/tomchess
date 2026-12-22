"""Czech names for the openings in data/openings.tsv.

The analysis stores the canonical English name from the lichess list; it is translated only when shown
(API responses, the coach's facts), so older analyses and a later English UI need no migration.
Families are translated by hand; variations go through common phrases, then word-order rules
("Najdorf Variation" -> "varianta Najdorf"), and anything unknown keeps its proper name."""

from __future__ import annotations

import re

FAMILIES = {
    "Alekhine Defense": "Aljechinova obrana",
    "Amar Opening": "Amarovo zahájení",
    "Amazon Attack": "Amazonský útok",
    "Amsterdam Attack": "Amsterdamský útok",
    "Anderssen's Opening": "Anderssenovo zahájení",
    "Australian Defense": "Australská obrana",
    "Barnes Defense": "Barnesova obrana",
    "Barnes Opening": "Barnesovo zahájení",
    "Basque Opening": "Baskické zahájení",
    "Benko Gambit": "Benkův gambit",
    "Benko Gambit Accepted": "Přijatý Benkův gambit",
    "Benko Gambit Declined": "Odmítnutý Benkův gambit",
    "Benoni Defense": "Benoni",
    "Bird Opening": "Birdovo zahájení",
    "Bishop's Opening": "Střelcova hra",
    "Blackmar-Diemer Gambit": "Blackmarův-Diemerův gambit",
    "Blackmar-Diemer Gambit Accepted": "Přijatý Blackmarův-Diemerův gambit",
    "Blackmar-Diemer Gambit Declined": "Odmítnutý Blackmarův-Diemerův gambit",
    "Blumenfeld Countergambit": "Blumenfeldův protigambit",
    "Blumenfeld Countergambit Accepted": "Přijatý Blumenfeldův protigambit",
    "Bogo-Indian Defense": "Bogoindická obrana",
    "Bongcloud Attack": "Útok Bongcloud",
    "Borg Defense": "Borgova obrana",
    "Canard Opening": "Zahájení Canard",
    "Caro-Kann Defense": "Caro-Kannova obrana",
    "Carr Defense": "Carrova obrana",
    "Catalan Opening": "Katalánské zahájení",
    "Center Game": "Středová hra",
    "Center Game Accepted": "Přijatá středová hra",
    "Clemenz Opening": "Clemenzovo zahájení",
    "Colle System": "Colleho systém",
    "Creepy Crawly Formation": "Formace Creepy Crawly",
    "Czech Defense": "Česká obrana",
    "Danish Gambit": "Dánský gambit",
    "Danish Gambit Accepted": "Přijatý dánský gambit",
    "Danish Gambit Declined": "Odmítnutý dánský gambit",
    "Döry Defense": "Döryho obrana",
    "Dresden Opening": "Drážďanské zahájení",
    "Duras Gambit": "Durasův gambit",
    "Dutch Defense": "Holandská obrana",
    "East Indian Defense": "Východoindická obrana",
    "Elephant Gambit": "Sloní gambit",
    "English Defense": "Anglická obrana",
    "English Opening": "Anglická hra",
    "English Orangutan": "Anglický orangutan",
    "Englund Gambit": "Englundův gambit",
    "Englund Gambit Declined": "Odmítnutý Englundův gambit",
    "Formation": "Formace",
    "Four Knights Game": "Hra čtyř jezdců",
    "French Defense": "Francouzská obrana",
    "Fried Fox Defense": "Obrana Fried Fox",
    "Global Opening": "Zahájení Global",
    "Goldsmith Defense": "Goldsmithova obrana",
    "Grob Opening": "Grobovo zahájení",
    "Grünfeld Defense": "Grünfeldova indická obrana",
    "Gunderam Defense": "Gunderamova obrana",
    "Hippopotamus Defense": "Hroší obrana",
    "Horwitz Defense": "Horwitzova obrana",
    "Hungarian Opening": "Maďarské zahájení",
    "Indian Defense": "Indická obrana",
    "Irish Gambit": "Irský gambit",
    "Italian Game": "Italská hra",
    "Kádas Opening": "Kádasovo zahájení",
    "Kangaroo Defense": "Klokaní obrana",
    "King's Gambit": "Královský gambit",
    "King's Gambit Accepted": "Přijatý královský gambit",
    "King's Gambit Declined": "Odmítnutý královský gambit",
    "King's Indian Attack": "Královský indický útok",
    "King's Indian Defense": "Královská indická obrana",
    "King's Knight Opening": "Zahájení královým jezdcem",
    "King's Pawn Game": "Hra královým pěšcem",
    "King's Pawn Opening": "Zahájení královým pěšcem",
    "Lasker Simul Special": "Laskerova simultánka",
    "Latvian Gambit": "Lotyšský gambit",
    "Latvian Gambit Accepted": "Přijatý lotyšský gambit",
    "Lemming Defense": "Lumíčí obrana",
    "Lion Defense": "Lví obrana",
    "London System": "Londýnský systém",
    "Marienbad System": "Mariánskolázeňský systém",
    "Mexican Defense": "Mexická obrana",
    "Mieses Opening": "Miesesovo zahájení",
    "Mikenas Defense": "Mikenasova obrana",
    "Modern Defense": "Moderní obrana",
    "Montevideo Defense": "Obrana Montevideo",
    "Neo-Grünfeld Defense": "Neogrünfeldova obrana",
    "Nimzo-Indian Defense": "Nimcovičova indická obrana",
    "Nimzo-Larsen Attack": "Nimcovičův-Larsenův útok",
    "Nimzowitsch Defense": "Nimcovičova obrana",
    "Old Indian Defense": "Staroindická obrana",
    "Owen Defense": "Owenova obrana",
    "Paleface Attack": "Útok Paleface",
    "Petrov's Defense": "Ruská hra",
    "Philidor Defense": "Philidorova obrana",
    "Pirc Defense": "Pircova obrana",
    "Polish Defense": "Polská obrana",
    "Polish Opening": "Polské zahájení",
    "Ponziani Opening": "Ponzianiho zahájení",
    "Portuguese Opening": "Portugalské zahájení",
    "Pseudo Queen's Indian Defense": "Pseudodámská indická obrana",
    "Pterodactyl Defense": "Pterodaktylí obrana",
    "Queen's Gambit": "Dámský gambit",
    "Queen's Gambit Accepted": "Přijatý dámský gambit",
    "Queen's Gambit Declined": "Odmítnutý dámský gambit",
    "Queen's Indian Accelerated": "Zrychlená dámská indická obrana",
    "Queen's Indian Defense": "Dámská indická obrana",
    "Queen's Pawn": "Dámský pěšec",
    "Queen's Pawn Game": "Hra dámským pěšcem",
    "Rapport-Jobava System": "Systém Rapport-Jobava",
    "Rat Defense": "Krysí obrana",
    "Réti Opening": "Rétiho hra",
    "Richter-Veresov Attack": "Richterův-Veresovův útok",
    "Robatsch Defense": "Robatschova obrana",
    "Rubinstein Opening": "Rubinsteinovo zahájení",
    "Ruy Lopez": "Španělská hra",
    "Saragossa Opening": "Saragosské zahájení",
    "Scandinavian Defense": "Skandinávská obrana",
    "Scotch Game": "Skotská hra",
    "Semi-Slav Defense": "Poloslovanská obrana",
    "Semi-Slav Defense Accepted": "Přijatá poloslovanská obrana",
    "Sicilian Defense": "Sicilská obrana",
    "Slav Defense": "Slovanská obrana",
    "Slav Indian": "Slovanská indická obrana",
    "Sodium Attack": "Sodíkový útok",
    "St. George Defense": "Obrana sv. Jiří",
    "Tarrasch Defense": "Tarraschova obrana",
    "Three Knights Opening": "Hra tří jezdců",
    "Torre Attack": "Torreho útok",
    "Trompowsky Attack": "Trompowského útok",
    "Valencia Opening": "Valencijské zahájení",
    "Van Geet Opening": "Van Geetovo zahájení",
    "Van't Kruijs Opening": "Van't Kruijsovo zahájení",
    "Vienna Gambit": "Vídeňský gambit",
    "Vienna Gambit, with Max Lange Defense": "Vídeňský gambit s obranou Max Lange",
    "Vienna Game": "Vídeňská hra",
    "Vulture Defense": "Supí obrana",
    "Wade Defense": "Wadeova obrana",
    "Ware Defense": "Wareova obrana",
    "Ware Opening": "Wareovo zahájení",
    "Yusupov-Rubinstein System": "Systém Jusupov-Rubinstein",
    "Zaire Defense": "Zairská obrana",
    "Zukertort Defense": "Zukertortova obrana",
    "Zukertort Opening": "Zukertortovo zahájení",
}

# Whole variation names that carry ordinary English words (adjectives agree with the Czech noun).
PHRASES = {
    "Accelerated Dragon": "zrychlený drak",
    "Accepted": "přijatý",
    "Advance Variation": "postupová varianta",
    "Anglo-Indian Defense": "anglo-indická obrana",
    "Anglo-Slav Variation": "anglo-slovanská varianta",
    "Austrian Attack": "rakouský útok",
    "Berlin Defense": "berlínská obrana",
    "Bishop's Gambit": "střelcův gambit",
    "Classical Attack": "klasický útok",
    "Classical Defense": "klasická obrana",
    "Classical Variation": "klasická varianta",
    "Closed": "zavřená varianta",
    "Closed Variation": "zavřená varianta",
    "Czech Variation": "česká varianta",
    "Declined": "odmítnutý",
    "Deferred": "odložená",
    "Dragon Variation": "dračí varianta",
    "English Attack": "anglický útok",
    "Exchange Variation": "výměnná varianta",
    "Fianchetto Defense": "obrana s fianchettem",
    "Fianchetto Line": "linie s fianchettem",
    "Fianchetto Variation": "varianta s fianchettem",
    "Four Knights Variation": "varianta čtyř jezdců",
    "Four Pawns Attack": "útok čtyř pěšců",
    "King's English Variation": "obrácená sicilská",
    "King's Pawn Line": "linie královým pěšcem",
    "Leningrad Variation": "leningradská varianta",
    "Main Line": "hlavní varianta",
    "Normal": "základní varianta",
    "Mainline": "hlavní varianta",
    "Modern Attack": "moderní útok",
    "Modern Defense": "moderní obrana",
    "Modern Line": "moderní linie",
    "Modern Steinitz Defense": "moderní Steinitzova obrana",
    "Modern Variation": "moderní varianta",
    "Normal Variation": "základní varianta",
    "Old Variation": "stará varianta",
    "Open": "otevřená varianta",
    "Open Defense": "otevřená obrana",
    "Open Variation": "otevřená varianta",
    "Orthodox Defense": "ortodoxní obrana",
    "Orthodox Variation": "ortodoxní varianta",
    "Poisoned Pawn Variation": "varianta otráveného pěšce",
    "Positional Variation": "poziční varianta",
    "Quiet Variation": "klidná varianta",
    "Retreat Variation": "ústupová varianta",
    "Russian Variation": "ruská varianta",
    "Scandinavian Variation": "skandinávská varianta",
    "Scotch Gambit": "skotský gambit",
    "Spanish Variation": "španělská varianta",
    "St. Petersburg Variation": "petrohradská varianta",
    "Symmetrical Variation": "symetrická varianta",
    "Three Knights Variation": "varianta tří jezdců",
    "Traditional Variation": "tradiční varianta",
    "Two Knights Defense": "obrana dvou jezdců",
    "Two Knights Variation": "varianta dvou jezdců",
    "Ultra-Delayed Exchange Variation": "velmi odložená výměnná varianta",
    "Wing Gambit": "křídelní gambit",
    "Yugoslav Attack": "jugoslávský útok",
    "Accelerated London System": "zrychlený londýnský systém",
    "Chigorin Defense": "Čigorinova obrana",
    "Chigorin Variation": "Čigorinova varianta",
    "Italian Four Knights Variation": "italská varianta čtyř jezdců",
    "Lopez Countergambit": "Lópezův protigambit",
    "Modern Gambit": "moderní gambit",
    "Queen's Knight": "varianta s dámským jezdcem",
    "Slav Invitation": "s možným přechodem do slovanské obrany",
    "Sicilian Invitation": "s možným přechodem do sicilské obrany",
    "Pirc Invitation": "s možným přechodem do Pircovy obrany",
    "Queen's Gambit Invitation": "s možným přechodem do dámského gambitu",
    "Scotch Invitation Declined": "odmítnutý přechod do skotské hry",
    "Bird Invitation": "varianta 2. Sb5",
    "Small Center Defense": "obrana malým středem",
    "Three Knights Game": "hra tří jezdců",
}

# English adjectives before a kind ("Italian Variation" -> "italská varianta"): the stem and whether it is
# a soft adjective (one ending for all genders).
ADJECTIVES = {
    "Accelerated": ("zrychlen", False), "Austrian": ("rakousk", False), "Baltic": ("baltsk", False),
    "Chinese": ("čínsk", False), "Classical": ("klasick", False), "Closed": ("zavřen", False),
    "Czech": ("česk", False), "Danish": ("dánsk", False), "Delayed": ("odložen", False),
    "Dutch": ("holandsk", False), "English": ("anglick", False), "Finnish": ("finsk", False),
    "French": ("francouzsk", False), "German": ("německ", False), "Hungarian": ("maďarsk", False),
    "Improved": ("vylepšen", False), "Indian": ("indick", False), "Italian": ("italsk", False),
    "Knight": ("jezdcov", False), "Lithuanian": ("litevsk", False), "London": ("londýnsk", False),
    "Main": ("hlavní", True), "Modern": ("moderní", True), "New": ("nov", False),
    "Normal": ("normální", True), "Norwegian": ("norsk", False), "Old": ("star", False),
    "Open": ("otevřen", False), "Poisoned": ("otráven", False), "Polish": ("polsk", False),
    "Portuguese": ("portugalsk", False), "Quiet": ("klidn", False), "Reversed": ("obrácen", False),
    "Romanian": ("rumunsk", False), "Russian": ("rusk", False), "Scandinavian": ("skandinávsk", False),
    "Siberian": ("sibiřsk", False), "Sicilian": ("sicilsk", False), "Slav": ("slovansk", False),
    "Spanish": ("španělsk", False), "Swiss": ("švýcarsk", False), "Symmetric": ("symetrick", False),
    "Symmetrical": ("symetrick", False), "Ukrainian": ("ukrajinsk", False),
}
GENDER = {"varianta": "á", "formace": "á", "obrana": "á", "linie": "á", "past": "á", "hra": "á",
          "útok": "ý", "gambit": "ý", "systém": "ý", "protigambit": "ý", "protiútok": "ý",
          "zahájení": "é", "sevření": "é"}
GENDER_NOUNS = {kind.capitalize() for kind in GENDER}

# "<name> <kind>" -> "<kind in Czech> <name>"; the longest kind wins.
KINDS = [
    ("Gambit Accepted", "přijatý gambit"),
    ("Gambit Declined", "odmítnutý gambit"),
    ("Countergambit", "protigambit"),
    ("Counterattack", "protiútok"),
    ("Variation", "varianta"),
    ("Formation", "formace"),
    ("Opening", "zahájení"),
    ("Defense", "obrana"),
    ("Attack", "útok"),
    ("Gambit", "gambit"),
    ("System", "systém"),
    ("Line", "linie"),
    ("Trap", "past"),
    ("Bind", "sevření"),
    ("Game", "hra"),
]

# "Scotch Variation Accepted" -> "varianta Scotch, přijato": the neuter needs no agreement.
STATES = [("Accepted", "přijato"), ("Declined", "odmítnuto"), ("Deferred", "odloženo")]

PIECES = {"K": "K", "Q": "D", "R": "V", "B": "S", "N": "J"}
SAN = re.compile(r"\b([KQRBN])(?=[a-h1-8x]*[a-h][1-8]\b)")


def _moves(text: str) -> str:
    return SAN.sub(lambda m: PIECES[m.group(1)], text)


def _adjectives(words: list[str], kind: str) -> str | None:
    """'Accelerated London' before 'systém' -> 'zrychlený londýnský'; None unless every word is known."""
    ending = GENDER.get(kind)
    if not ending or not words or any(w not in ADJECTIVES for w in words):
        return None
    return " ".join(stem if soft else stem + ending for stem, soft in (ADJECTIVES[w] for w in words))


def _part(part: str) -> str:
    if part in PHRASES:
        return PHRASES[part]
    if part in FAMILIES:
        czech = FAMILIES[part]
        first = czech.split(" ", 1)[0]
        return czech[0].lower() + czech[1:] if first[-1] in "ýáéí" or first in GENDER_NOUNS else czech
    if part.startswith("with "):
        rest = _moves(part[5:])
        return ("se " if rest[:1] and rest[0] in "SsZzŠšŽž" else "s ") + rest
    for kind, czech in KINDS:
        if part.endswith(" " + kind):
            name = part[: -len(kind) - 1]
            if adjectives := _adjectives(name.split(), czech):
                return f"{adjectives} {czech}"
            return f"{czech} {_moves(name)}"
    for state, czech in STATES:
        if part.endswith(" " + state):
            return f"{_part(part[: -len(state) - 1])}, {czech}"
    return _moves(part)


def _family(family: str) -> str:
    if family in FAMILIES:
        return FAMILIES[family]
    base, _, rest = family.partition(", ")
    if base in FAMILIES:
        return ", ".join([FAMILIES[base], *(_part(p) for p in rest.split(", "))])
    return family


def localize(name: str | None, lang: str = "cs") -> str | None:
    """The opening's name for the account's language; the stored English name otherwise."""
    if not name or lang != "cs":
        return name
    family, _, variation = name.partition(": ")
    parts = [_family(family), *(_part(p) for p in variation.split(", ") if p)]
    return ", ".join(parts)


def localized(opening: dict | None, lang: str = "cs") -> dict | None:
    """A copy of an {eco, name, ...} record with the name translated."""
    if not opening or not opening.get("name"):
        return opening
    return {**opening, "name": localize(opening["name"], lang)}
