"""Asking the critics: the plan of a run, its estimate, and the run itself.

One request per critic per shot, every chosen use in it (round 1, blind: see
critics.round1_prompt). The three critics run in parallel, each provider's
shots two at a time; the picture of a shot is prepared once and the same
bytes go to all three. An answer already given to the same question (the same
picture, uses, model and prompt version, anywhere in the shoot) is reused at
no cost. Before each request the run checks the cancel and the cap: it never
starts a request when what's spent, plus what's in flight, plus this one's
estimate would pass the cap; what's done is kept. A failure or an invalid
answer is "missing" for that critic and shot. A shot's review is kept in its
shoot as soon as its critics are settled (critics_store); a shoot that can't
be written shows the review without keeping it.
"""

import copy
import hashlib
import os
import statistics
import threading
from datetime import datetime, timezone

import ai_keys
import critics
import critics_shots
import critics_store
import user_settings

PROVIDERS = ("anthropic", "openai", "google")
LABELS = {"anthropic": "Claude", "openai": "GPT", "google": "Gemini"}
DEFAULT_MODELS = {"anthropic": "cloud:anthropic/claude-opus-5-6", "openai": "cloud:openai/gpt-5.5",
                  "google": "cloud:google/gemini-3.1-pro-preview"}
MAX_SHOTS = 20
PER_PROVIDER = 2                  # requests in flight per provider
# Estimate assumptions: image tokens at high detail (Anthropic and OpenAI: cloud_models.json's measured
# image_tokens; Google MEDIA_RESOLUTION_HIGH: 1120), +300 for the feed-size copy; output including
# reasoning: 1500 + 450 a use. Replaced by the median actual cost once a shoot has 3 answers to go by.
GOOGLE_HIGH_IMAGE_TOKENS = 1120
FEED_TOKENS = 300
OUTPUT_BASE = 1500
OUTPUT_PER_USE = 450
EVIDENCE_AFTER = 3


