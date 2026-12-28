"""The portfolio review: running one — measuring bursts (locally and with one inexpensive look), the pattern, the
exceptions with the three critics and a contrast line, the field exercise, the review kept. See portfolio.py."""

import io
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import ai_keys
import critics
import critics_run
import critics_shots
import nearly_run
import portfolio
import portfolio_store


def _small(jpeg, edge):
    """The rendition (sRGB, no metadata) at ``edge`` px on its long side, as JPEG bytes."""
    from PIL import Image
    img = Image.open(io.BytesIO(jpeg))
    img.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    img.info = {}
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


class TraitsCache:
    """A folder's measurements, read once: found by picture (the rendition hash) or by file (its path, size and
    modification time: no preview to extract); new ones kept together (``flush``)."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.by_hash = portfolio_store.load_traits(folder)
        self.by_file = {(r.get("path"), tuple(r.get("stat") or ())): r for r in self.by_hash.values() if r.get("path")}
        self.new = {}

    @staticmethod
    def _usable(record, local):
        return bool(record and record.get("seen") and (record.get("local") or not local))

    def by_path(self, path, local):
        try:
            st = os.stat(path)
        except OSError:
            return None
        found = self.by_file.get((os.path.relpath(path, self.folder), (st.st_size, st.st_mtime_ns)))
        return found if self._usable(found, local) else None

    def by_picture(self, h, local):
        found = self.by_hash.get(h)
        return found if self._usable(found, local) else None

    def local_of(self, path, h):
        """The pixel measures kept for this file or picture, even without the look (the cap stopped it)."""
        try:
            st = os.stat(path)
            found = self.by_file.get((os.path.relpath(path, self.folder), (st.st_size, st.st_mtime_ns)))
        except OSError:
            found = None
        found = found if found and found.get("local") else self.by_hash.get(h)
        return (found or {}).get("local")

    def add(self, path, h, record):
        try:
            st = os.stat(path)
            record = dict(record, path=os.path.relpath(path, self.folder), stat=[st.st_size, st.st_mtime_ns])
        except OSError:
            pass
        with self.lock:
            self.by_hash[h] = dict(record, hash=h)
            if record.get("path"):
                self.by_file[(record["path"], tuple(record["stat"]))] = self.by_hash[h]
            self.new[h] = record

    def flush(self):
        """Keep what's new; a write that fails puts it back (kept with the next flush) and raises."""
        with self.lock:
            new, self.new = self.new, {}
        if not new:
            return
        try:
            portfolio_store.keep_traits(self.folder, new)
        except Exception:
            with self.lock:
                for h, record in new.items():
                    self.new.setdefault(h, record)
            raise


