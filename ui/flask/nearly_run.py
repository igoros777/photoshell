"""One frame I nearly missed: running sessions — the chooser, the session's start (scores, shortlists, order), its
rounds (blind pictures, the vote, the reveal with the critics' reviews), outcomes and the tally. See nearly.py."""

import os
import random
import subprocess
import sys
import tempfile
import threading

import ai_keys
import critics
import critics_run
import nearly


def chooser_model(settings):
    """The chooser's model: Settings › AI › Critics' when its provider has a key, else the fast model of the first
    provider with one (Claude Haiku, GPT mini, Gemini Flash); None without any key."""
    lib = ai_keys.cloud_lib()
    chosen = (settings or {}).get("critics_chooser") or ""
    for model in ([chosen] if chosen else []) + nearly.CHOOSER_DEFAULTS:
        try:
            if ai_keys.get(lib.parse_id(model)[0]):
                return model
        except ValueError:
            continue
    return None


def _chooser_estimate(model, n):
    lib = ai_keys.cloud_lib()
    image = (lib.MODELS.get(model) or {}).get("image_tokens", 1600) // 4      # (768 px: a quarter of 1568 px's)
    price_in, price_out = lib.price_on(model)
    return ((image * n + 400) * price_in + 300 * price_out) / 1e6


def choose(candidates, texts, settings, budget):
    """The challenger among ``candidates`` (shown files, the shortlist in order) for the use ``texts``: one request to
    the chooser with the pictures alone (768 px, no names, no metadata), never the pick. {"index", "model", "reason",
    "cost"}, or {"index": 0, "fallback": why} (one candidate, no key, the cap, a failure, an invalid answer)."""
    if len(candidates) <= 1:
        return {"index": 0, "fallback": "only one candidate"}
    model = chooser_model(settings)
    if model is None:
        return {"index": 0, "fallback": "no key for a chooser"}
    lib = ai_keys.cloud_lib()
    sent = []
    for i, path in enumerate(candidates):
        try:
            sent.append((i, lib.prepare_image(path, max_edge=nearly.CHOOSER_EDGE)))
        except (lib.ImageUnavailable, OSError, ValueError):
            continue
    if len(sent) < 2:
        return {"index": sent[0][0] if sent else 0, "fallback": "only one candidate could be prepared"}
    each = _chooser_estimate(model, len(sent))
    refused = budget.start(each)
    if refused:
        return {"index": 0, "fallback": refused}
    key = ai_keys.get(lib.parse_id(model)[0])
    images = [("Picture %d:" % (n + 1), data) for n, (_, data) in enumerate(sent)]
    cost = 0.0
    try:
        out = lib.ask(model, key, images, nearly.chooser_prompt(texts, len(sent)), schema=nearly.chooser_schema(len(sent)),
                      max_tokens=2048, purpose="annotate")
        cost = critics_run.actual_cost(model, out["usage"])
        index, reason = nearly.validate_choice(out["json"], len(sent))
    except lib.CloudError as exc:
        cost = critics_run._billed(model, exc)[1]          # (an answer that wasn't JSON is billed all the same)
        return {"index": 0, "fallback": lib.scrub(str(exc), key), "model": model, "cost": cost}
    except critics.InvalidAnswer as exc:
        return {"index": 0, "fallback": "invalid answer: %s" % exc, "model": model, "cost": cost}
    finally:
        budget.end(each, cost)
    return {"index": sent[index][0], "model": model, "reason": reason, "cost": cost}


# ---------------------------------------------------------------------------
# A session: its plan, estimate and start (scores, shortlists, order)
# ---------------------------------------------------------------------------

MAX_ROUNDS = 50


def _rel(shoot, path):
    return os.path.relpath(path, shoot) if path else None


