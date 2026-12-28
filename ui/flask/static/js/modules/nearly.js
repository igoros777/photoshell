// One frame I nearly missed: for each pick of a shoot, a visually different frame from the same burst (or nearby)
// beside it, blind: equal size, sides random, nothing saying which is the pick. The photographer votes (A, B or about
// the same, and why); only then is the pick revealed with the three critics' reviews of both (nearly_run.py).
//
// Opened by "ps:nearly" with {path} (the Cull: the open folder's shoot) or {path, selection} (the grid's selection).
// questionText(), tallyLine(), shootTallyLine(), revealLines() and keyVote() are pure and unit-tested; initNearly()
// wires the page. Every name and every critic's text is escaped; before the vote the page holds no file name.

import { escapeHtml, formatCount } from "./util.js";
import { money } from "./critics.js";
import { cullSettings } from "./cull.js";

const LABELS = { anthropic: "Claude", openai: "GPT", google: "Gemini" };
const ORDER = ["anthropic", "openai", "google"];
const OUTCOMES = [["changed_pick", "Changed my pick"], ["new_edit", "New edit"], ["another_use", "Another use"],
                  ["disagree", "I disagree\u2026"]];
const e = escapeHtml;
const stem = (name) => String(name || "").replace(/\.[^.]+$/, "");

export function questionText(useName) {
  const name = String(useName || "");
  return `Which works better for ${name.charAt(0).toLowerCase()}${name.slice(1)}?`;
}

export function tallyLine(t) {
  return `You kept your pick ${t.kept} of ${t.rounds} \u00b7 chose the other frame ${t.other} \u00b7 about the same ${t.same}`;
}

export function shootTallyLine(t) {
  return `In this shoot: ${t.rounds} rounds \u00b7 kept ${t.kept} \u00b7 other ${t.other} \u00b7 same ${t.same}`;
}

// After the vote: which side was the pick, the other frame as a plain fact, the chooser's reason, the vote
export function revealLines(r) {
  const pickSide = String(r.pick_side || "").toUpperCase();
  const otherSide = pickSide === "A" ? "B" : "A";
  const c = r.chooser || {};
  return [
    `Your pick was ${pickSide} \u2014 ${stem(r.pick.name)}${r.pick.export ? " (finished edit)" : ""}.`,
    `${otherSide} is ${stem(r.challenger.name)} ${r.challenger.note || "(not exported)"}${
      r.challenger.relation ? `, ${r.challenger.relation}` : ""}.`,
    c.reason ? `Chosen as the challenger by ${c.model_label}: \u201c${c.reason}\u201d`
      : `Chosen as the challenger by PhotoShell's rules (${c.fallback || "no chooser"}).`,
    `You chose: ${r.vote === "same" ? "about the same" : String(r.vote).toUpperCase()}${
      r.why ? ` \u00b7 \u201c${r.why}\u201d` : ""}`,
  ];
}

export function keyVote(key) {
  return { ArrowLeft: "a", "=": "same", ArrowRight: "b" }[key] || null;
}

const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                         body: JSON.stringify(body) }).then(async (r) => {
  const data = await r.json();
  if (!r.ok) throw new Error((data && data.error) || "PhotoShell couldn't do that");
  return data;
});
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function follow(jobId, onPoll = () => {}) {
  for (;;) {
    const job = await (await fetch("/api/status/" + encodeURIComponent(jobId))).json();
    onPoll(job);
    if (job.status !== "running") return job;
    await pause(1000);
  }
}

function scoreOf(review, provider) {
  const use = review && review.comparison && (review.comparison.uses || [])[0];
  const found = use && (use.scores || []).find((s) => s.provider === provider);
  return found && found.score != null ? String(found.score) : "\u2014";
}