def measure(path, folder, settings, budget, local=True, cache=None):
    """One burst's (or portfolio frame's) measurement: its camera preview's local traits (``local``) and one blind look
    by the inexpensive model (Settings' chooser, else the fast model of the first provider with a key), kept in
    ``folder``'s traits.json by the picture's hash (``cache``: a TraitsCache the caller flushes; without one it's kept at
    once). {"hash", "local", "seen", "error", "model", "cost", "cached"}. A look that fails, is invalid or is stopped by
    the cap leaves "seen" None (asked again next time)."""
    own = cache is None
    cache = cache or TraitsCache(folder)
    found = cache.by_path(path, local)
    if found:
        return dict(found, cost=0.0, cached=True)
    lib = ai_keys.cloud_lib()
    try:
        shot, = critics_shots.shots_for([path])
        rendition = critics_shots.rendition(shot, "camera_preview", False)
    except (critics_shots.NoRendition, ValueError, OSError) as exc:
        return {"hash": None, "local": None, "seen": None, "error": str(exc), "model": None, "cost": 0.0,
                "cached": False}
    h = rendition["hash"]
    found = cache.by_picture(h, local)
    if found:
        return dict(found, cost=0.0, cached=True)
    small = _small(rendition["jpeg"], portfolio.SEEN_EDGE)
    known = cache.local_of(path, h) if local else None                 # (measured before the cap stopped the look)
    record = {"local": (known or portfolio.local_traits(small)) if local else None, "seen": None, "error": None,
              "model": None,
              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    cost = 0.0
    model = nearly_run.chooser_model(settings)
    if model is None:
        record["error"] = "no key for the look"
    else:
        record["model"] = model
        each = nearly_run._chooser_estimate(model, 1)
        refused = budget.start(each)
        if refused:
            record["error"] = refused
        else:
            key = ai_keys.get(lib.parse_id(model)[0])
            try:
                out = lib.ask(model, key, [small], portfolio.seen_prompt(), schema=portfolio.seen_schema(),
                              max_tokens=1024, purpose="annotate")
                cost = critics_run.actual_cost(model, out["usage"])
                record["seen"] = portfolio.validate_seen(out["json"])
            except lib.CloudError as exc:
                cost = critics_run._billed(model, exc)[1]  # (an answer that wasn't JSON is billed all the same)
                record["error"] = lib.scrub(str(exc), key)
            except critics.InvalidAnswer as exc:
                record["error"] = "invalid answer: %s" % exc
            finally:
                budget.end(each, cost)
    cache.add(path, h, record)            # (without the look, kept for its pixel measures: the look is asked next time)
    if own:
        cache.flush()
    return dict(record, hash=h, cost=cost, cached=False)


def _contrast_estimate(model):
    lib = ai_keys.cloud_lib()
    image = (lib.MODELS.get(model) or {}).get("image_tokens", 1600)
    price_in, price_out = lib.price_on(model)
    return ((2 * image + 600) * price_in + 600 * price_out) / 1e6


def contrast(kept_path, other_path, use_texts, settings, budget, rng=None, folder=None):
    """What the usual pick does better and what the exception offers instead: one request to the first critic with a
    key, both camera previews blind (labelled Picture A and B at random, no names), the answer mapped back and, with
    ``folder``, kept in its traits.json (the same two pictures, model and use: asked once).
    {"better", "offers", "model", "cost"}, or {"fallback": why}."""
    import random
    lib = ai_keys.cloud_lib()
    critic = next((c for c in critics_run.critics_for(settings) if c["key"]), None)
    if critic is None:
        return {"fallback": "no key for a critic"}
    try:
        pictures = [critics_shots.rendition(s, "camera_preview", False)["jpeg"]
                    for s in critics_shots.shots_for([kept_path, other_path])]
    except critics_shots.NoRendition as exc:
        return {"fallback": str(exc)}
    except Exception as exc:              # noqa: BLE001 - an unreadable frame: no contrast, the review goes on
        return {"fallback": "a frame couldn't be read (%s)" % exc.__class__.__name__}
    if len(pictures) != 2:
        return {"fallback": "the two frames are one shot"}
    model = critic["model"]
    label = (lib.MODELS.get(model) or {}).get("label", model)
    ident = portfolio_store.contrast_key(pictures[0], pictures[1], model, critics.brief_hash(use_texts[:1]))
    if folder:
        found = portfolio_store.contrast_cached(folder, ident)
        if found:
            return {"better": found["better"], "offers": found["offers"], "model": model, "label": label, "cost": 0.0,
                    "cached": True}
    kept_first = (rng or random.SystemRandom()).random() < 0.5
    a, b = (pictures[0], pictures[1]) if kept_first else (pictures[1], pictures[0])
    each, cost = _contrast_estimate(model), 0.0
    refused = budget.start(each)
    if refused:
        return {"fallback": refused}
    key = ai_keys.get(critic["provider"])
    try:
        out = lib.ask(model, key, [("Picture A:", a), ("Picture B:", b)], portfolio.contrast_prompt(use_texts),
                      schema=portfolio.contrast_schema(), max_tokens=1024, purpose="annotate")
        cost = critics_run.actual_cost(model, out["usage"])
        a_better, b_offers = portfolio.validate_contrast(out["json"])
    except lib.CloudError as exc:
        cost = critics_run._billed(model, exc)[1]          # (an answer that wasn't JSON is billed all the same)
        return {"fallback": lib.scrub(str(exc), key), "model": model, "cost": cost}
    except critics.InvalidAnswer as exc:
        return {"fallback": "invalid answer: %s" % exc, "model": model, "cost": cost}
    finally:
        budget.end(each, cost)
    kept_letter = "A" if kept_first else "B"
    a_better, b_offers = portfolio.unletter(a_better, kept_letter), portfolio.unletter(b_offers, kept_letter)
    better, offers = (a_better, b_offers) if kept_first else (b_offers, a_better)
    if folder:
        try:
            portfolio_store.keep_contrast(folder, ident, {"better": better, "offers": offers, "model": model})
        except portfolio_store.StoreError:
            pass
    return {"better": better, "offers": offers, "model": model, "label": label, "cost": cost}



# ---------------------------------------------------------------------------
# A review: its plan, estimate, scoring and run
# ---------------------------------------------------------------------------

MEASURE_WORKERS = 4
FLUSH_EVERY = 50
LEFT_OUT = "the exceptions were left out at the cap"


def _portfolio_folder(path):
    """A folder named portfolio in the opened folder or its parent."""
    for base in (path, os.path.dirname(path)):
        candidate = os.path.join(base, "portfolio")
        if os.path.isdir(candidate):
            return candidate
    return None


def portfolio_frames(folder):
    """The portfolio folder's own finished frames: its top-level photos, not a contact sheet."""
    if not folder:
        return []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if not n.startswith(".") and n.lower().endswith(portfolio._PHOTO_EXT)
            and not n.lower().startswith("contact_sheet") and os.path.isfile(os.path.join(folder, n))]


