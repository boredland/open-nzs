from kartei import judge, numbers

C = {"nachname": "Groh", "vorname": "Karl", "geb_datum": "20.5.92", "aufn_eingetr": "1. 11. 38"}


def check(*read, joined="1. 11. 38"):
    rows = [(f"u{i}", f"family{i}", {"1": {"cards": [C | {"nsdap_mitgl_nr": n, "aufn_eingetr": joined}]}})
            for i, n in enumerate(read)]
    out = judge.compare([1], rows)[1]
    return out["agreed"], out["cards"][0]["nsdap_mitgl_nr"]


def test_ranges_need_enough_cards():
    month = [4_000_000 + 10_000 * i for i in range(200)]
    shared_mistakes = [1_757_642, 1_763_363, 1_777_703]
    assert numbers.ranges(month + shared_mistakes) == [[3_900_000, 6_090_000]]
    assert numbers.ranges(month[:9]) == []


def test_fits():
    assert numbers.fits("4984858", (1937, 5, 1)) and numbers.fits("1757642", (1937, 5, 1)) is False
    assert numbers.fits("1757642", (1937,)) is None and numbers.fits("5", (1926, 1, 1)) is None
    assert numbers.fits(None, (1937, 5, 1)) is None and numbers.fits("4984858", None) is None


def test_agreed_number_that_does_not_fit_gets_another_reader():
    agreed, n = check("649588", "649588")
    assert not agreed and n["status"] == "doubtful"
    agreed, n = check("1479588", "1479588", "6479588")  # the third reader saw what fits
    assert agreed and n["status"] == "supported" and n["value"] == "6479588"
    assert check("649588", "649588", "649588")[0]  # an old number kept on rejoining


def test_date_settles_disputed_numbers():
    agreed, n = check("3782765", "6782765")
    assert agreed and n["value"] == "6782765" and n["joined"] == "1938-11-01"
    assert not check("6782765", "6782766")[0]  # both fit
    assert not check("3782765", "2782765")[0]  # neither fits
    assert not check("3782765", "[unclear]")[0]
    assert not check("3782765", "6782765", joined="1.11.")[0]  # no usable date
    assert check("3782765", "3782765", joined="1.2.26")[0]  # nothing known about that month


def test_date_does_not_choose_between_very_different_numbers():
    assert not check("5728415", "1984677", joined="1.5.33")[0]  # struck-out old number and new one
    assert not check("677276", "6730276")[0]  # digits in the middle were read only once
    assert check("782765", "6782765")[1]["status"] == "supported"  # only the first is missing
    first, last = numbers.BLOCKS["1938-11"][-1]
    assert not check(str(last - 1), str(last + 1))[0]  # too close for the date to tell


def test_one_digit_apart():
    assert judge.one_digit_apart("8631508", "8931508") and not judge.one_digit_apart("8631508", "8634508")


def test_new_number_counts_when_the_old_one_is_struck_out():
    def settle(*cards):
        rows = [(f"u{i}", f"family{i}", {"1": {"cards": [C | c]}}) for i, c in enumerate(cards)]
        out = judge.compare([1], rows)[1]
        return out["agreed"], out["cards"][0]["nsdap_mitgl_nr"]
    old = {"nsdap_mitgl_nr": "444037"}
    new = {"nsdap_mitgl_nr": "9009330"}
    both = new | {"nsdap_mitgl_nr_alt": "444 037"}
    assert settle(old, old)[0] is False  # 1938: the date objects
    agreed, n = settle(old, old, both)
    assert not agreed and n["status"] == "single"  # nobody has confirmed the new number yet
    agreed, n = settle(old, old, both, new)
    assert agreed and n["value"] == "9009330"
    swapped = old | {"nsdap_mitgl_nr_alt": "9009330"}
    assert not settle(both, swapped)[0] and not settle(old, old, swapped, both)[0]