def plan_session(body, normalize=os.path.abspath):
    """The session ``body`` asks for: {path, selection?, use, brief?, rounds, gap, bits, library?} checked, with the
    shoot's picks found. critics_run.PlanError when it can't be played."""
    import raw_policy
    if not isinstance(body, dict) or not isinstance(body.get("path"), str):
        raise critics_run.PlanError("Open a shoot first")
    path = normalize(body["path"])
    if not os.path.exists(path):
        raise critics_run.PlanError("Not found: %s" % os.path.basename(path))
    shoot = raw_policy.lib().shoot_of(path)
    s = critics_run.settings()
    use = body.get("use") or "fine_art"
    if not isinstance(use, str):
        raise critics_run.PlanError("The use is one of the critics' uses, or brief")
    brief = None
    if use == "brief":
        brief = next((b for b in s["critics_briefs"] if b["name"] == body.get("brief")), None)
        if brief is None:
            raise critics_run.PlanError("No saved brief called %s" % body.get("brief"))
        texts = critics.rubric([], s["critics_rubric"], brief)[0]
        name = brief["name"]
    else:
        try:
            texts = critics.rubric([use], s["critics_rubric"], None)[0]
        except ValueError as exc:
            raise critics_run.PlanError(str(exc)) from None
        name = texts["name"]
    rounds = body.get("rounds", 10)
    if rounds != "all" and not (isinstance(rounds, int) and not isinstance(rounds, bool) and 1 <= rounds <= MAX_ROUNDS):
        raise critics_run.PlanError("Rounds is a number from 1 to %d, or all" % MAX_ROUNDS)
    gap, bits = body.get("gap", 5), body.get("bits", 10)
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not 0 <= gap <= 3600:
        raise critics_run.PlanError("The gap is 0 to 3600 seconds")
    if isinstance(bits, bool) or not isinstance(bits, int) or not 0 <= bits <= 64:
        raise critics_run.PlanError("The similarity is 0 to 64 bits")
    selection = body.get("selection")
    if selection is not None and not isinstance(selection, list):
        raise critics_run.PlanError("The selection is a list of photos")
    if selection is not None:
        selection = [normalize(p) for p in selection if isinstance(p, str)]
    library = body.get("library") if isinstance(body.get("library"), str) and body.get("library") else None
    found = nearly.picks_of(shoot, selection, library)
    if not found["picks"]:
        raise critics_run.PlanError("No picks in this shoot (a finished edit, a flag or five stars)")
    every = found["picks"] if selection is None else nearly.picks_of(shoot, None, library)["picks"]
    return {"shoot": shoot, "use": {"id": use if use != "brief" else "brief", "name": name}, "texts": texts,
            "brief": brief, "rounds": rounds, "gap": gap, "bits": bits, "library": library,
            "picks": found["picks"], "all_picks": [p["show"] for p in every],
            "skipped": [dict(x, show=_rel(shoot, x["show"])) for x in found["skipped"]],
            "settings": s, "critics": critics_run.critics_for(s)}


def _cull_folders(plan):
    import cull
    out = []
    for pick in plan["picks"]:
        folder = cull.cull_folder(os.path.dirname(pick["show"]))
        if folder not in out:
            out.append(folder)
    return out


def _items(folder):
    import listing
    return listing.list_media(folder, True, "photos", include_originals=True)


def unscored(folder):
    import cull
    try:
        return cull.unprepared(folder, _items(folder))
    except Exception:                    # noqa: BLE001 - exiftool failed: scored when the session starts
        return []


def _round_count(plan):
    n = len(plan["picks"])
    return n if plan["rounds"] == "all" else min(n, plan["rounds"])