FACTS_TTL = 1800            # seconds a shoot's facts may serve the setup dialog (while its fingerprint holds)
_FACTS = {}
_facts_lock = threading.Lock()


def _remembered(key, make):
    """make(), remembered for FACTS_TTL under ``key`` (the dialog's ticks ask again within seconds)."""
    with _facts_lock:
        hit = _FACTS.get(key)
        if hit and time.time() - hit[0] < FACTS_TTL:
            return hit[1]
    value = make()
    with _facts_lock:
        _FACTS[key] = (time.time(), value)
    return value


def forget(shoots):
    """Forget what was remembered about ``shoots`` (after scoring or a review: their facts have changed)."""
    gone = set(shoots)
    with _facts_lock:
        for key in [k for k in _FACTS if k[1] in gone]:
            del _FACTS[key]


def _years(paths):
    """[first, last] year the portfolio frames were taken (their EXIF), or None."""
    if not paths:
        return None
    stamp = []
    for p in paths:
        try:
            st = os.stat(p)
            stamp.append((p, st.st_mtime_ns, st.st_size))
        except OSError:
            stamp.append((p, None, None))
    return _remembered(("years", tuple(stamp)), lambda: _read_years(paths))


def _read_years(paths):
    try:
        from exiftool_service import get_service
        rows = get_service().json(paths, ["-DateTimeOriginal", "-CreateDate"], timeout=60)
    except Exception:                    # noqa: BLE001 - the years are a caption
        return None
    years = []
    for row in rows:
        when = str(row.get("DateTimeOriginal") or row.get("CreateDate") or "")
        if len(when) >= 4 and when[:4].isdigit() and when[:4] != "0000":
            years.append(int(when[:4]))
    return [min(years), max(years)] if years else None


def plan_review(body, normalize=os.path.abspath):
    """The review ``body`` asks for: {path, shoots?, include_rejects?, uses?, usual_use?, gap?, bits?, library?}
    checked. critics_run.PlanError."""
    if not isinstance(body, dict) or not isinstance(body.get("path"), str) or not body["path"]:
        raise critics_run.PlanError("Open a folder first")
    path = normalize(body["path"])
    if not os.path.isdir(path):
        raise critics_run.PlanError("Not found: %s" % os.path.basename(path))
    available = portfolio.shoots_under(path)
    if not available:
        raise critics_run.PlanError("No shoots here (a shoot holds originals/ and processed/)")
    chosen = body.get("shoots")
    if chosen is None:
        shoots = available
    else:
        if not isinstance(chosen, list) or not all(isinstance(c, str) for c in chosen):
            raise critics_run.PlanError("The shoots are a list of folders")
        wanted = {normalize(c) for c in chosen}
        shoots = [sh for sh in available if sh in wanted]
        if not shoots:
            raise critics_run.PlanError("Tick at least one shoot")
    s = critics_run.settings()
    uses = body.get("uses") if body.get("uses") is not None else s["critics_uses"]
    if not isinstance(uses, list) or not all(isinstance(u, str) for u in uses) or "brief" in uses:
        raise critics_run.PlanError("Choose the uses for the exceptions")
    try:
        texts = critics.rubric(uses, s["critics_rubric"], None)
    except ValueError as exc:
        raise critics_run.PlanError(str(exc)) from None
    if not texts:
        raise critics_run.PlanError("Choose at least one use for the exceptions")
    usual = portfolio.usual_use(shoots, [_remembered(("exports", sh), lambda sh=sh: portfolio.export_counts(sh))
                                         for sh in shoots])
    given = body.get("usual_use")
    if given:
        use = critics.USES.get(given) if isinstance(given, str) else None
        if not use or not use["enabled"]:
            raise critics_run.PlanError("Your usual use is one of the critics' uses")
        if given != usual["use"]:
            usual = {"use": given, "why": "your choice"}
    gap, bits = body.get("gap", 5), body.get("bits", 10)
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not 0 <= gap <= 3600:
        raise critics_run.PlanError("The gap is 0 to 3600 seconds")
    if isinstance(bits, bool) or not isinstance(bits, int) or not 0 <= bits <= 64:
        raise critics_run.PlanError("The similarity is 0 to 64 bits")
    library = body.get("library") if isinstance(body.get("library"), str) and body.get("library") else None
    return {"path": path, "shoots": shoots, "available": available, "uses": [t["id"] for t in texts],
            "texts": texts, "usual_use": usual, "gap": gap, "bits": bits,
            "include_rejects": bool(body.get("include_rejects")), "library": library, "settings": s,
            "critics": critics_run.critics_for(s), "portfolio": _portfolio_folder(path)}