class PlanError(ValueError):
    """The request can't be run as asked (the message says why)."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def settings():
    s = user_settings.load()
    return {k: s[k] for k in user_settings.CRITICS_DEFAULTS}


def models(s):
    return {p: (s.get("critics_models") or {}).get(p) or DEFAULT_MODELS[p] for p in PROVIDERS}


def critics_for(s):
    """[{"provider", "label", "model", "model_label", "key"}] in provider order."""
    lib = ai_keys.cloud_lib()
    return [{"provider": p, "label": LABELS[p], "model": m, "model_label": (lib.MODELS.get(m) or {}).get("label", m),
             "key": bool(ai_keys.get(p))} for p, m in models(s).items()]


# ---------------------------------------------------------------------------
# The plan of a run (shared by the estimate and the run)
# ---------------------------------------------------------------------------

def make_plan(body, normalize=os.path.abspath):
    """The run ``body`` asks for: {"files", "uses", "brief", "rendition", "round2"} checked. PlanError."""
    if not isinstance(body, dict):
        raise PlanError("Send the photos and the uses")
    files = [normalize(f) for f in body.get("files") or [] if isinstance(f, str)]
    if not files:
        raise PlanError("Pick a photo for the critics")
    missing = [f for f in files if not os.path.isfile(f)]
    if missing:
        raise PlanError("Not found: %s" % ", ".join(os.path.basename(f) for f in missing[:3]))
    kind = body.get("rendition") or "camera_preview"
    if kind not in ("camera_preview", "finished_edit"):
        raise PlanError("The picture is camera_preview or finished_edit")
    round2 = body.get("round2") or "none"
    if round2 not in ("none", "flagged"):
        raise PlanError("round2 is none or flagged")
    s = settings()
    brief = None
    if body.get("brief"):
        brief = next((b for b in s["critics_briefs"] if b["name"] == body["brief"]), None)
        if brief is None:
            raise PlanError("No saved brief called %s" % body["brief"])
    uses = body.get("uses")
    if not isinstance(uses, list) or not all(isinstance(u, str) for u in uses):
        raise PlanError("Choose at least one use")
    try:
        texts = critics.rubric(uses, s["critics_rubric"], brief)
    except ValueError as exc:
        raise PlanError(str(exc)) from None
    if not texts:
        raise PlanError("Choose at least one use")
    if len(files) > MAX_SHOTS * 4:
        raise PlanError("Pick %d or fewer" % MAX_SHOTS)
    shots = critics_shots.shots_for(files)
    if len(shots) > MAX_SHOTS:
        raise PlanError("Pick %d or fewer" % MAX_SHOTS)
    ids = [t["id"] for t in texts]
    return {"shots": shots, "texts": texts, "ids": ids, "brief": brief, "kind": kind, "social": "social" in ids,
            "round2": round2, "settings": s, "critics": critics_for(s), "brief_hash": critics.brief_hash(texts)}


def picture(plan, shot, cache):
    """(rendition, fallback): the picture judged for ``shot``; a shot asked for its finished edit
    without one is judged on its camera preview (fallback: the reason). NoRendition when neither."""
    try:
        return critics_shots.rendition(shot, plan["kind"], plan["social"], cache), None
    except critics_shots.NoRendition as exc:
        if plan["kind"] != "finished_edit":
            raise
        return critics_shots.rendition(shot, "camera_preview", plan["social"], cache), str(exc)


# ---------------------------------------------------------------------------
# Cost
# ---------------------------------------------------------------------------

def request_estimate(model, prompt, uses, social, shoot=None):
    """USD for one round-1 request (the shoot's median actual cost for this model and number of uses
    when it has at least 3 answers to go by)."""
    if shoot:
        known = critics_store.costs(shoot, model, uses)
        if len(known) >= EVIDENCE_AFTER:
            return statistics.median(known)
    lib = ai_keys.cloud_lib()
    provider = lib.parse_id(model)[0]
    image = GOOGLE_HIGH_IMAGE_TOKENS if provider == "google" else (lib.MODELS.get(model) or {}).get(
        "image_tokens", 1600)
    schema = len(str(critics.round1_schema(["x"] * max(1, uses)))) // 4
    tokens_in = image + (FEED_TOKENS if social else 0) + len(prompt) // 4 + schema
    tokens_out = OUTPUT_BASE + OUTPUT_PER_USE * uses
    price_in, price_out = lib.price_on(model)
    return (tokens_in * price_in + tokens_out * price_out) / 1e6


def actual_cost(model, usage):
    price_in, price_out = ai_keys.cloud_lib().price_on(model)
    return ((usage.get("input") or 0) * price_in + (usage.get("output") or 0) * price_out) / 1e6


def estimate(plan):
    """{"shots": [{"show", "rendition", "reason"}], "requests": {"new", "cached"}, "cost", "cap",
    "providers", "round2_max"}: what a run would ask, and roughly what it costs."""
    cache = {}
    asked = [c for c in plan["critics"] if c["key"]]
    shots, new, cached, cost, round2 = [], 0, 0, 0.0, 0.0
    for shot in plan["shots"]:
        try:
            rendition, fallback = picture(plan, shot, cache)
        except critics_shots.NoRendition as exc:
            shots.append({"show": shot["show"], "rendition": None, "reason": str(exc)})
            continue
        shots.append({"show": shot["show"], "rendition": rendition["kind"], "reason": fallback})
        prompt = critics.round1_prompt(plan["texts"], rendition["width"], rendition["height"], plan["social"])
        for critic in asked:
            if critics_store.cached(shot["shoot"], rendition["hash"], plan["brief_hash"], critic["model"],
                                    version_of(critic["model"])):
                cached += 1
                continue
            new += 1
            each = request_estimate(critic["model"], prompt, len(plan["ids"]), plan["social"], shot["shoot"])
            cost += each
            round2 += len(plan["ids"]) * round2_request_estimate(critic["model"])
    return {"shots": shots, "requests": {"new": new, "cached": cached}, "cost": cost,
            "cap": plan["settings"]["critics_cap"], "providers": plan["critics"], "round2_max": round(round2, 4),
            "unread": sum(1 for s in plan["shots"] if s.get("unread"))}


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

class JobHooks:
    """The run's view of its job: log lines, progress, the result as it grows, the cancel."""

    def __init__(self, job_manager, job_id):
        self.jobs, self.job_id = job_manager, job_id

    def log(self, text):
        self.jobs.append(self.job_id, text)

    def progress(self, value):
        self.jobs.update(self.job_id, progress=value)

    def result(self, value):
        self.jobs.update(self.job_id, result=value)

    def cancelled(self):
        return self.jobs.cancel_requested(self.job_id)


