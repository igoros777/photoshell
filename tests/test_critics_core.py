"""The critics' pure core (ui/flask/critics.py): the uses and their rubric, the blind prompt,
the answer contract and its validation."""

import re

import pytest

import critics

SHARED = ("Judge the supplied rendition for each requested use. Identify where your eye lands, where it goes next "
          "and what competes for attention. Ground every major judgment in a visible detail and its location. "
          "Explain what the composition gains and loses. Consider visual tension, narrative potential, hierarchy, "
          "memorability and restraint. Treat conventional composition rules as hypotheses. Defend one "
          "unconventional choice when the evidence supports it. Give one reversible experiment, its expected gain "
          "and its cost. Say what the preview cannot establish. Do not invent the photographer's intention, events "
          "outside the frame, sales prospects or release status.")
VISTA = ("Make a persuasive case for keeping a beautiful vista when it earns its place. Never award originality "
         "points merely for murky shadows, crooked horizons or gratuitous blur.")
BANDS = ("1–3 a poor fit, 4–6 a conditional fit, 7–8 a strong fit, 9–10 an exceptional fit supported by specifics; "
         "null with a reason when necessary evidence is missing.")

GOOD = {"purpose": "fine_art", "score": 7, "abstain_reason": None,
        "eye_path": ["lit farmhouse at lower left", "diagonal rain shaft", "dark sky"],
        "evidence": "The house is the only warm highlight in the lower third.",
        "gain": "Its small size makes the approaching weather feel immense.",
        "cost": "The house nearly disappears at thumbnail size.", "unconventional": None, "framing": "as_is",
        "features": [{"feature": "lit farmhouse", "where": "bottom_left", "role": "asset"}],
        "experiment": "Compare the full frame with a virtual crop removing the top 20 percent.", "crop": None,
        "tradeoff": "The house gains presence but the storm loses scale.",
        "unknowns": ["Whether the light holds detail in a large print"]}


def test_the_uses_table_is_the_briefs():
    assert list(critics.USES) == ["fine_art", "stock", "advertising", "editorial", "travel", "large_print",
                                  "wildlife", "social", "wallpaper", "portfolio"]
    assert critics.USES["stock"]["examine"].startswith("Immediately readable concept")
    assert critics.USES["stock"]["decision"] == ("Name a plausible buyer use and point to usable text space. "
                                                 "Flag questions for human review.")
    assert critics.USES["fine_art"]["name"] == "Fine art or exhibition"
    assert critics.USES["portfolio"]["enabled"] is False
    assert all(u["enabled"] for k, u in critics.USES.items() if k != "portfolio")
    assert critics.PROMPT_VERSION == "critics-1"


def test_an_edited_rubric_is_what_is_sent_and_changes_the_hash():
    default = critics.rubric(["fine_art", "stock"], {}, None)
    edited = critics.rubric(["fine_art", "stock"], {"fine_art": {"examine": "Only the light, nothing else."}}, None)
    assert edited[0]["examine"] == "Only the light, nothing else."
    assert edited[0]["decision"] == critics.USES["fine_art"]["decision"]      # (the other text stays the brief's)
    assert "Only the light, nothing else." in critics.round1_prompt(edited, 6000, 4000, False)
    assert critics.brief_hash(edited) != critics.brief_hash(default)
    blank = critics.rubric(["fine_art", "stock"], {"fine_art": {"examine": "  ", "decision": ""}}, None)
    assert blank == default and critics.brief_hash(blank) == critics.brief_hash(default)


def test_a_custom_brief_is_one_more_use():
    brief = {"name": "Book cover, Lake Zurich guide", "audience": "Visitors", "placement": "Front cover",
             "aspect": "2:3", "must": "Space for the title at the top"}
    texts = critics.rubric(["fine_art"], {}, brief)
    assert [t["id"] for t in texts] == ["fine_art", "brief"]
    prompt = critics.round1_prompt(texts, 6000, 4000, False)
    for value in brief.values():
        assert value in prompt


def test_unknown_or_disabled_uses_are_refused():
    with pytest.raises(ValueError):
        critics.rubric(["fine_art", "sculpture"], {}, None)
    with pytest.raises(ValueError):
        critics.rubric(["portfolio"], {}, None)