def _camera_folders(plan):
    """[(shoot, camera folder, its photos, from _rejects/)] of the chosen shoots."""
    return [(shoot, folder, items, rejects) for shoot in plan["shoots"]
            for folder, items, rejects in portfolio.camera_groups(shoot, plan["include_rejects"])]


def _unprepared(folder, items):
    import cull
    try:
        return cull.unprepared(folder, items)
    except Exception:                    # noqa: BLE001 - exiftool failed: scored when asked
        return []


def _exports(shoot):
    full = os.path.join(shoot, "processed", "photos", "exports", "full")
    try:
        return sum(1 for n in os.listdir(full) if n.lower().endswith(portfolio._PHOTO_EXT))
    except OSError:
        return 0


def _fingerprint(shoot, folders):
    """What changes when a shoot gets exports or scores (its exports folder, each camera folder's cull.json)."""
    out = []
    for p in [os.path.join(shoot, "processed", "photos", "exports", "full")] + [
            os.path.join(f, ".photoshell", "cull.json") for f in folders]:
        try:
            st = os.stat(p)
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


COUNT_INLINE = 2000         # shots: counted within the estimate's request; more by a job (reading every frame's EXIF
                            # takes minutes on a Windows drive the first time after PhotoShell starts)


def _facts(plan, shoot):
    """What the setup dialog shows of one shoot, worked out once and remembered for its ticks while its fingerprint
    holds: {"frames" (shots: a RAW beside its JPG is one), "exports", "unscored", "bursts" (None until counted:
    _count), "to_measure" (bursts not measured before)}."""
    import cull
    key = ("facts", shoot, plan["gap"], plan["bits"], plan["include_rejects"], plan["library"])
    with _facts_lock:
        hit = _FACTS.get(key)
    if hit and time.time() - hit[0] < FACTS_TTL and _fingerprint(shoot, hit[1]["folders"]) == hit[1]["fingerprint"]:
        return hit[1]
    groups = portfolio.camera_groups(shoot, plan["include_rejects"])
    folders = [folder for folder, _, _ in groups]
    facts = {"folders": folders, "fingerprint": _fingerprint(shoot, folders), "exports": _exports(shoot),
             "frames": sum(len(cull.pair_shots([i["path"] for i in items])) for _, items, rejects in groups
                           if not rejects),
             "unscored": sum(len(_unprepared(folder, items)) for folder, items, _ in groups),
             "groups": groups, "bursts": None, "to_measure": None}
    with _facts_lock:
        _FACTS[key] = (time.time(), facts)
    return facts


def _count(plan, shoot):
    """The shoot's facts with its bursts counted (the Cull's scores, its picks: each frame's EXIF is read)."""
    facts = _facts(plan, shoot)
    if facts["bursts"] is None and not facts["unscored"]:
        bursts = portfolio.bursts_of(shoot, plan["gap"], plan["bits"], plan["include_rejects"], plan["library"],
                                     groups=facts["groups"])
        cache = TraitsCache(shoot)
        to_measure = sum(1 for b in bursts if not cache.by_path(b["rep"], True))
        with _facts_lock:
            facts.update(bursts=bursts, to_measure=to_measure)
    return facts