export function criticsHtml(r) {
  const c = r.critics || {};
  if (c.state === "running") return '<p class="ps-nearly-wait">the critics are still answering\u2026</p>';
  const capped = c.state === "stopped_at_cap";
  if (capped && !c.pick && !c.challenger) return "<p>stopped at the cap: no critics for this round</p>";
  if (!c.pick && !c.challenger) return "<p>No critic answered for this round.</p>";
  const pickA = r.pick_side === "a";
  const a = pickA ? c.pick : c.challenger, b = pickA ? c.challenger : c.pick;
  const nameA = stem(pickA ? r.pick.name : r.challenger.name), nameB = stem(pickA ? r.challenger.name : r.pick.name);
  const rows = ORDER.filter((p) => scoreOf(a, p) !== "\u2014" || scoreOf(b, p) !== "\u2014")
    .map((p) => `<tr><th scope="row">${e(LABELS[p])}</th><td>${e(scoreOf(a, p))}</td><td>${e(scoreOf(b, p))}</td></tr>`)
    .join("");
  const reasons = (review, name) => {
    const items = (review && review.critics || []).filter((x) => x.status === "ok").map((x) => {
      const ans = (x.answers || [])[0] || {};
      return `<li><strong>${e(LABELS[x.provider] || x.provider)} ${e(String(ans.score ?? "\u2014"))}</strong>: ${
        e(ans.evidence || "")} ${e(ans.gain || "")} ${e(ans.cost || "")}</li>`;
    }).join("");
    return items ? `<details><summary>${e(name)}: their reasons</summary><ul>${items}</ul></details>` : "";
  };
  return `<table class="ps-nearly-scores"><thead><tr><th scope="col">Critics</th><th scope="col">A (${e(nameA)})</th>
    <th scope="col">B (${e(nameB)})</th></tr></thead><tbody>${rows}</tbody></table>${reasons(a, "A")}${reasons(b, "B")}${
    capped ? `<p>stopped at the cap: ${!c.pick ? "your pick wasn't reviewed" : !c.challenger
      ? "the other frame wasn't reviewed" : "some critics weren't asked"}</p>` : ""}`;
}

function revealHtml(r) {
  const on = new Set((r.outcomes || []).map((o) => o.kind));
  return `${revealLines(r).map((line) => `<p>${e(line)}</p>`).join("")}${criticsHtml(r)}
    <div class="ps-critics-outcomes" role="group" aria-label="What came of it">What came of it:
      ${OUTCOMES.map(([kind, text]) => `<button type="button" class="ps-critics-outcome" data-nearly-outcome="${kind}"
        aria-pressed="${on.has(kind) ? "true" : "false"}">${e(text)}</button>`).join("")}</div>`;
}

const VOTED = { pick: "kept your pick", challenger: "chose the other frame", same: "about the same" };

function roundsHtml(view) {
  const thumb = (rel) => `/api/thumbnail?path=${encodeURIComponent(`${String(view.shoot).replace(/\/$/, "")}/${rel}`)}&size=160`;
  const voted = (view.rounds || []).filter((r) => r.state === "voted");
  const median = (v) => (v == null ? "\u2014" : String(v));
  const rows = voted.map((r) => `<tr><td>${r.round}</td>
      <td><img alt="" loading="lazy" src="${e(thumb(r.pick_path))}"> ${e(stem(r.pick))}</td>
      <td><img alt="" loading="lazy" src="${e(thumb(r.challenger_path))}"> ${e(stem(r.challenger))}</td>
      <td>${e(VOTED[r.vote] || r.vote)}${r.why ? ` \u00b7 \u201c${e(r.why)}\u201d` : ""}</td>
      <td title="The critics' median score: your pick \u00b7 the other frame">${e(median((r.medians || {}).pick))} \u00b7 ${
        e(median((r.medians || {}).challenger))}</td></tr>`).join("");
  const table = rows ? `<table><thead><tr><th>#</th><th>Your pick</th><th>The other frame</th><th>You</th>
      <th>Critics</th></tr></thead><tbody>${rows}</tbody></table>` : "";
  const earlier = (view.earlier || []).map((x) => `<li>${e(String(x.created_at || "").slice(0, 10))} \u00b7 ${
    e(x.use || "")} \u00b7 ${e(tallyLine(x.tally))}</li>`).join("");
  return `${table}${earlier ? `<h3>Earlier sessions</h3><ul>${earlier}</ul>` : ""}`;
}