class Budget:
    """The run's spending: it never starts a request when what's spent, plus what's in flight, plus this
    one's estimate would pass the cap; once one is refused, no further request starts."""

    def __init__(self, cap, cancelled):
        self.cap, self.cancelled = float(cap), cancelled
        self.lock = threading.Lock()
        self.spent = self.inflight = 0.0
        self.made = self.refused = 0
        self.stopped_at_cap = False

    def start(self, each):
        """None to go ahead (``each`` is then in flight), else why not ("cancelled", "stopped at the cap")."""
        with self.lock:
            if self.cancelled():
                return "cancelled"
            if self.stopped_at_cap or self.spent + self.inflight + each > self.cap + 1e-9:
                self.stopped_at_cap = True
                self.refused += 1
                return "stopped at the cap"
            self.inflight += each
            self.made += 1
            return None

    def end(self, each, cost):
        with self.lock:
            self.inflight -= each
            self.spent += cost

    def cap_line(self):
        return "stopped at the $%.2f cap: %d of %d requests made\n" % (self.cap, self.made, self.made + self.refused)


def _rel(shoot, path):
    return os.path.relpath(path, shoot)


def _request():
    """The request settings the three critics are asked with, as the client sends them."""
    lib = ai_keys.cloud_lib()
    return {"purpose": "critics", "reasoning": lib.CRITICS_REASONING, "image_detail": lib.CRITICS_IMAGE_DETAIL,
            "max_tokens": lib.CRITICS_MAX_TOKENS}


def version_of(model):
    """The version a critic's answer is kept under (critics.prompt_version: the request settings and the model's
    thinking level)."""
    params = (ai_keys.cloud_lib().MODELS.get(model) or {}).get("params") or {}
    return critics.prompt_version(model, _request(), params.get("critics_thinking_level"))


def _billed(model, exc):
    """(usage, cost) of a failed request that was billed anyway (an answer that wasn't the JSON asked for)."""
    usage = getattr(exc, "usage", None)
    return usage, (actual_cost(model, usage) if usage else 0.0)


def _entry(critic, status, error=None, answers=None, usage=None, cost=0.0):
    return {"provider": critic["provider"], "model": critic["model"], "round": 1, "at": _now(), "status": status,
            "error": error, "answers": answers or [], "usage": usage, "cost": cost, "settings": _request(),
            "prompt_version": version_of(critic["model"])}