def count_review(plan, hooks):
    """Count the chosen shoots' bursts (a job, for the setup dialog: then its estimate is immediate)."""
    todo = [sh for sh in plan["shoots"] if _facts(plan, sh)["bursts"] is None and not _facts(plan, sh)["unscored"]]
    for k, shoot in enumerate(todo):
        if hooks.cancelled():
            return "cancelled"
        hooks.progress({"stage": "counting", "done": k, "of": len(todo)})
        hooks.log("Counting the bursts in %s\n" % os.path.basename(shoot))
        _count(plan, shoot)
    return "done"


def _bursts(plan):
    out = []
    for shoot in plan["shoots"]:
        out += portfolio.bursts_of(shoot, plan["gap"], plan["bits"], plan["include_rejects"], plan["library"])
    return out


def _compared(bursts):
    shoots = {b["shoot"] for b in bursts if b["kept"]}
    return [b for b in bursts if b["shoot"] in shoots]


def _asked(plan):
    return [c for c in plan["critics"] if c["key"]]


def _exceptions_estimate(plan, pool):
    """Roughly what the exceptions cost (an upper bound: answers given before aren't subtracted): the shortlist's
    size × the critics' round-1 requests, and a contrast each."""
    n = len(portfolio.shortlist(pool, {}, [], plan["usual_use"]["use"], plan["bits"], uses=plan["uses"]))
    asked = _asked(plan)
    if not n or not asked:
        return 0.0
    social = "social" in plan["uses"]
    prompt = critics.round1_prompt(plan["texts"], 6048, 4032, social)
    per_shot = sum(critics_run.request_estimate(c["model"], prompt, len(plan["uses"]), social) for c in asked)
    return n * per_shot + min(n, portfolio.EXCEPTIONS_MOST) * _contrast_estimate(asked[0]["model"])


def estimate_review(plan):
    """{"shoots": [{"path", "name", "frames", "exports", "unscored", "bursts", "kept"}], "unscored", "bursts" (to
    measure: in the shoots with something kept), "kept", "not_compared" (names), "measure_cost", "exceptions_cost",
    "cap", "usual_use", "uses", "chooser", "providers", "portfolio", "consent"}; bursts and costs None while frames
    are unscored (a burst needs the Cull's look). A shoot's facts are remembered for the dialog's ticks."""
    lib = ai_keys.cloud_lib()
    s = plan["settings"]
    facts = {sh: _facts(plan, sh) for sh in plan["shoots"]}
    rows = []
    for sh in plan["shoots"]:
        f = facts[sh]
        rows.append({"path": sh, "name": os.path.basename(sh), "frames": f["frames"], "exports": f["exports"],
                     "unscored": f["unscored"], "bursts": len(f["bursts"]) if f["bursts"] is not None else None,
                     "kept": sum(1 for b in f["bursts"] if b["kept"]) if f["bursts"] is not None else None})
    frames = portfolio_frames(plan["portfolio"])
    chooser = nearly_run.chooser_model(s)
    out = {"shoots": rows, "available": plan["available"], "unscored": sum(r["unscored"] for r in rows),
           "bursts": None, "kept": None, "not_compared": None, "measure_cost": None, "exceptions_cost": None,
           "cap": s["portfolio_cap"], "usual_use": plan["usual_use"], "uses": plan["uses"],
           "chooser": (lib.MODELS.get(chooser) or {}).get("label", chooser) if chooser else None,
           "providers": plan["critics"], "consent": bool(s["critics_consent"]),
           "portfolio": {"frames": len(frames), "years": _years(frames)} if frames else None}
    if out["unscored"]:
        return out
    todo = [sh for sh in plan["shoots"] if facts[sh]["bursts"] is None]
    if todo and sum(facts[sh]["frames"] for sh in todo) > COUNT_INLINE:
        out["to_count"] = [os.path.basename(sh) for sh in todo]       # (the app counts them in a job)
        return out
    facts = {sh: _count(plan, sh) for sh in plan["shoots"]}
    rows = [dict(r, bursts=len(facts[r["path"]]["bursts"]), kept=sum(1 for b in facts[r["path"]]["bursts"] if b["kept"]))
            for r in rows]
    out["shoots"] = rows
    compared = [sh for sh in plan["shoots"] if any(b["kept"] for b in facts[sh]["bursts"])]
    pool = [b for sh in compared for b in facts[sh]["bursts"]]
    pf = TraitsCache(plan["portfolio"]) if frames else None
    todo = sum(facts[sh]["to_measure"] for sh in compared) + sum(1 for f in frames if not pf.by_path(f, False))
    each = nearly_run._chooser_estimate(chooser, 1) if chooser else 0.0
    out.update(bursts=len(pool), kept=sum(1 for b in pool if b["kept"]),
               not_compared=[os.path.basename(sh) for sh in plan["shoots"] if sh not in compared],
               measure_cost=round(todo * each, 4) if pool else 0.0,
               exceptions_cost=round(_exceptions_estimate(plan, pool), 4))
    return out


