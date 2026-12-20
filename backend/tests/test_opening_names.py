from pathlib import Path

from tomchess.analysis.opening_names import FAMILIES, localize, localized

DATA = Path(__file__).resolve().parent.parent / "tomchess" / "data" / "openings.tsv"


def test_every_family_in_the_opening_list_has_a_czech_name():
    rows = DATA.read_text(encoding="utf-8").splitlines()[2:]
    families = {row.split("\t")[1].split(": ")[0] for row in rows}
    assert [f for f in families if f not in FAMILIES and f.split(", ")[0] not in FAMILIES] == []


def test_names_read_in_czech_with_czech_piece_letters():
    assert localize("Barnes Opening") == "Barnesovo zahájení"
    assert localize("King's Pawn Game") == "Hra královým pěšcem"
    assert localize("Sicilian Defense: Najdorf Variation") == "Sicilská obrana, varianta Najdorf"
    assert localize("Queen's Gambit Declined: Exchange Variation") == "Odmítnutý dámský gambit, výměnná varianta"
    assert localize("King's Indian Attack, with Bf5") == "Královský indický útok, se Sf5"
    assert localize("Queen's Indian Defense, with e3, Bb4+ Line") == "Dámská indická obrana, s e3, linie Sb4+"
    assert localize("Four Knights Game: Scotch Variation Accepted") == "Hra čtyř jezdců, varianta Scotch, přijato"


def test_the_stored_english_name_stays_for_other_languages_and_records_are_copied():
    assert localize("Ruy Lopez", "en") == "Ruy Lopez"
    record = {"eco": "C60", "name": "Ruy Lopez", "ply": 5}
    assert localized(record) == {"eco": "C60", "name": "Španělská hra", "ply": 5}
    assert record["name"] == "Ruy Lopez"
    assert localized(None) is None