class _Run:
    def __init__(self, plan, hooks):
        self.plan, self.hooks = plan, hooks
        self.lock = threading.Lock()
        self.asked = [c for c in plan["critics"] if c["key"]]
        self.left_out = [{"provider": c["provider"], "reason": "no key"} for c in plan["critics"] if not c["key"]]
        self.budget = Budget(plan["settings"]["critics_cap"], hooks.cancelled)
        self.reused = 0
        self.kept = True
        self.cache = {}
        self.prepared = {}
        self.prep_locks = [threading.Lock() for _ in plan["shots"]]
        self.entries = [{} for _ in plan["shots"]]
        self.shots = [None] * len(plan["shots"])
        self.done = {c["provider"]: 0 for c in self.asked}

    # -- the picture of a shot, prepared once for its three critics --
    def prepare(self, i):
        with self.prep_locks[i]:
            if i not in self.prepared:
                shot = self.plan["shots"][i]
                try:
                    rendition, fallback = picture(self.plan, shot, self.cache)
                    prompt = critics.round1_prompt(self.plan["texts"], rendition["width"], rendition["height"],
                                                   self.plan["social"])
                    self.prepared[i] = {"rendition": rendition, "fallback": fallback, "prompt": prompt}
                except critics_shots.NoRendition as exc:
                    self.prepared[i] = {"skipped": str(exc)}
                except Exception as exc:          # noqa: BLE001 - an unreadable file: skipped, the run goes on
                    self.prepared[i] = {"skipped": "can't be prepared (%s)" % exc.__class__.__name__}
            return self.prepared[i]

    def publish(self):
        self.hooks.progress({p: [n, len(self.plan["shots"])] for p, n in self.done.items()})
        b = self.budget
        self.hooks.result({"shots": copy.deepcopy(self.shots), "spent": round(b.spent, 4),
                           "stopped_at_cap": b.stopped_at_cap, "kept": self.kept,
                           "requests": {"made": b.made, "needed": b.made + b.refused, "cached": self.reused}})

    # -- one critic, one shot --
    def ask(self, i, critic):
        lib = ai_keys.cloud_lib()
        if self.hooks.cancelled():
            return _entry(critic, "missing", "cancelled")
        prep = self.prepare(i)
        if "skipped" in prep:
            return None
        shot, rendition = self.plan["shots"][i], prep["rendition"]
        hit = critics_store.cached(shot["shoot"], rendition["hash"], self.plan["brief_hash"], critic["model"],
                                   version_of(critic["model"]))
        if hit:
            with self.lock:
                self.reused += 1
            return dict(hit, cached=True, cost=0.0)
        each = request_estimate(critic["model"], prep["prompt"], len(self.plan["ids"]), self.plan["social"],
                                shot["shoot"])
        refused = self.budget.start(each)
        if refused:
            return _entry(critic, "missing", refused)
        images = [rendition["jpeg"]]
        if rendition.get("feed"):
            images.append(("The same frame at feed size (400 px):", rendition["feed"]))
        key = ai_keys.get(critic["provider"])
        entry = None
        try:
            out = lib.ask(critic["model"], key, images, prep["prompt"], schema=critics.round1_schema(self.plan["ids"]),
                          max_tokens=lib.CRITICS_MAX_TOKENS, purpose="critics")
            cost = actual_cost(critic["model"], out["usage"])
            try:
                entry = _entry(critic, "ok", answers=critics.validate_round1(out["json"], self.plan["ids"]),
                               usage=out["usage"], cost=cost)
            except critics.InvalidAnswer as exc:
                entry = _entry(critic, "missing", "invalid answer: %s" % exc, usage=out["usage"], cost=cost)
        except lib.CloudError as exc:
            usage, cost = _billed(critic["model"], exc)
            entry = _entry(critic, "missing", lib.scrub(str(exc), key), usage=usage, cost=cost)
        finally:
            self.budget.end(each, entry["cost"] if entry else 0.0)
        return entry

    # -- a shot whose critics are all settled --
    def settle(self, i, critic, entry):
        with self.lock:
            self.entries[i][critic["provider"]] = entry
            self.done[critic["provider"]] += 1
            finished = len(self.entries[i]) == len(self.asked)
        if finished:
            self.finish_shot(i)
        with self.lock:
            self.publish()

    def finish_shot(self, i):
        shot, prep = self.plan["shots"][i], self.prepared.get(i)
        name = os.path.basename(shot["show"])
        if prep is None:                         # (cancelled before its picture was prepared)
            with self.lock:
                self.shots[i] = {"show": shot["show"], "files": shot["files"], "cancelled": True}
            return
        if "skipped" in prep:
            self.hooks.log("%s: skipped (%s)\n" % (name, prep["skipped"]))
            with self.lock:
                self.shots[i] = {"show": shot["show"], "files": shot["files"], "skipped": prep["skipped"]}
            return
        entries = [self.entries[i][c["provider"]] for c in self.asked]
        review = self.reused_review(shot, entries) or self.new_review(shot, prep, entries)
        comparison = critics.compare(review["critics"], self.plan["settings"]["critics_threshold"])
        line = " \u00b7 ".join("%s %s" % (LABELS[e["provider"]], self.score_text(e)) for e in entries)
        self.hooks.log("%s: %s (%s)%s\n" % (name, line, comparison["opinions"],
                                            "" if review.get("_kept", True) else ": shown, not kept"))
        kept = review.pop("_kept", True)
        entry = {"show": shot["show"], "files": shot["files"], "review": dict(review, comparison=comparison),
                 "kept": kept}
        if not any(e["status"] == "ok" for e in entries):
            entry["failed"] = "no critic answered (%s)" % "; ".join(
                "%s: %s" % (LABELS[e["provider"]], e.get("error") or "missing") for e in entries)
        with self.lock:
            self.shots[i] = entry

    @staticmethod
    def score_text(entry):
        if entry["status"] != "ok":
            return "no answer (%s)" % (entry.get("error") or "missing")
        scores = [str(a["score"]) if a["score"] is not None else "\u2014" for a in entry["answers"]]
        return "/".join(scores)

    def reused_review(self, shot, entries):
        """The kept review these answers all came from, when nothing new was asked (Ask again, unchanged)."""
        sources = {e.get("from_review") for e in entries}
        if len(sources) != 1 or None in sources or not all(e.get("cached") for e in entries):
            return None
        found = critics_store.review(shot["shoot"], sources.pop())
        if found is None or (found.get("shot") or {}).get("key") != shot["key"]:
            return None
        if not shot["key"] and _rel(shot["shoot"], shot["show"]) not in found["shot"]["files"]:
            return None
        return found

    def new_review(self, shot, prep, entries):
        rendition = prep["rendition"]
        review = {
            "shot": {"key": shot["key"], "show": _rel(shot["shoot"], shot["show"]),
                     "files": [_rel(shot["shoot"], f) for f in shot["files"]]},
            "rendition": {"kind": rendition["kind"], "source": _rel(shot["shoot"], rendition["source"]),
                          "hash": rendition["hash"], "width": rendition["width"], "height": rendition["height"],
                          "fallback": prep["fallback"]},
            "brief": {"purposes": [t["id"] for t in self.plan["texts"] if t["id"] != "brief"],
                      "custom": self.plan["brief"]},
            "texts": self.plan["texts"], "brief_hash": self.plan["brief_hash"],
            "prompt_version": critics.PROMPT_VERSION, "threshold": self.plan["settings"]["critics_threshold"],
            "critics": [{k: v for k, v in e.items() if k != "from_review"} for e in entries],
            "left_out": self.left_out, "round2": [], "outcomes": [],
        }
        if not any(e["status"] == "ok" for e in entries):
            return dict(review, id=None, created_at=_now(), _kept=False)      # (nothing to keep: no critic answered)
        try:
            return critics_store.add_review(shot["shoot"], review)
        except critics_store.StoreError as exc:
            with self.lock:
                self.kept = False
            self.hooks.log("The review couldn't be kept beside the photos (%s)\n" % exc.strerror)
            return dict(review, id=None, created_at=_now(), _kept=False)

    # -- the workers: one queue per provider, two requests in flight each --
    def worker(self, critic, queue, qlock):
        while True:
            with qlock:
                if not queue:
                    return
                i = queue.pop(0)
            try:
                entry = self.ask(i, critic)
            except Exception as exc:              # noqa: BLE001 - one critic's failure never loses the others'
                lib = ai_keys.cloud_lib()
                entry = _entry(critic, "missing", "unexpected error: %s" % lib.scrub(
                    str(exc) or exc.__class__.__name__, ai_keys.get(critic["provider"])))
            try:
                self.settle(i, critic, entry)
            except Exception as exc:              # noqa: BLE001
                self.hooks.log("%s: couldn't finish this shot (%s)\n" % (
                    os.path.basename(self.plan["shots"][i]["show"]), exc.__class__.__name__))

    def run(self):
        threads = []
        for critic in self.asked:
            queue, qlock = list(range(len(self.plan["shots"]))), threading.Lock()
            for _ in range(PER_PROVIDER):
                t = threading.Thread(target=self.worker, args=(critic, queue, qlock), daemon=True)
                t.start()
                threads.append(t)
        for t in threads:
            t.join()