def prepare_review(plan, hooks, score=None):
    """Score the chosen shoots' frames (the Cull's scores; ``score(folder, hooks)``: the app's, which waits for the
    Cull's own scoring and can be stopped; else the engine directly). Free: it writes only the Cull's cull.json."""
    try:
        for _, folder, items, _ in _camera_folders(plan):
            if hooks.cancelled():
                return "cancelled"
            if score is not None:
                score(folder, hooks)
            else:
                todo = _unprepared(folder, items)
                if todo:
                    nearly_run._score(folder, todo, hooks)
        return "cancelled" if hooks.cancelled() else "done"
    finally:
        forget(plan["shoots"])


class _CriticsHooks:
    """The exceptions' critics run inside the review's job: its log and cancel are the job's; its result is kept."""

    def __init__(self, hooks, step):
        self.hooks, self.step, self.value = hooks, step, None

    def log(self, text):
        self.hooks.log(text)

    def progress(self, value):
        self.hooks.progress({"stage": "exceptions", "step": self.step, "critics": value})

    def result(self, value):
        self.value = value

    def cancelled(self):
        return self.hooks.cancelled()


def _measure_all(plan, bursts, frames, budget, hooks):
    """Measure the bursts' representatives and the portfolio frames ({path: record}); kept as they come. A frame that
    can't be measured (whatever the reason) is missing from the report, never the end of it."""
    s = plan["settings"]
    caches = {}
    work = [(b["rep"], b["shoot"], True) for b in bursts] + [(f, plan["portfolio"], False) for f in frames]
    for _, folder, _ in work:
        if folder not in caches:
            caches[folder] = TraitsCache(folder)
    lock, state = threading.Lock(), {"done": 0, "asked": 0, "cached": 0, "missing": 0, "unkept": False}
    out = {}

    def flush(final):
        for c in caches.values():
            try:
                c.flush()
            except Exception as exc:     # noqa: BLE001 - kept with the next flush (a file held by another program)
                with lock:
                    first, state["unkept"] = not state["unkept"], True
                if first or final:
                    hooks.log("Some measurements couldn't be kept %s: %s can't be written (%s)\n" % (
                        "yet" if not final else "", os.path.basename(c.folder),
                        getattr(exc, "strerror", None) or exc.__class__.__name__))

    def one(item):
        path, folder, local = item
        if hooks.cancelled():
            return
        try:
            record = measure(path, folder, s, budget, local=local, cache=caches[folder])
        except Exception as exc:         # noqa: BLE001 - one frame's trouble: missing from the report
            record = {"hash": None, "local": None, "seen": None, "cached": False,
                      "error": "couldn't be measured (%s)" % exc.__class__.__name__}
            hooks.log("%s: %s\n" % (os.path.basename(path), record["error"]))
        with lock:
            out[path] = record
            state["done"] += 1
            if record.get("cached"):
                state["cached"] += 1
            elif record.get("seen"):
                state["asked"] += 1
            if not record.get("seen"):
                state["missing"] += 1
            done = state["done"]
        hooks.progress({"stage": "measuring", "done": done, "of": len(work)})
        if done % FLUSH_EVERY == 0:
            flush(False)
            hooks.log("Measured %d of %d\n" % (done, len(work)))

    hooks.log("Measuring %d burst%s%s\n" % (len(bursts), "" if len(bursts) == 1 else "s",
                                           " and %d portfolio frames" % len(frames) if frames else ""))
    try:
        with ThreadPoolExecutor(MEASURE_WORKERS) as pool:
            list(pool.map(one, work))
    finally:
        flush(True)
    return out, state


def _scores_of(comparison, use):
    u = next((x for x in comparison.get("uses") or [] if x["purpose"] == use), None)
    return [{"provider": sc["provider"], "label": critics_run.LABELS.get(sc["provider"], sc["provider"]),
             "score": sc["score"]} for sc in (u or {}).get("scores") or []]