def estimate_session(plan):
    """{"picks", "rounds", "skipped", "to_score", "cost", "cap", "chooser", "providers"}: roughly what playing it costs
    (the chooser and the critics for both frames of each round; the pick's answers already given are free)."""
    import critics_shots
    import critics_store
    lib = ai_keys.cloud_lib()
    asked = [c for c in plan["critics"] if c["key"]]
    texts, bh = plan["texts"], critics.brief_hash([plan["texts"]])
    chooser = chooser_model(plan["settings"])
    per_pick = []
    for pick in plan["picks"]:
        cost = _chooser_estimate(chooser, nearly.SHORTLIST_MAX) if chooser else 0.0
        try:
            shot, = critics_shots.shots_for([pick["show"]])
            r = critics_shots.rendition(shot, "camera_preview", False)
            social = plan["use"]["id"] == "social"          # (the feed-size copy goes too)
            prompt = critics.round1_prompt([texts], r["width"], r["height"], social)
            for c in asked:
                each = critics_run.request_estimate(c["model"], prompt, 1, social, plan["shoot"])
                cost += each                                                    # (the challenger)
                if not critics_store.cached(shot["shoot"], r["hash"], bh, c["model"], critics_run.version_of(c["model"])):
                    cost += each                                                # (the pick, unless answered)
        except (critics_shots.NoRendition, ValueError, OSError):
            pass
        per_pick.append(cost)
    rounds = _round_count(plan)
    total = sum(per_pick) if rounds >= len(per_pick) else rounds * sum(per_pick) / len(per_pick)
    return {"shoot": os.path.basename(plan["shoot"]), "picks": len(plan["picks"]), "rounds": rounds,
            "skipped": plan["skipped"],
            "to_score": sum(len(unscored(f)) for f in _cull_folders(plan)), "cost": round(total, 4),
            "cap": plan["settings"]["critics_cap"],
            "chooser": (lib.MODELS.get(chooser) or {}).get("label", chooser) if chooser else None,
            "providers": plan["critics"]}


