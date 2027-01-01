import pytest
from kartei.fields import Reading, decide, flags, normalise, parse_date


@pytest.mark.parametrize("raw,want", [
    ("29.4.27", (1927, 4, 29)), ("14.2.99", (1899, 2, 14)), ("19.8.74", (1874, 8, 19)),
    ("05.1901", (1901, 5, None)), ("1901", (1901, None, None)),
    ("31.13.1900", None), ("abc", None), ("99", None),
])
def test_birth_dates(raw, want):
    assert parse_date(raw, birth=True) == want


@pytest.mark.parametrize("raw", ["1. Mai 1933", "1.5.33", "01.05.1933", "1.Mai 33"])
def test_date_spellings_compare_equal(raw):
    assert normalise("aufn_eingetr", raw) == "1933-05-01"


def test_normalise_text():
    assert normalise("nachname", "Müller") == normalise("nachname", "MUELLER")
    assert normalise("strasse", "Haupt-Str.") == normalise("strasse", "Hauptstraße")
    assert normalise("nsdap_mitgl_nr", "10 124 759") == "10124759"
    assert normalise("nachname", "[unclear]") is None


@pytest.mark.parametrize("born,flag", [
    ("31.12.1927", None), ("1.1.1928", "under_18_in_1945"), ("3.5.38", "under_18_in_1945"),
    ("1.1.1830", "birth_too_early"), ("??", "unreadable_date"),
])
def test_birth_year_plausibility(born, flag):
    assert flags({"geb_datum": born}).get("geb_datum") == flag


def test_real_late_entry_is_plausible():
    # MFOK-Z0097 frame 208: born late April 1927, admitted 20 April 1944
    assert flags({"geb_datum": "29.4.27", "aufn_eingetr": "20. April 1944"}) == {}


def test_joined_as_child_is_flagged():
    assert flags({"geb_datum": "1.1.1925", "aufn_eingetr": "1.5.33"}) == {"geb_datum": "joined_under_17"}


def R(who, family, **card):
    return Reading(who, family, card)


def test_agreement_needs_independence():
    kv = R("kern-vanberg", "google", nachname="Zwarg")
    assert decide("nachname", [kv, R("a", "google", nachname="Zwarg")])[0] == "disputed"
    assert decide("nachname", [kv, R("a", "qwen", nachname="ZWARG")]) == ("agreed", "Zwarg")
    same = R("a", "qwen", nachname="Zwarg"), R("a", "mistral", nachname="Zwarg")
    assert decide("nachname", list(same))[0] == "disputed"


def test_two_supported_values_stay_disputed():
    rs = [R("a", "x", gau="Baden"), R("b", "y", gau="Baden"),
          R("c", "x", gau="Bayern"), R("d", "y", gau="Bayern")]
    assert decide("gau", rs)[0] == "disputed"


def test_flagged_birth_year_needs_a_third_reading():
    rs = [R("a", "x", geb_datum="1.1.1929"), R("b", "y", geb_datum="1.1.29")]
    assert decide("geb_datum", rs)[0] == "disputed"
    rs.append(R("c", "human", geb_datum="1.1.1929"))
    assert decide("geb_datum", rs) == ("agreed", "1.1.1929")


def test_empty_and_single():
    assert decide("gau", [R("a", "x")]) == ("empty", None)
    assert decide("gau", [R("a", "x", gau="Baden")]) == ("single", "Baden")
    assert decide("gau", [R("a", "x", gau="Baden"), R("b", "y")])[0] == "disputed"


def test_lookalike_letters_and_roman_months():
    a = Reading("a", "qwen", {"nachname": "Zweigl\u0435", "geb_datum": "9. V. 84"})  # Cyrillic e
    b = Reading("b", "google", {"nachname": "Zweigle", "geb_datum": "9.5.84"})
    assert decide("nachname", [a, b]) == ("agreed", "Zweigle")
    assert decide("geb_datum", [a, b])[0] == "agreed"


@pytest.mark.parametrize("field, a, b, same", [
    ("austritt", "Schwaben 12.38/21", "Schwaben. 12.38/21", True),
    ("austritt", "Abr. Okt. 32 lt. Thür.", "Abm. Oktober 1932 lt Thür.", True),
    ("austritt", "Bayr. Ostmark 6.34", "Bayr. Ostmark 8.34", False),
    ("austritt", "Ausschluß: 1.5.35", "1.5.35", False),
    ("austritt", "[struck out] Abg. Febr. 33", "Abg. Febr. 33", False),
    ("austritt", "Abg. Febr. 33", "Abg. Februar 1933", True),
    ("austritt", "Mainfranken 3.36", "Mainfr. 3.36", True),
    ("wehrmacht", "zur W. M. lt. Sud.Land/12.39/[unclear]", "Mitgliedschaft ruht zur W.M. lt. Sud. Land 12.39", True),
    ("gestorben", "†", "† Sa.", True),
    ("gestorben", "† 24.2.36", "†", False),
    ("gestorben", "[struck out] †", "†", False),
    ("gestorben", "[struck out] † 24.2.36", "† 24.2.36", False),
    ("wehrmacht", "[struck out] W. M. 4.34", "W. M. 4.34", False),
    ("wehrmacht", "Abgang zur Wehrmacht 4.34", "Zugang von Wehrmacht 4.34", False),
    ("wehrmacht", "zur W.M. 4.34", "von W.M. 4.34", False),
    ("wehrmacht", "R.W. lt. Pommern XII/34/29", "R.W. d. Pommern X/34/29", False),
    ("wiedereintritt", "Wiederaufn. beantragt 3.38", "Wiederaufn. genehm. 3.38", False),
    ("wiedereintritt", "[struck out] 1.5.37", "1.5.37", False),
    ("wiedereintritt", "lt. RL v. 28.11.36", "lt RL vom 28. Nov. 1936", True),
    ("austritt", "Abg. IX. 33", "Abg. XI. 33", False),
    ("austritt", "Abg. IX. 33", "Abg. 9.33", True),
    ("austritt", "Abg. 3. V. 33", "Abg. 3.5.33", True),
    ("austritt", "Novbr. 31", "Dezbr. 31", False),
    ("austritt", "Novbr. 31", "Nov. 31", True),
    ("austritt", "Novemb. 31", "Dezemb. 31", False),
])
def test_notes_are_compared_by_dates_and_kind(field, a, b, same):
    assert (normalise(field, a) == normalise(field, b)) is same
    assert normalise(field, "[unclear]") is None and normalise(field, " ") is None


def test_an_agreed_note_is_shown_without_the_gap():
    rs = [R("a", "x", wehrmacht="zur W. M. lt. [unclear] 12.39"), R("b", "y", wehrmacht="zur W. M. lt. Sud.Land 12.39")]
    assert decide("wehrmacht", rs) == ("agreed", "zur W. M. lt. Sud.Land 12.39")
