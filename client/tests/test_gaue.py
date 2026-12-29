import pytest

from kartei import places
from kartei.gaue import GAUE, choose, gau


@pytest.mark.parametrize("name", GAUE)
def test_full_names(name):
    assert gau(name) == name
    assert gau(f"Gau {name}") == name


@pytest.mark.parametrize("entry, name", [
    ("Sud. Land", "Sudetenland"), ("Süd.Land", "Sudetenland"), ("Württembg.-Hohz.", "Württemberg-Hohenzollern"), ("Wuerttbg.", "Württemberg"),
    ("Westf. Nd.", "Westfalen-Nord"), ("Westf.-N.", "Westfalen-Nord"), ("Westf. Sd.", "Westfalen-Süd"), ("Mü.Obb.", "München-Oberbayern"),
    ("Hal.Mers.", "Halle-Merseburg"), ("Südhann.-Br.", "Süd-Hannover-Braunschweig"), ("Ostpr.", "Ostpreußen"), ("Nd. Donau", "Niederdonau"),
    ("Sachsen 19", "Sachsen"), ("[crossed-out: Sachsen] Baden", "Baden"), ("Gauleitung Mainfranken", "Mainfranken"), ("Hessen", "Hessen")])
def test_short_forms(entry, name):
    assert gau(entry) == name


@pytest.mark.parametrize("entry", ["", "Sand", "Trie", "Wes.Ens", "Köln Trier", "Westend", "Bedburg", "Hess.Ems", "Süd", "Land", "N.O.", "1937", "[crossed-out: Baden]", "[unclear]"])
def test_unclear_entries_mean_no_gau(entry):
    assert gau(entry) is None


def test_readings_of_the_same_gau_agree():
    assert choose(["Sud. Land", "Süd.Land", None]) in ("Sud. Land", "Süd.Land")
    assert choose(["Steiermart", "Steiermark", "[unclear]"]) == "Steiermark"
    assert choose(["Nd. Don.", "Niederdonau", "Nd. Don."]) == "Nd. Don."  # as most read it
    for apart in (["Westf. Nd.", "Westf. Sd."], ["Sachsen", "Steiermark"], ["Sachsen", None], ["Sachsen", "Krs. Pirna"], ["Vaden", "Vaben"],
                  ["Württemberg", "Württemberg-Hohenzollern"], ["Franken", "Mainfranken"]):
        assert choose(apart) is None, apart


def test_only_disputed_fields_change(tmp_path):
    (tmp_path / "places.txt").write_text("Güstrow")
    settle = places.Places(tmp_path / "places.txt").settle
    card = {"gau": {"status": "disputed", "value": None, "readings": {"u1": "Vaden", "u2": "Baden"}}}
    settle(card)
    assert (card["gau"]["status"], card["gau"]["value"], card["gau"]["evidence"]) == ("supported", "Baden", {"kind": "gau"})
    card = {"gau": {"status": "agreed", "value": "Vaden", "readings": {"u1": "Vaden", "u2": "Vaden", "u3": "Baden"}}}
    settle(card)
    assert card["gau"]["value"] == "Vaden"