def _score(folder, todo, hooks):
    """The Cull's scores for ``todo`` (its engine, as the Cull's prepare job runs it)."""
    import cull
    fd, list_path = tempfile.mkstemp(prefix="photoshell-nearly-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("".join(p + "\n" for p in todo if "\n" not in p and "\r" not in p))
        hooks.log("Scoring %d frame%s in %s (the Cull's sharpness and look)\n"
                  % (len(todo), "" if len(todo) == 1 else "s", os.path.basename(folder)))
        done = subprocess.run([sys.executable, cull.ENGINE, folder, "--files-from", list_path],
                               capture_output=True, text=True)
        if done.returncode not in (0, 3):
            hooks.log("Couldn't score every frame in %s: %s\n" % (os.path.basename(folder),
                                                                   (done.stderr or "").strip()[-300:]))
    finally:
        try:
            os.unlink(list_path)
        except OSError:
            pass


def start_session(plan, hooks, score=None):
    """The session's start (a job): the picks' camera folders scored where needed (``score(folder, hooks)``: the
    app's, which waits for the Cull's own scoring of the folder and can be stopped; else the engine directly), a
    shortlist per pick, the order (picks not played before first), the session kept. The job's result: {"session",
    "rounds", "skipped"}."""
    import cull
    import nearly_store
    shoot = plan["shoot"]
    for folder in _cull_folders(plan):
        if hooks.cancelled():
            return "cancelled"
        if score is not None:
            score(folder, hooks)
        else:
            todo = unscored(folder)
            if todo:
                _score(folder, todo, hooks)
        if hooks.cancelled():
            return "cancelled"
    picks_set = set(plan.get("all_picks") or [p["show"] for p in plan["picks"]])   # (never another pick, selected or not)
    shots_of, ready, skipped = {}, [], list(plan["skipped"])
    for pick in plan["picks"]:
        folder = cull.cull_folder(os.path.dirname(pick["show"]))
        if folder not in shots_of:
            try:
                shots_of[folder] = cull.shots(folder, _items(folder), plan["library"])[0]
            except Exception as exc:          # noqa: BLE001 - the folder can't be read: its picks are skipped
                hooks.log("Couldn't read %s: %s\n" % (folder, exc))
                shots_of[folder] = []
        shots = shots_of[folder]
        shot = next((s for s in shots if s["show"] == pick["show"]), None)
        if not shot or not shot.get("hash") or shot.get("time") is None or shot.get("error"):
            skipped.append({"show": _rel(shoot, pick["show"]), "reason": "its frames couldn't be scored"})
            continue
        short = nearly.shortlist(shot, shots, picks_set, plan["gap"], plan["bits"])
        if not short:
            skipped.append({"show": _rel(shoot, pick["show"]), "reason": "no different frame nearby"})
            continue
        ready.append({"pick": {"key": pick["key"], "show": _rel(shoot, pick["show"]),
                               "export": _rel(shoot, pick["export"]),
                               "files": [_rel(shoot, f) for f in pick["files"]]},
                      "shortlist": [_rel(shoot, s["show"]) for s in short], "challenger": None, "chooser": None,
                      "left": None, "vote": None, "why": None, "voted_at": None,
                      "reviews": {"pick": None, "challenger": None}, "critics_job": None, "outcomes": []})
    played = nearly_store.played(shoot)
    fresh = [r for r in ready if nearly_store.pick_id(r["pick"]) not in played]
    again = [r for r in ready if nearly_store.pick_id(r["pick"]) in played]
    rng = random.Random()
    rng.shuffle(fresh)
    rng.shuffle(again)
    rounds = (fresh + again)[:len(ready) if plan["rounds"] == "all" else plan["rounds"]]
    for line in skipped:
        hooks.log("%s: %s\n" % (os.path.basename(line["show"] or ""), line["reason"]))
    if not rounds:
        hooks.result({"session": None, "rounds": 0, "skipped": skipped})
        hooks.log("No pick has a different frame nearby to put beside it\n")
        return "done"
    session = {"use": plan["use"], "brief": (plan["brief"] or {}).get("name"), "texts": plan["texts"],
               "gap": plan["gap"], "bits": plan["bits"], "rounds": rounds, "skipped": skipped}
    try:
        kept = nearly_store.add_session(shoot, session)
    except nearly_store.StoreError as exc:
        hooks.log("The session couldn't be kept: the shoot's folder can't be written (%s)\n" % exc.strerror)
        return "failed"
    hooks.result({"session": kept["id"], "rounds": len(rounds), "skipped": skipped})
    hooks.log("%d round%s ready\n" % (len(rounds), "" if len(rounds) == 1 else "s"))
    return "done"


# ---------------------------------------------------------------------------
# Rounds: the challenger, the blind pictures, the vote, the reveal, outcomes, the tally
# ---------------------------------------------------------------------------

WHY_CAP = 300


class RoundError(Exception):
    """A round that can't do what was asked (``status``: the HTTP status: 404 none, 409 not now)."""

    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def _side():
    """Which side the pick goes on: drawn fresh for every round."""
    return random.SystemRandom().choice(["pick", "challenger"])


def _check_round(session_id, n):
    if not isinstance(n, int) or isinstance(n, bool):
        raise RoundError("A round is a number", 400)
    if not isinstance(session_id, str):
        raise RoundError("No such session in this shoot", 400)


def _the_round(shoot, session_id, n):
    import nearly_store
    _check_round(session_id, n)
    session = nearly_store.session(shoot, session_id)
    if session is None:
        raise RoundError("No such session in this shoot", 404)
    if not 1 <= n <= len(session["rounds"]):
        raise RoundError("No round %s in this session" % n, 404)
    return session, session["rounds"][n - 1]


def _abs(shoot, rel):
    return os.path.join(shoot, rel) if rel else None


def _texts_of(session):
    return session.get("texts") or critics.rubric([session["use"]["id"]], {}, None)[0]


_round_locks = {}
_round_locks_guard = threading.Lock()


def _round_lock(shoot, session_id, n):
    with _round_locks_guard:
        return _round_locks.setdefault((os.path.normpath(shoot), session_id, n), threading.Lock())


def show_round(shoot, session_id, n, start_critics):
    """Round ``n`` (from 1) as it's shown: the challenger chosen (the chooser, never seeing the pick; a replayed pick
    gets a challenger it hasn't had), the sides drawn, the critics started for both frames
    (``start_critics(plan, on_done) -> job id``). Showing it again — even at the same moment — returns the same. A
    file gone since the session started skips the round. {"round", "total", "use", "critics_job", "skipped"}:
    nothing that names a file."""
    _check_round(session_id, n)
    with _round_lock(shoot, session_id, n):
        return _show_round(shoot, session_id, n, start_critics)


def _show_round(shoot, session_id, n, start_critics):
    import nearly_store
    session, rnd = _the_round(shoot, session_id, n)
    reply = {"round": n, "total": len(session["rounds"]), "use": session["use"]["name"]}
    if rnd.get("skipped") or rnd.get("challenger"):
        return dict(reply, critics_job=rnd.get("critics_job"), skipped=rnd.get("skipped"))

    def skip(reason):
        nearly_store.update_session(shoot, session_id, lambda s: s["rounds"][n - 1].update(skipped=reason))
        return dict(reply, critics_job=None, skipped=reason)

    if not os.path.isfile(_abs(shoot, rnd["pick"]["show"])):
        return skip("the pick's file is gone")
    there = [c for c in rnd["shortlist"] if os.path.isfile(_abs(shoot, c))]
    earlier = nearly_store.played(shoot).get(nearly_store.pick_id(rnd["pick"]), [])
    fresh = [c for c in there if c not in earlier]
    candidates = fresh or [c for c in earlier if c in there][:1]
    if not candidates:
        return skip("the frames beside it are gone")
    settings = critics_run.settings()
    cap = float(settings["critics_cap"])
    budget = critics_run.Budget(max(0.0, cap - float(session.get("spent") or 0) - float(session.get("reserved") or 0)),
                                lambda: False)
    choice = choose([_abs(shoot, c) for c in candidates], _texts_of(session), settings, budget)
    challenger = candidates[choice["index"]]
    uses, brief = ([], session["brief"]) if session["use"]["id"] == "brief" else ([session["use"]["id"]], None)
    try:
        plan = critics_run.make_plan({"files": [_abs(shoot, rnd["pick"]["show"]), _abs(shoot, challenger)],
                                      "uses": uses, "brief": brief, "rendition": "camera_preview", "round2": "none"})
    except critics_run.PlanError:
        plan = None
    asks = bool(plan and any(c["key"] for c in plan["critics"]))
    estimate = critics_run.estimate(plan)["cost"] if asks else 0.0
    lib = ai_keys.cloud_lib()
    granted = {}

    def claim(s):
        # under the store's lock: this round's spend reserved against what's left of the session's cap
        s["spent"] = round(float(s.get("spent") or 0) + float(choice.get("cost") or 0), 6)
        left_over = cap - float(s["spent"]) - float(s.get("reserved") or 0)
        state = "none"
        if asks and left_over <= 0:
            state = "stopped_at_cap"
            s["stopped_at_cap"] = True
        elif asks:
            state = "running"
            s["reserved"] = round(float(s.get("reserved") or 0) + estimate, 6)
        granted.update(left_over=max(0.0, left_over), state=state)
        s["rounds"][n - 1].update(
            challenger=challenger, left=_side(), critics_job=None, critics_state=state,
            reserved=estimate if state == "running" else 0.0,
            chooser=dict({k: v for k, v in choice.items() if k != "index"},
                         model_label=(lib.MODELS.get(choice.get("model")) or {}).get("label", choice.get("model"))))
    nearly_store.update_session(shoot, session_id, claim)
    job = None
    if granted["state"] == "running":
        plan["settings"] = dict(plan["settings"], critics_cap=granted["left_over"])
        job = start_critics(plan, lambda result: critics_done(shoot, session_id, n, result))
        nearly_store.update_session(shoot, session_id, lambda s: s["rounds"][n - 1].update(critics_job=job))
    return dict(reply, critics_job=job, skipped=None)


def critics_done(shoot, session_id, n, result):
    """The round's critics have answered, stopped at the cap, or failed (``result`` None): their reviews named on the
    round (by position: the pick first, the challenger second), the spend added and the round's reservation freed."""
    import nearly_store
    shots = (result or {}).get("shots") or []

    def review_of(i):
        shot = shots[i] if i < len(shots) else None
        return ((shot or {}).get("review") or {}).get("id")

    def keep(s):
        rnd = s["rounds"][n - 1]
        rnd["reviews"] = {"pick": review_of(0), "challenger": review_of(1)}
        if result is None:
            rnd["critics_state"] = "none"
        else:
            rnd["critics_state"] = "stopped_at_cap" if result.get("stopped_at_cap") else "done"
        s["reserved"] = round(max(0.0, float(s.get("reserved") or 0) - float(rnd.get("reserved") or 0)), 6)
        rnd["reserved"] = 0.0
        s["spent"] = round(float(s.get("spent") or 0) + float((result or {}).get("spent") or 0), 6)
        if (result or {}).get("stopped_at_cap"):
            s["stopped_at_cap"] = True
    nearly_store.update_session(shoot, session_id, keep)


def _frame_of(shoot, rnd, side):
    if side not in ("a", "b"):
        raise RoundError("A side is a or b", 400)
    which = rnd["left"] if side == "a" else ("challenger" if rnd["left"] == "pick" else "pick")
    return _abs(shoot, rnd["pick"]["show"] if which == "pick" else rnd["challenger"])


def picture(shoot, session_id, n, side):
    """A round's picture as it's shown: the frame's camera preview (upright, at most 1568 px, no metadata)."""
    import critics_shots
    _, rnd = _the_round(shoot, session_id, n)
    if not rnd.get("challenger") or rnd.get("skipped"):
        raise RoundError("Round %d isn't shown" % n)
    shot, = critics_shots.shots_for([_frame_of(shoot, rnd, side)])
    try:
        return critics_shots.rendition(shot, "camera_preview", False)["jpeg"]
    except critics_shots.NoRendition as exc:
        raise RoundError(str(exc), 404) from None


def _seconds(path):
    import cull
    import critics_shots
    rec = critics_shots._records([path]).get(os.path.normpath(path)) or {}
    return cull.engine.capture_time(rec.get("DateTimeOriginal"), rec.get("SubSecTimeOriginal"))


def _relation(shoot, session, rnd):
    try:
        a, b = _seconds(_abs(shoot, rnd["pick"]["show"])), _seconds(_abs(shoot, rnd["challenger"]))
    except Exception:                     # noqa: BLE001 - no capture time: no relation said
        return None
    if a is None or b is None:
        return None
    dt = b - a
    later = "later" if dt >= 0 else "earlier"
    if abs(dt) < 60:
        same = " in the same burst" if abs(dt) <= float(session.get("gap") or 5) else ""
        return "%d s %s%s" % (round(abs(dt)), later, same)
    return "%d min %s, nearby" % (round(abs(dt) / 60), later)


def reveal(shoot, session_id, n):
    """After the vote: which side was the pick, both frames named, the chooser's reason, the critics' reviews of both
    for the use. RoundError 409 before the vote."""
    import critics_store
    session, rnd = _the_round(shoot, session_id, n)
    if not rnd.get("vote"):
        raise RoundError("Vote first: the reveal comes after it")
    threshold = critics_run.settings()["critics_threshold"]
    reviews = {}
    for side in ("pick", "challenger"):
        found = critics_store.review(shoot, (rnd.get("reviews") or {}).get(side)) if (rnd.get("reviews") or {}).get(side) else None
        reviews[side] = dict(found, comparison=critics.compare(found.get("critics") or [], threshold)) if found else None
    chooser = rnd.get("chooser") or {}
    side_seen = {"pick": "a" if rnd["left"] == "pick" else "b", "challenger": "a" if rnd["left"] == "challenger" else "b"}
    return {
        "round": n, "pick_side": side_seen["pick"],
        "pick": {"name": os.path.basename(rnd["pick"]["show"]),
                 "export": os.path.basename(rnd["pick"]["export"]) if rnd["pick"].get("export") else None},
        "challenger": {"name": os.path.basename(rnd["challenger"]), "note": "(not exported)",
                       "relation": _relation(shoot, session, rnd)},
        "chooser": ({"model_label": chooser.get("model_label"), "reason": chooser.get("reason")}
                    if chooser.get("reason") else {"fallback": chooser.get("fallback")}),
        "vote": "same" if rnd["vote"] == "same" else side_seen[rnd["vote"]], "vote_kind": rnd["vote"],
        "why": rnd.get("why"),
        "critics": {"state": rnd.get("critics_state") or "none", "use": session["use"]["id"],
                    "pick": reviews["pick"], "challenger": reviews["challenger"]},
        "outcomes": rnd.get("outcomes") or [],
    }


def vote(shoot, session_id, n, side, why):
    """Keep the vote (a, b or same, as the photographer saw them) and the why; the reveal. 409 when the round isn't
    shown, was skipped, or already has a vote (the first stands)."""
    import nearly_store
    from datetime import datetime, timezone
    _, rnd = _the_round(shoot, session_id, n)
    if not rnd.get("challenger") or rnd.get("skipped"):
        raise RoundError("Round %d isn't shown" % n)
    if rnd.get("vote"):
        raise RoundError("Round %d has its vote" % n)
    if side not in ("a", "b", "same"):
        raise RoundError("A vote is a, b or same", 400)
    kind = "same" if side == "same" else (rnd["left"] if side == "a" else
                                          ("challenger" if rnd["left"] == "pick" else "pick"))
    text = why.strip()[:WHY_CAP] if isinstance(why, str) and why.strip() else None

    def keep(s):
        r = s["rounds"][n - 1]
        if r.get("vote"):
            raise RoundError("Round %d has its vote" % n)
        r.update(vote=kind, why=text, voted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    nearly_store.update_session(shoot, session_id, keep)
    return reveal(shoot, session_id, n)


def set_round_outcome(shoot, session_id, n, kind, on, note):
    """Turn an outcome of a voted round on or off; the round's outcomes."""
    import critics_store
    import nearly_store
    from datetime import datetime, timezone
    _, rnd = _the_round(shoot, session_id, n)
    if kind not in critics_store.OUTCOMES:
        raise RoundError("Unknown outcome: %s" % kind, 400)
    if not rnd.get("vote"):
        raise RoundError("Vote first")
    text = note.strip()[:critics_store.NOTE_CAP] if isinstance(note, str) and note.strip() else None

    def keep(s):
        r = s["rounds"][n - 1]
        kept = [o for o in r.get("outcomes") or [] if o.get("kind") != kind]
        if on:
            kept.append({"kind": kind, "note": text, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        r["outcomes"] = kept
    return nearly_store.update_session(shoot, session_id, keep)["rounds"][n - 1]["outcomes"]


def _medians(shoot, rnd, threshold):
    import critics_store
    out = {}
    for side in ("pick", "challenger"):
        review_id = (rnd.get("reviews") or {}).get(side)
        found = critics_store.review(shoot, review_id) if review_id else None
        uses = critics.compare(found.get("critics") or [], threshold)["uses"] if found else []
        out[side] = uses[0]["median"] if uses else None
    return out


def session_view(shoot, session_id):
    """The session's rounds (a round's frames named only once it has its vote, with the critics' medians), its tally,
    how often the critics leaned to the other frame, the shoot's tally and its earlier sessions."""
    import nearly_store
    session = nearly_store.session(shoot, session_id)
    if session is None:
        raise RoundError("No such session in this shoot", 404)
    threshold = critics_run.settings()["critics_threshold"]
    rounds, leaned = [], {"other": 0, "of": 0}
    for i, r in enumerate(session["rounds"], 1):
        row = {"round": i, "state": "skipped" if r.get("skipped") else ("voted" if r.get("vote") else
                                                                         ("shown" if r.get("challenger") else "waiting")),
               "skipped": r.get("skipped")}
        if r.get("vote"):
            medians = _medians(shoot, r, threshold)
            row.update(vote=r["vote"], why=r.get("why"), pick=os.path.basename(r["pick"]["show"]),
                       pick_path=r["pick"]["show"], challenger=os.path.basename(r["challenger"]),
                       challenger_path=r["challenger"], medians=medians)
            if medians["pick"] is not None and medians["challenger"] is not None:
                leaned["of"] += 1
                leaned["other"] += medians["challenger"] > medians["pick"]
        rounds.append(row)
    every = nearly_store.sessions(shoot)
    earlier = [{"id": s["id"], "created_at": s.get("created_at"), "use": (s.get("use") or {}).get("name"),
                "tally": nearly_store.tally(s.get("rounds") or [])} for s in every if s["id"] != session_id]
    return {"id": session["id"], "shoot": shoot, "use": session["use"], "created_at": session.get("created_at"),
            "rounds": rounds, "tally": nearly_store.tally(session["rounds"]), "critics_leaned": leaned,
            "shoot_tally": nearly_store.tally([r for s in every for r in s.get("rounds") or []]),
            "earlier": earlier, "spent": session.get("spent", 0), "stopped_at_cap": session.get("stopped_at_cap", False)}