def test_the_prompt_is_blind():
    texts = critics.rubric([k for k, u in critics.USES.items() if u["enabled"]], {}, None)
    prompt = critics.round1_prompt(texts, 8256, 5504, True)
    assert SHARED in prompt and VISTA in prompt and BANDS in prompt
    assert "8256 × 5504 (3:2)" in prompt
    assert "The second picture is the same frame at feed size (400 px)." in prompt
    for word in ("stars?", "rating", "camera", "lens", "DSC", "file ?name", "Claude", "GPT", "Gemini"):
        assert not re.search(r"\b%s\b" % word, prompt, re.IGNORECASE), word
    assert "second picture" not in critics.round1_prompt(texts, 8256, 5504, False)


def test_an_odd_size_gets_a_plain_ratio():
    assert "6048 × 4024 (3:2)" in critics.round1_prompt(critics.rubric(["stock"], {}, None), 6048, 4024, False)
    assert "4000 × 1000 (4.00:1)" in critics.round1_prompt(critics.rubric(["stock"], {}, None), 4000, 1000, False)


def test_the_schema_is_what_every_provider_accepts():
    schema = critics.round1_schema(["fine_art", "stock"])
    item = schema["properties"]["uses"]["items"]
    assert item["properties"]["purpose"]["enum"] == ["fine_art", "stock"]
    assert item["properties"]["score"]["type"] == ["integer", "null"]
    assert sorted(item["required"]) == sorted(item["properties"]) and item["additionalProperties"] is False
    text = repr(schema)
    for unsupported in ("minimum", "maximum", "maxItems", "oneOf", "nullable"):    # (Anthropic's schema rules)
        assert unsupported not in text


def test_validation():
    ok = {"uses": [dict(GOOD, purpose="stock"), dict(GOOD, purpose="fine_art")]}
    assert [u["purpose"] for u in critics.validate_round1(ok, ["fine_art", "stock"])] == ["fine_art", "stock"]
    for bad in ({"uses": [dict(GOOD, purpose="fine_art")]},                       # a use missing
                {"uses": [dict(GOOD, purpose="fine_art"), dict(GOOD, purpose="travel")]},   # not requested
                {"uses": [dict(GOOD, purpose="fine_art"), dict(GOOD, purpose="fine_art")]},  # twice
                {"uses": [dict(GOOD, purpose="fine_art", score=11), dict(GOOD, purpose="stock")]},
                {"uses": [dict(GOOD, purpose="fine_art", score=True), dict(GOOD, purpose="stock")]},
                {"uses": [dict(GOOD, purpose="fine_art", score=None, abstain_reason=None), dict(GOOD, purpose="stock")]},
                {"uses": [dict(GOOD, purpose="fine_art", framing="sideways"), dict(GOOD, purpose="stock")]},
                {"uses": [dict(GOOD, purpose="fine_art", features=[{"feature": "x", "where": "middle",
                                                                    "role": "asset"}]), dict(GOOD, purpose="stock")]},
                {"uses": [dict(GOOD, purpose="fine_art", evidence=None), dict(GOOD, purpose="stock")]},
                [dict(GOOD, purpose="fine_art"), dict(GOOD, purpose="stock")],
                {"uses": "nothing"}):
        with pytest.raises(critics.InvalidAnswer):
            critics.validate_round1(bad, ["fine_art", "stock"])
    capped = critics.validate_round1({"uses": [dict(GOOD, purpose="fine_art", evidence="x" * 5000,
                                                    crop={"left": .8, "top": 0, "right": .2, "bottom": 1}),
                                               dict(GOOD, purpose="stock")]}, ["fine_art", "stock"])
    assert len(capped[0]["evidence"]) == 800 and capped[0]["crop"] is None      # (an unordered crop is dropped)


def test_validation_caps_and_cleans():
    got = critics.validate_round1({"uses": [dict(GOOD, purpose="stock", score=None, abstain_reason=" No people to judge ",
                                                 eye_path=["a", "b", "c", "d", "e"], unknowns=["u"] * 9,
                                                 features=[{"feature": "f%d" % i, "where": "top", "role": "asset"}
                                                           for i in range(5)],
                                                 crop={"left": 0, "top": 0.2, "right": 1, "bottom": 1},
                                                 extra="dropped")]}, ["stock"])[0]
    assert got["score"] is None and got["abstain_reason"] == "No people to judge"
    assert len(got["eye_path"]) == 4 and len(got["unknowns"]) == 6 and len(got["features"]) == 3
    assert got["crop"] == {"left": 0, "top": 0.2, "right": 1, "bottom": 1} and "extra" not in got
    assert critics.validate_round1({"uses": [dict(GOOD, purpose="stock", score=7.0)]}, ["stock"])[0]["score"] == 7