export function initNearly({ store, legacy, doc = document, win = window }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-nearly");
  const useSelect = $("ps-nearly-use");
  const start = $("ps-nearly-start");
  const consent = $("ps-nearly-consent");
  const consentRow = $("ps-nearly-consent-row");
  const status = $("ps-nearly-status");
  const overlay = $("ps-nearly-overlay");
  const imgA = $("ps-nearly-a"), imgB = $("ps-nearly-b");
  const why = $("ps-nearly-why");
  const revealBox = $("ps-nearly-reveal");
  const nextButton = $("ps-nearly-next");
  const stopButton = $("ps-nearly-stop");
  const tallyBox = $("ps-nearly-tally");
  const note = $("ps-nearly-note");
  const pair = $("ps-nearly-pair");
  const roundsList = $("ps-nearly-rounds-list");
  const large = (side) => { pair.dataset.large = side || ""; };
  let setup = null;          // {detail, settings, estimate}
  let play = null;           // {path, session, round, total, use, voting, reveal, criticsJob}
  let request = 0;

  // ---- the setup dialog ----
  function body() {
    const value = String(useSelect.value || "fine_art");
    const colon = value.indexOf(":");                 // (a brief's name may itself hold a colon)
    const kind = colon < 0 ? value : value.slice(0, colon), name = colon < 0 ? undefined : value.slice(colon + 1);
    const s = cullSettings(win.localStorage);
    return { path: setup.detail.path, selection: setup.detail.selection || null, use: kind,
             brief: kind === "brief" ? name : null, rounds: $("ps-nearly-rounds-all").checked ? "all" : 10,
             gap: s.gap, bits: s.bits, library: (store.get() || {}).library || null };
  }
  function canStart() {
    const est = setup && setup.estimate;
    if (!est || play) return false;
    const agreed = setup.settings.critics_consent || consent.checked;
    return (est.providers || []).some((p) => p.key) && est.cost <= est.cap + 1e-9 && agreed;
  }
  async function estimate() {
    if (!setup) return;
    const mine = ++request;
    start.disabled = true;
    status.textContent = "Finding your picks\u2026";
    let est;
    try {
      est = await post("/api/nearly/estimate", body());
    } catch (err) {
      if (mine === request) status.textContent = err.message;
      return;
    }
    if (mine !== request) return;
    setup.estimate = est;
    $("ps-nearly-summary").textContent = `${est.shoot} \u00b7 ${formatCount(est.picks)} picks (finished edits, flags or five stars)`;
    const scoring = est.to_score ? ` \u00b7 ${formatCount(est.to_score)} frames are scored first (about a minute)` : "";
    $("ps-nearly-cost").textContent = `${formatCount(est.rounds)} rounds \u00b7 ${money(est.cost)} \u00b7 cap $${
      Number(est.cap).toFixed(2)}${scoring}${est.chooser ? ` \u00b7 challengers chosen by ${est.chooser}` : ""}`;
    $("ps-nearly-skipped").textContent = (est.skipped || []).map((s) => `${s.show.split("/").pop()}: ${s.reason}`)
      .join(" \u00b7 ");
    const keyed = (est.providers || []).some((p) => p.key);
    status.textContent = !keyed ? "Add a key in Settings \u203a AI to ask the critics"
      : (est.cost > est.cap + 1e-9 ? `${money(est.cost)} is over the $${Number(est.cap).toFixed(2)} cap: ${$("ps-nearly-rounds-all").checked
        ? "choose 10 rounds or raise the cap" : "raise the cap"} in Settings \u203a AI \u203a Critics` : "");
    start.disabled = !canStart();
  }
  async function open(detail) {
    const mine = ++request;
    setup = { detail, settings: null, estimate: null };
    play = null;
    status.textContent = "Getting ready\u2026";
    start.disabled = true;
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal();
      else dialog.open = true;
    }
    let s, uses;
    try {
      [s, uses] = await Promise.all([fetch("/api/user_settings").then((r) => r.json()),
                                     fetch("/api/ai/critics/uses").then((r) => r.json())]);
    } catch (err) {
      if (mine === request) status.textContent = "Couldn't reach PhotoShell";
      return;
    }
    if (mine !== request) return;
    setup.settings = s;
    const options = (uses.uses || []).filter((u) => u.enabled).map((u) => [u.id, u.name])
      .concat((s.critics_briefs || []).map((b) => [`brief:${b.name}`, `Brief: ${b.name}`]));
    useSelect.innerHTML = options.map(([v, n]) => `<option value="${e(v)}">${e(n)}</option>`).join("");
    const wanted = (s.critics_uses || ["fine_art"])[0] || "fine_art";
    useSelect.value = options.some(([v]) => v === wanted) ? wanted : ((options[0] || ["fine_art"])[0]);
    consentRow.hidden = !!s.critics_consent;
    consent.checked = false;
    await estimate();
  }
  function closeDialog() {
    request++;
    if (dialog.open && dialog.close) dialog.close();
    else dialog.open = false;
  }
  async function begin() {
    if (!canStart()) return;
    const run = body();
    start.disabled = true;
    try {
      if (!setup.settings.critics_consent) {
        await post("/api/user_settings", { critics_consent: true });
        setup.settings.critics_consent = true;
      }
      status.textContent = "Getting the rounds ready (the Cull scores the frames it hasn't yet)\u2026";
      const started = await post("/api/nearly/start", run);
      setup.job = started.job_id;
      const job = await follow(started.job_id);
      setup.job = null;
      if (job.status === "cancelled") {
        status.textContent = "Stopped";
        start.disabled = !canStart();
        return;
      }
      if (job.status !== "done") throw new Error("The session couldn't start (see the Log)");
      const result = job.result || {};
      if (!result.session) {
        status.textContent = ["No pick has a different frame nearby to put beside it",
          ...(result.skipped || []).map((x) => `${String(x.show).split("/").pop()}: ${x.reason}`)].join(" \u00b7 ");
        return;
      }
      closeDialog();
      play = { path: run.path, session: result.session, round: 0, total: result.rounds, use: "", voting: false };
      openOverlay();
      tallyBox.hidden = true;
      roundsList.innerHTML = "";
      await showRound(1);
    } catch (err) {
      status.textContent = err.message;
      start.disabled = !canStart();
    }
  }

  // ---- the rounds ----
  const picture = (side) => `/api/nearly/picture?path=${encodeURIComponent(play.path)}&session=${
    encodeURIComponent(play.session)}&round=${play.round}&side=${side}&v=${Date.now()}`;

  async function showRound(n) {
    if (!play) return;
    if (n > play.total) {
      finish();
      return;
    }
    let got;
    play.loading = true;
    nextButton.disabled = true;
    note.textContent = "Choosing the challenger\u2026";
    try {
      got = await post("/api/nearly/round", { path: play.path, session: play.session, round: n });
    } catch (err) {
      legacy.showToast(err.message, "danger");
      return;
    } finally {
      if (play) play.loading = false;
      nextButton.disabled = false;
      note.textContent = "";
    }
    play.round = n;
    play.total = got.total;
    play.use = got.use;
    play.criticsJob = got.critics_job;
    if (got.skipped) {
      legacy.showToast(`Round ${n} skipped: ${got.skipped}`, "info");
      await showRound(n + 1);
      return;
    }
    pair.hidden = false;
    $("ps-nearly-ask").hidden = false;
    large("");
    $("ps-nearly-head").textContent = `Round ${n} of ${got.total} \u00b7 ${got.use}`;
    $("ps-nearly-question").textContent = questionText(got.use);
    imgA.src = picture("a");
    imgB.src = picture("b");
    revealBox.hidden = true;
    revealBox.innerHTML = "";
    why.value = "";
    nextButton.hidden = true;
    play.voting = true;
    ["a", "same", "b"].forEach((v) => { $(`ps-nearly-vote-${v}`).disabled = false; });
  }

  async function renderReveal(r) {
    play.reveal = r;
    revealBox.innerHTML = revealHtml(r);
    revealBox.hidden = false;
    nextButton.hidden = false;
    nextButton.textContent = play.round >= play.total ? "See the tally" : "Next round \u2192";
    if (r.critics && r.critics.state === "running" && play.criticsJob) {
      const mine = play.round;
      await follow(play.criticsJob);
      if (!play || play.round !== mine) return;
      const fresh = await fetch(`/api/nearly/reveal?path=${encodeURIComponent(play.path)}&session=${
        encodeURIComponent(play.session)}&round=${mine}`).then((x) => x.json());
      if (play && play.round === mine && !fresh.error) {
        play.reveal = fresh;
        revealBox.innerHTML = revealHtml(fresh);
      }
    }
  }

  async function vote(side) {
    if (!play || !play.voting) return;
    play.voting = false;
    ["a", "same", "b"].forEach((v) => { $(`ps-nearly-vote-${v}`).disabled = true; });
    try {
      const r = await post("/api/nearly/vote", { path: play.path, session: play.session, round: play.round, vote: side,
                                                 why: String(why.value || "").trim() });
      await renderReveal(r);
    } catch (err) {
      legacy.showToast(err.message, "danger");
    }
  }

  async function finish() {
    if (!play) return;
    play.voting = false;
    let view;
    try {
      view = await fetch(`/api/nearly/session?path=${encodeURIComponent(play.path)}&session=${
        encodeURIComponent(play.session)}`).then((r) => r.json());
    } catch (err) {
      view = null;
    }
    pair.hidden = true;
    $("ps-nearly-ask").hidden = true;
    $("ps-nearly-head").textContent = `The tally \u00b7 ${play.use || ""}`;
    tallyBox.hidden = false;
    const leaned = view && view.critics_leaned && view.critics_leaned.of
      ? `The critics leaned to the other frame in ${view.critics_leaned.other} of ${view.critics_leaned.of}` : "";
    tallyBox.textContent = view && view.tally
      ? [tallyLine(view.tally), leaned, shootTallyLine(view.shoot_tally)].filter(Boolean).join("\n")
      : "Couldn't read the tally";
    roundsList.innerHTML = view ? roundsHtml(view) : "";
    revealBox.hidden = true;
    nextButton.hidden = true;
    stopButton.textContent = "Close";
    play.done = true;
  }

  // The rounds own the keyboard: a modal dialog and the viewer's body class, which the Cull, the grid's selection
  // keys and the pipeline's shortcuts all stand down for (a key typed during a round never edits a photo)
  function openOverlay() {
    if (!overlay.open) {
      if (overlay.showModal) overlay.showModal();
      else overlay.open = true;
    }
    doc.body.classList.add("ps-viewer-open");
  }

  function closeOverlay() {
    if (overlay.open && overlay.close) overlay.close();
    else overlay.open = false;
    doc.body.classList.remove("ps-viewer-open");
    play = null;
    stopButton.textContent = "Stop";
  }

  start.addEventListener("click", begin);
  consent.addEventListener("change", () => { start.disabled = !canStart(); });
  for (const id of ["ps-nearly-use", "ps-nearly-rounds-10", "ps-nearly-rounds-all"]) {
    $(id).addEventListener("change", () => estimate());
  }
  $("ps-nearly-cancel").addEventListener("click", () => {
    if (setup && setup.job) {                   // (scoring: stop it; the dialog stays to say so)
      post("/api/cancel/" + encodeURIComponent(setup.job), {}).catch(() => {});
      status.textContent = "Stopping\u2026";
      return;
    }
    closeDialog();
  });
  $("ps-nearly-close").addEventListener("click", closeDialog);
  $("ps-nearly-vote-a").addEventListener("click", () => vote("a"));
  $("ps-nearly-vote-same").addEventListener("click", () => vote("same"));
  $("ps-nearly-vote-b").addEventListener("click", () => vote("b"));
  nextButton.addEventListener("click", () => { if (play && !play.loading) showRound(play.round + 1); });
  const gone = () => {                            // (a picture deleted mid-round: no vote on what can't be seen)
    if (!play || play.done) return;
    play.voting = false;
    for (const id of ["ps-nearly-vote-a", "ps-nearly-vote-same", "ps-nearly-vote-b"]) $(id).disabled = true;
    note.textContent = "This picture is no longer there";
    nextButton.hidden = false;
    nextButton.disabled = false;
  };
  imgA.addEventListener("error", gone);
  imgB.addEventListener("error", gone);
  imgA.addEventListener("click", () => large(pair.dataset.large === "a" ? "" : "a"));
  imgB.addEventListener("click", () => large(pair.dataset.large === "b" ? "" : "b"));
  overlay.addEventListener("cancel", (ev) => { if (ev.preventDefault) ev.preventDefault(); });
  stopButton.addEventListener("click", () => { if (play && play.done) closeOverlay(); else finish(); });
  revealBox.addEventListener("click", async (ev) => {
    const button = ev.target && ev.target.closest ? ev.target.closest("[data-nearly-outcome]") : null;
    if (!button || !play) return;
    const kind = button.dataset.nearlyOutcome;
    const turnOn = button.getAttribute("aria-pressed") !== "true";
    let text = null;
    if (kind === "disagree" && turnOn) {
      text = win.prompt ? win.prompt("What do you disagree with? (optional)", "") : "";
      if (text === null) return;
    }
    try {
      const got = await post("/api/nearly/outcome", { path: play.path, session: play.session, round: play.round, kind,
                                                      on: turnOn, note: text });
      play.reveal.outcomes = got.outcomes;
      revealBox.innerHTML = revealHtml(play.reveal);
    } catch (err) {
      legacy.showToast(err.message, "danger");
    }
  });
  doc.addEventListener("keydown", (ev) => {
    if (!play || !overlay.open) return;
    if (ev.target && ev.target.id === "ps-nearly-why" && ev.key === "Escape") {
      if (ev.target.blur) ev.target.blur();       // (leaves the box; the session goes on)
      return;
    }
    if (ev.key === "Escape") {
      if (play.done) closeOverlay();
      else finish();
      return;
    }
    if (ev.target && ev.target.id === "ps-nearly-why") return;
    if (ev.key === " " && !play.done) {
      if (ev.preventDefault) ev.preventDefault();
      const order = ["", "a", "b"];
      large(order[(order.indexOf(pair.dataset.large || "") + 1) % order.length]);
      return;
    }
    const side = keyVote(ev.key);
    if (side && play.voting) {
      if (ev.preventDefault) ev.preventDefault();
      vote(side);
    }
  });
  doc.addEventListener("ps:nearly", (ev) => open((ev && ev.detail) || {}));
  return { open };
}