def run(plan, hooks):
    """Ask the critics (round 1; round 2 for flagged uses when the plan says so). Returns the job's
    final status: "done" or "cancelled"."""
    state = _Run(plan, hooks)
    labels = " \u00b7 ".join("%s (%s)" % (c["label"], c["model_label"]) for c in state.asked)
    hooks.log("Asking %s about %d shot%s, for %s\n" % (labels, len(plan["shots"]), "" if len(plan["shots"]) == 1
                                                        else "s", ", ".join(t["name"] for t in plan["texts"])))
    for left in state.left_out:
        hooks.log("%s left out: %s\n" % (LABELS[left["provider"]], left["reason"]))
    state.publish()
    state.run()
    if plan["round2"] == "flagged" and not hooks.cancelled():
        argue_flagged(state)
    with state.lock:
        state.publish()
    if state.budget.stopped_at_cap:
        hooks.log(state.budget.cap_line())
    hooks.log("Spent about $%.2f\n" % state.budget.spent)
    if not state.kept:
        hooks.log("Some reviews are shown, not kept: the shoot's folder can't be written\n")
    return "cancelled" if hooks.cancelled() else "done"


def reviews_of(path):
    """The shot's reviews (by its capture identity, in its shoot), newest first, each with its comparison
    under today's threshold; the shoot's outcome tally."""
    shot, = critics_shots.shots_for([path])
    shoot, s = shot["shoot"], settings()
    rels = [_rel(shoot, f) for f in shot["files"]]
    found, seen = [], set()
    for rel in (rels[:1] if shot["key"] else rels):
        for r in critics_store.reviews_for(shoot, shot["key"], rel):
            if r["id"] not in seen:
                seen.add(r["id"])
                found.append(r)
    found.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    lib = ai_keys.cloud_lib()
    used = {c["model"] for r in found for c in r.get("critics") or []}
    return {"shoot": shoot, "show": rels[0], "key": shot["key"], "threshold": s["critics_threshold"],
            "reviews": [dict(r, comparison=critics.compare(r.get("critics") or [], s["critics_threshold"]),
                             argue_estimate=round(argue_estimate(r), 4)) for r in found],
            "tally": critics_store.tally(shoot), "labels": LABELS,
            "models": {m: (lib.MODELS.get(m) or {}).get("label", m) for m in used}}


