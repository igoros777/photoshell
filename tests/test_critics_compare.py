"""compare(): the deterministic comparison within each use (ui/flask/critics.py)."""

from critics import compare

PROVIDERS = ("anthropic", "openai", "google")


def _answer(purpose, score, framing="as_is", features=None, n=""):
    return {"purpose": purpose, "score": score, "abstain_reason": None if score is not None else "No people to judge",
            "eye_path": ["a"], "evidence": "evidence %s" % n, "gain": "gain", "cost": "cost %s" % n,
            "unconventional": None, "framing": framing,
            "features": [{"feature": f, "where": w, "role": r} for f, w, r in (features or [])],
            "experiment": "experiment %s" % n, "crop": {"left": 0, "top": 0.2, "right": 1, "bottom": 1} if n else None,
            "tradeoff": "t", "unknowns": []}


def three(a, b, c, framing=("as_is",) * 3, features=(None, None, None), purpose="fine_art"):
    return [{"provider": p, "model": "cloud:%s/m" % p, "status": "ok",
             "answers": [_answer(purpose, s, f, feats, p)]}
            for p, s, f, feats in zip(PROVIDERS, (a, b, c), framing, features)]


def only(provider, **scores):
    return [{"provider": provider, "model": "cloud:%s/m" % provider, "status": "ok",
             "answers": [_answer(k, v) for k, v in scores.items()]},
            *[{"provider": p, "model": "cloud:%s/m" % p, "status": "missing", "error": "timed out", "answers": []}
              for p in PROVIDERS if p != provider]]


def test_unanimous_praise():                 # 8, 8, 9: no flag; 9 counts as exceptional
    out = compare(three(8, 8, 9), 3)
    assert out["opinions"] == "three opinions"
    assert out["uses"][0]["flags"] == [] and out["uses"][0]["agreement"] == "two strong, one exceptional"
    assert out["uses"][0]["experiment"]["provider"] == "anthropic"        # (closest to the median, provider order)


def test_a_9_3_8_split():
    use = compare(three(9, 3, 8), 3)["uses"][0]
    assert use["range"] == 6 and "split" in use["flags"]
    assert use["dissent"] == {"provider": "openai", "score": 3, "evidence": "evidence openai", "cost": "cost openai"}
    assert use["experiment"] == {"provider": "openai", "text": "experiment openai",
                                 "crop": {"left": 0, "top": 0.2, "right": 1, "bottom": 1}}
    assert use["agreement"] == "one poor, one strong, one exceptional"


def test_the_threshold_is_the_setting():
    assert "split" not in compare(three(9, 5, 8), 5)["uses"][0]["flags"]
    assert "split" in compare(three(9, 4, 8), 5)["uses"][0]["flags"]


def test_cropping_disagreement_despite_identical_scores():
    use = compare(three(6, 6, 6, framing=("tighter", "as_is", "as_is")), 3)["uses"][0]
    assert use["range"] == 0 and use["flags"] == ["framing"]
    assert use["agreement"] == "all three conditional" and use["dissent"] is None
    assert compare(three(6, 6, 6, framing=("other", "as_is", "as_is")), 3)["uses"][0]["flags"] == []


def test_opposite_reads_matched_by_place():
    use = compare(three(7, 6, 7, features=([("lit farmhouse", "bottom_left", "asset")],
                                           [("farmhouse too small", "bottom_left", "problem")],
                                           [("sky", "top", "asset")])), 3)["uses"][0]
    assert use["flags"] == ["opposite"]
    assert use["opposite"] == [{"where": "bottom_left", "asset": {"provider": "anthropic", "feature": "lit farmhouse"},
                                "problem": {"provider": "openai", "feature": "farmhouse too small"}}]


def test_the_same_critic_cant_oppose_itself():
    use = compare(three(7, 7, 7, features=([("house", "left", "asset"), ("tree", "left", "problem")], None, None)),
                  3)["uses"][0]
    assert use["flags"] == [] and use["opposite"] == []


def test_an_abstention_isnt_in_the_range():  # 8, null (reason), 6
    use = compare(three(8, None, 6), 3)["uses"][0]
    assert use["range"] == 2 and [s["score"] for s in use["scores"]] == [8, None, 6]
    assert [s["provider"] for s in use["scores"]] == list(PROVIDERS)


def test_missing_critics_and_works_best():
    out = compare(only("anthropic", fine_art=8, stock=5), 3)
    assert out["opinions"] == "single opinion" and out["works_best"] == ["fine_art"]
    assert out["missing"] == [{"provider": "openai", "error": "timed out"}, {"provider": "google", "error": "timed out"}]
    assert out["uses"][0]["dissent"] is None and out["uses"][0]["agreement"] == "strong"
    two = compare(three(8, 8, 9)[:2], 3)
    assert two["opinions"] == "two opinions" and two["uses"][0]["agreement"] == "both strong"
    assert compare([], 3) == {"opinions": "no opinions", "uses": [], "works_best": [], "missing": []}


def test_uses_are_ordered_by_median_and_ties_are_named_together():
    critic_answers = [{"provider": p, "model": "m", "status": "ok",
                       "answers": [_answer("fine_art", 5), _answer("stock", s), _answer("travel", 7)]}
                      for p, s in zip(PROVIDERS, (7, 8, 6))]
    out = compare(critic_answers, 3)
    assert [u["purpose"] for u in out["uses"]] == ["stock", "travel", "fine_art"]     # (7, 7 then 5: stays in order)
    assert out["works_best"] == ["stock", "travel"]
    assert out["uses"][0]["median"] == 7
