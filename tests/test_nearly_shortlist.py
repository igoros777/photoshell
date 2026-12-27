"""One frame I nearly missed: bursts and the challenger shortlist (nearly.bursts, nearly.shortlist)."""

import nearly

PICK = "0000000000000000"


def _pair(i, j):
    """A hash with bytes i and j set: 16 bits from PICK; any two different pairs are at least 16 bits apart."""
    b = ["00"] * 8
    b[i] = b[j] = "ff"
    return "".join(b)


def _shot(name, t, sharp=0.5, h=PICK, folder="/s/originals/Z9/photos/jpg", **extra):
    return dict({"show": "%s/%s.JPG" % (folder, name), "files": [], "time": t, "sharpness": sharp, "hash": h,
                 "rating": None, "pick": None, "error": None}, **extra)


def _names(shots):
    return [s["show"].rsplit("/", 1)[-1][:-4] for s in shots]


def test_bursts_go_by_time_only():
    shots = [_shot("a", 100), _shot("b", 101, h=_pair(0, 1)), _shot("c", 107), _shot("d", None)]
    assert [_names(b) for b in nearly.bursts(shots, 5)] == [["a", "b"], ["c"], ["d"]]


def test_the_burst_comes_first_nearest_in_time():
    pick = _shot("p", 100)
    shots = [pick, _shot("a", 101, h=_pair(6, 7)), _shot("b", 103, h=_pair(0, 1)), _shot("c", 300, h=_pair(1, 2))]
    assert _names(nearly.shortlist(pick, shots, {pick["show"]})) == ["a", "b", "c"]


def test_near_duplicates_of_the_pick_and_of_each_other_are_left_out():
    pick = _shot("p", 100)
    shots = [pick, _shot("dup", 101, h="0000000000000003"), _shot("x", 102, h="000000000000ffff"),
             _shot("y", 103, h="000000000000fff8"), _shot("z", 104, h=_pair(0, 1))]
    assert _names(nearly.shortlist(pick, shots, {pick["show"]})) == ["x", "z"]


def test_only_the_clearly_soft_are_dropped():
    pick = _shot("p", 100)
    sharp = [0.1, 0.5, 0.6, 0.7, 0.8]
    pairs = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 3)]
    shots = [pick] + [_shot("f%d" % i, 101 + i, sharp=s, h=_pair(*pairs[i])) for i, s in enumerate(sharp)]
    got = _names(nearly.shortlist(pick, shots, {pick["show"]}))
    assert "f0" not in got and "f1" in got and len(got) == 4          # (0.5 is under the median, and kept)


def test_never_rejects_panoramas_other_picks_or_unscored():
    pick = _shot("p", 100)
    shots = [pick, _shot("r", 101, h=_pair(0, 1), rating=-1),
             _shot("j", 102, h=_pair(2, 3), folder="/s/originals/Z9/photos/_rejects/jpg"),
             _shot("pan", 103, h=_pair(4, 5), folder="/s/originals/iPhone/photos/panoramas"),
             _shot("other", 104, h=_pair(6, 7)), _shot("u", 105, sharp=None, h=_pair(0, 2)),
             _shot("nt", None, h=_pair(1, 3)), _shot("e", 106, h=_pair(1, 4), error="can't read")]
    picks = {pick["show"], shots[4]["show"]}
    assert nearly.shortlist(pick, shots, picks) == []


def test_widened_to_ten_minutes_when_the_burst_is_thin():
    pick = _shot("p", 1000)
    shots = [pick, _shot("b", 1002, h=_pair(0, 1)), _shot("near", 1200, h=_pair(2, 3)),
             _shot("before", 500, h=_pair(4, 5)), _shot("far", 1601, h=_pair(6, 7))]
    assert _names(nearly.shortlist(pick, shots, {pick["show"]})) == ["b", "near", "before"]


def test_at_most_six():
    pick = _shot("p", 100)
    pairs = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7)]
    shots = [pick] + [_shot("f%d" % i, 101 + i * 0.5, h=_pair(*pr)) for i, pr in enumerate(pairs)]
    assert len(nearly.shortlist(pick, shots, {pick["show"]})) == nearly.SHORTLIST_MAX == 6


def test_nothing_different_nearby_gives_an_empty_list():
    pick = _shot("p", 100)
    shots = [pick, _shot("d1", 101, h="0000000000000001"), _shot("d2", 102, h="0000000000000300")]
    assert nearly.shortlist(pick, shots, {pick["show"]}) == []
    assert nearly.shortlist(_shot("q", 100, h=None), shots, set()) == []          # (no look: nothing to compare)