ROUND2_OUTPUT = 1900          # reasoning plus the shorter answer
ROUND2_PROMPT_CHARS = 9000    # the use, three answers in JSON, the task


def round2_request_estimate(model):
    lib = ai_keys.cloud_lib()
    provider = lib.parse_id(model)[0]
    image = GOOGLE_HIGH_IMAGE_TOKENS if provider == "google" else (lib.MODELS.get(model) or {}).get(
        "image_tokens", 1600)
    price_in, price_out = lib.price_on(model)
    return ((image + ROUND2_PROMPT_CHARS // 4 + 150) * price_in + ROUND2_OUTPUT * price_out) / 1e6


def argue_estimate(review):
    """USD for arguing out one use of ``review``: one request for each critic that answered."""
    return sum(round2_request_estimate(c["model"]) for c in review.get("critics") or [] if c.get("status") == "ok")


class ArgueError(Exception):
    """A use that can't be argued out (``status``: the HTTP status to answer with)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _round2_entry(critic, status, peer, error=None, answer=None, usage=None, cost=0.0):
    return {"provider": critic["provider"], "model": critic["model"], "round": 2, "at": _now(), "status": status,
            "error": error, "peer_hash": peer, "answers": [answer] if answer else [], "usage": usage, "cost": cost,
            "settings": _request()}


def _picture_of(shoot, review):
    """The review's picture again, the same bytes (ArgueError 409 when it has changed since)."""
    rendition = review.get("rendition") or {}
    source = os.path.join(shoot, rendition.get("source") or "")
    lib = ai_keys.cloud_lib()
    try:
        data = critics_shots._prepare(lib, source)
    except (lib.ImageUnavailable, OSError):
        data = None
    if data is None or hashlib.sha256(data).hexdigest() != rendition.get("hash"):
        raise ArgueError("The picture has changed since this review: ask the critics again", 409)
    return data


def argue_use(shoot, review, purpose, budget, hooks, rng=None):
    """Round 2 of one use of a kept review: each critic that answered gets its own first answer and the
    others' (anonymised, shuffled); answers given to the same peers before are reused. Kept beside round
    1 (never altered). Returns the review as kept (or as shown, when the shoot can't be written)."""
    import random
    rng = rng or random.Random()
    lib = ai_keys.cloud_lib()
    texts = next((t for t in review.get("texts") or [] if t["id"] == purpose), None)
    answered = [(c, a) for c in review.get("critics") or [] if c.get("status") == "ok"
                for a in c.get("answers") or [] if a.get("purpose") == purpose]
    if texts is None or len(answered) < 2:
        raise ArgueError("Only a use two or more critics answered can be argued out")
    data = _picture_of(shoot, review)
    entries, threads, lock = {}, [], threading.Lock()

    def one(critic, own):
        peers = [a for c, a in answered if c is not critic]
        peer = critics.peer_hash(peers)
        hit = critics_store.cached_round2(shoot, review["id"], purpose, critic["model"], peer)
        if hit:
            with lock:
                entries[critic["provider"]] = dict(hit, cached=True)
            return
        key = ai_keys.get(critic["provider"])
        if not key:
            with lock:
                entries[critic["provider"]] = _round2_entry(critic, "missing", peer, "no key")
            return
        each = round2_request_estimate(critic["model"])
        refused = budget.start(each)
        if refused:
            with lock:
                entries[critic["provider"]] = _round2_entry(critic, "missing", peer, refused)
            return
        with lock:
            view = critics.peer_view(peers, rng)
        prompt = critics.round2_prompt(texts, own, view)
        entry = None
        try:
            images = [data] + ([("The same frame at feed size (400 px):", critics_shots.feed_of(data))]
                               if purpose == "social" else [])
            out = lib.ask(critic["model"], key, images, prompt, schema=critics.round2_schema(purpose),
                          max_tokens=lib.CRITICS_MAX_TOKENS, purpose="critics")
            cost = actual_cost(critic["model"], out["usage"])
            try:
                entry = _round2_entry(critic, "ok", peer, answer=critics.validate_round2(out["json"], purpose),
                                      usage=out["usage"], cost=cost)
            except critics.InvalidAnswer as exc:
                entry = _round2_entry(critic, "missing", peer, "invalid answer: %s" % exc, usage=out["usage"],
                                      cost=cost)
        except lib.CloudError as exc:
            usage, cost = _billed(critic["model"], exc)
            entry = _round2_entry(critic, "missing", peer, lib.scrub(str(exc), key), usage=usage, cost=cost)
        finally:
            budget.end(each, entry["cost"] if entry else 0.0)
        with lock:
            entries[critic["provider"]] = entry

    for critic, own in answered:
        t = threading.Thread(target=one, args=(critic, own), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    ordered = [entries[c["provider"]] for c, _ in answered]
    if all(e.get("cached") for e in ordered):
        return review                                   # (nothing new: the same peers, the same answers)
    fresh = [{k: v for k, v in e.items() if k not in ("cached", "from_review")} for e in ordered]

    def keep(r):
        rounds = [x for x in r.get("round2") or [] if x.get("purpose") != purpose]
        r["round2"] = rounds + [{"purpose": purpose, "critics": fresh}]
    line = " \u00b7 ".join("%s %s" % (LABELS[e["provider"]], "argued" if e["status"] == "ok"
                                        else "no answer (%s)" % e["error"]) for e in fresh)
    hooks.log("%s, round 2: %s\n" % (purpose, line))
    try:
        return critics_store.update_review(shoot, review["id"], keep)
    except (critics_store.StoreError, KeyError) as exc:
        hooks.log("Round 2 couldn't be kept beside the photos (%s): shown, not kept\n" % exc)
        shown = copy.deepcopy(review)
        keep(shown)
        return shown


def flagged_uses(review, threshold):
    return [u["purpose"] for u in critics.compare(review.get("critics") or [], threshold)["uses"] if u["flags"]]


def argue(shoot, review_id, purpose, hooks, rng=None):
    """The argue-out job: round 2 of one flagged use. Returns the job's final status."""
    s = settings()
    review = critics_store.review(shoot, review_id)
    budget = Budget(s["critics_cap"], hooks.cancelled)
    try:
        kept = argue_use(shoot, review, purpose, budget, hooks, rng)
    except ArgueError as exc:
        hooks.log("Couldn't argue it out: %s\n" % exc)
        return "failed"
    hooks.result({"review": dict(kept, comparison=critics.compare(kept.get("critics") or [],
                                                                    s["critics_threshold"])),
                  "spent": round(budget.spent, 4), "stopped_at_cap": budget.stopped_at_cap})
    if budget.stopped_at_cap:
        hooks.log(budget.cap_line())
    hooks.log("Spent about $%.2f\n" % budget.spent)
    return "cancelled" if hooks.cancelled() else "done"


def shoot_for(path):
    """The shoot a shot's reviews are kept in, from any of its files (a NEF finds its JPG's shoot)."""
    if os.path.isfile(path):
        try:
            return critics_shots.shots_for([path])[0]["shoot"]
        except (IndexError, OSError):
            pass
    import raw_policy
    return raw_policy.lib().shoot_of(path)


def check_argue(shoot, review_id, purpose):
    """The review to argue out (ArgueError: 404 no such review, 400 not a flagged use, 409 a changed picture)."""
    review = critics_store.review(shoot, review_id)
    if review is None:
        raise ArgueError("No such review in this shoot", 404)
    if purpose not in flagged_uses(review, settings()["critics_threshold"]):
        raise ArgueError("Only a flagged use can be argued out")
    _picture_of(shoot, review)
    return review


def argue_flagged(state):
    """Round 2 for every flagged use of the run's kept reviews, within the run's cap."""
    threshold = state.plan["settings"]["critics_threshold"]
    for i, shot in enumerate(state.shots):
        review = (shot or {}).get("review")
        if not review or not review.get("id") or state.hooks.cancelled():
            continue
        shoot = state.plan["shots"][i]["shoot"]
        for purpose in flagged_uses(review, threshold):
            if state.hooks.cancelled() or state.budget.stopped_at_cap:
                break
            try:
                review = argue_use(shoot, review, purpose, state.budget, state.hooks)
            except ArgueError as exc:
                state.hooks.log("%s, round 2: %s\n" % (purpose, exc))
        with state.lock:
            state.shots[i] = dict(shot, review=dict(review, comparison=critics.compare(review["critics"], threshold)))