def _nearest_kept(item, pool):
    kept = [b for b in pool if b["kept"] and b["shoot"] == item["shoot"]]
    if not kept:
        return None
    if item.get("time") is None:
        return kept[0]
    return min(kept, key=lambda b: abs((b.get("time") or 0) - item["time"]))


def _exceptions(plan, short, pool, budget_cap, hooks):
    """The shortlist judged by the critics, classified, the best twenty set against the nearest kept frame.
    (exceptions, stopped at the cap, spent). A failure on one frame leaves that frame out (or without its contrast)."""
    s = plan["settings"]
    usual = plan["usual_use"]["use"]
    spent, stopped, judged = 0.0, False, {}
    chunks = [short[i:i + critics_run.MAX_SHOTS] for i in range(0, len(short), critics_run.MAX_SHOTS)]
    for n, chunk in enumerate(chunks):
        if hooks.cancelled():
            break
        try:
            cplan = critics_run.make_plan({"files": [c["rep"] for c in chunk], "uses": plan["uses"],
                                           "rendition": "camera_preview"})
            cplan["settings"] = dict(cplan["settings"], critics_cap=max(0.0, budget_cap - spent))
            sub = _CriticsHooks(hooks, n + 1)
            critics_run.run(cplan, sub)
        except Exception as exc:         # noqa: BLE001 - these frames aren't judged; the review goes on
            hooks.log("The critics couldn't be asked about some frames: %s\n" % exc)
            continue
        res = sub.value or {}
        spent += float(res.get("spent") or 0)
        stopped = stopped or bool(res.get("stopped_at_cap"))
        for shot in res.get("shots") or []:
            if shot and shot.get("review"):
                for f in shot.get("files") or [shot["show"]]:
                    judged[f] = shot
                judged[shot["show"]] = shot
    items = []
    for c in short:
        shot = judged.get(c["rep"])
        if not shot:
            continue
        comparison = shot["review"].get("comparison") or {}
        kind = portfolio.classify(comparison, usual, c["lacks"])
        if kind:
            items.append(dict(c, **kind, review=shot["review"].get("id"), scores=_scores_of(comparison, kind["use"]),
                              opinions=comparison.get("opinions")))
    picked = portfolio.pick_exceptions(items)
    contrast_budget = critics_run.Budget(max(0.0, budget_cap - spent), hooks.cancelled)
    for x in picked:
        kept = _nearest_kept(x, pool)
        x["kept_frame"] = kept["rep"] if kept else None
        if not kept or hooks.cancelled():
            x["fallback"] = "no kept frame in this shoot" if not kept else "cancelled"
            continue
        try:
            texts = critics.rubric([x["use"]], s["critics_rubric"], None)
            got = contrast(kept["rep"], x["rep"], texts, s, contrast_budget, folder=x["shoot"])
        except Exception as exc:         # noqa: BLE001 - this frame goes without its contrast
            got = {"fallback": "couldn't compare it with your usual pick (%s)" % exc.__class__.__name__}
        x.update({k: got.get(k) for k in ("better", "offers", "fallback")}, contrast_model=got.get("model"),
                 contrast_label=got.get("label"))
    spent += contrast_budget.spent
    stopped = stopped or contrast_budget.stopped_at_cap
    return picked, stopped, spent


def _rel(base, path):
    return os.path.relpath(path, base) if path else None


def _abs(base, rel):
    return os.path.normpath(os.path.join(base, rel)) if rel else None


_BURST_KEYS = ("shoot", "folder", "rep", "kept_frame")


def _paths(review, base, fn):
    """The review's paths, made relative to the opened folder (to keep) or absolute again (to show)."""
    out = dict(review)
    out["shoots"] = [fn(base, x) for x in review.get("shoots") or []]
    pattern = dict(review.get("pattern") or {})
    for key in ("compared", "not_compared"):
        pattern[key] = [fn(base, x) for x in pattern.get(key) or []]
    pattern["rows"] = [dict(r, pairs=[{"kept": fn(base, p["kept"]), "other": fn(base, p["other"])}
                                      for p in r.get("pairs") or []]) for r in pattern.get("rows") or []]
    out["pattern"] = pattern
    out["exceptions"] = [dict(x, **{k: fn(base, x.get(k)) for k in _BURST_KEYS},
                              frames=[fn(base, f) for f in x.get("frames") or []])
                         for x in review.get("exceptions") or []]
    if review.get("exercise"):
        out["exercise"] = dict(review["exercise"], shoot=fn(base, review["exercise"].get("shoot")))
    return out


def _dates(bursts):
    times = [b["time"] for b in bursts if b.get("time") is not None]
    if not times:
        return None
    return [datetime.fromtimestamp(t, timezone.utc).date().isoformat() for t in (min(times), max(times))]


def run_review(plan, hooks):
    """The review (a job): the bursts of the shoots with something kept measured (the cap holding back the
    exceptions' estimate), the pattern, the exceptions, the exercise; kept in the opened folder. The job's result:
    {"review": id}."""
    try:
        return _run_review(plan, hooks)
    finally:
        forget(plan["shoots"])


def _run_review(plan, hooks):
    s = plan["settings"]
    cap = float(s["portfolio_cap"])
    hooks.log("Finding the bursts in %d shoot%s\n" % (len(plan["shoots"]), "" if len(plan["shoots"]) == 1 else "s"))
    bursts = _bursts(plan)
    pool = _compared(bursts)
    frames = portfolio_frames(plan["portfolio"])
    held = _exceptions_estimate(plan, pool)
    room = cap > held
    budget = critics_run.Budget(cap - held if room else cap, hooks.cancelled)
    measured, state = _measure_all(plan, pool, frames, budget, hooks)    # (a shoot with nothing kept isn't compared)
    if hooks.cancelled():
        return "cancelled"
    traits = {path: {"local": r.get("local"), "seen": r.get("seen")} for path, r in measured.items()}
    pattern = portfolio.pattern(bursts, traits, [{"seen": measured.get(f, {}).get("seen")} for f in frames]
                                if frames else None)
    spent = budget.spent
    if budget.stopped_at_cap:
        hooks.log(budget.cap_line())
    exceptions, note, stopped = [], None, budget.stopped_at_cap
    if not room:
        note = LEFT_OUT
    elif pool:
        flagged = [(r["trait"], r["value"]) for r in pattern["rows"] if r["flag"] == "kept"]
        short = portfolio.shortlist(pool, traits, flagged, plan["usual_use"]["use"], plan["bits"], uses=plan["uses"])
        hooks.log("%d frame%s for the critics\n" % (len(short), "" if len(short) == 1 else "s"))
        exceptions, critics_stopped, critics_spent = _exceptions(plan, short, pool, cap - spent, hooks)
        spent += critics_spent
        if critics_stopped:
            stopped = True
            note = "the critics stopped at the cap: some frames weren't judged"
    if hooks.cancelled():
        return "cancelled"
    review = {"shoots": plan["shoots"], "names": [os.path.basename(x) for x in plan["shoots"]], "dates": _dates(bursts),
              "settings": {"gap": plan["gap"], "bits": plan["bits"], "include_rejects": plan["include_rejects"],
                           "uses": plan["uses"]},
              "usual_use": plan["usual_use"], "pattern": pattern,
              "portfolio": {"frames": len(frames), "years": _years(frames)} if frames else None,
              "exceptions": exceptions, "exceptions_note": note,
              "exercise": portfolio.exercise(pattern["rows"], pool, traits),
              "measured": {"asked": state["asked"], "cached": state["cached"], "missing": state["missing"]},
              "spent": round(spent, 4), "cap": cap, "stopped_at_cap": stopped,
              "measuring_stopped": budget.stopped_at_cap}
    try:
        kept = portfolio_store.add_review(plan["path"], _paths(review, plan["path"], _rel))
    except portfolio_store.StoreError as exc:
        hooks.log("The review couldn't be kept: the folder can't be written (%s)\n" % exc.strerror)
        return "failed"
    hooks.result({"review": kept["id"]})
    hooks.log("Spent about $%.2f\n" % spent)
    return "done"


def review_view(path, review_id):
    """A kept review with its paths absolute again, or None."""
    found = portfolio_store.review(path, review_id)
    return _paths(found, path, _abs) if found else None


def reviews_view(path):
    """The opened folder's reviews, newest first: what the list shows."""
    return [{"id": r["id"], "created_at": r.get("created_at"), "names": r.get("names") or [], "dates": r.get("dates"),
             "exceptions": len(r.get("exceptions") or []), "spent": r.get("spent")}
            for r in portfolio_store.reviews(path)]
