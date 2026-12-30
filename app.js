"use strict";

const el = id => document.getElementById(id);
const terminal = new Set(["CLOSED", "NOT_SURE", "CANNOT_REPRODUCE", "CANCELLED", "FAILED"]);
const results = {P: ["✓ works", "works"], F: ["✕ broken", "broken"], "?": ["? unknown", "unknown"]};
const verdicts = {
  both_together: ["It took both.", "Your change was fine alone. Their change was fine alone. Together they broke settle-up."],
  your_change: ["It was your change."],
  outside_change: ["The outside service changed."],
  either_one: ["Either change breaks it."],
  cannot_reproduce: ["It works today."],
  not_sure: ["Not sure yet."]
};
const checks = {new_reply: "Today's reply works", old_reply: "The old reply still works",
  reject_invalid: "Invalid input still fails", upgraded_library: "The upgraded library is still here",
  library_unchanged: "The library version is unchanged", poster: "The poster is still here",
  new_expense: "The new expense is still here", failure_returns: "The failure returns without the fix",
  fingerprint: "The clean copy stayed unchanged"};
const failures = {"reference:string_type": "The app expected the reference as text, but received a number.",
  "currency:mismatch": "The app rejected the currency in the reply.",
  "reference:digits_only": "The reference wasn't a string of digits.", "rate:invalid": "The app rejected the rate reply."};
const hooks = {};
const storageKey = "iwy.current-case";
const backup = document.documentElement.dataset.mode === "recorded";
let catalogue = {days: [], replies: [], examples: []};
let live, replay, mode = "live", screen = "start", shownFilm, polling, serial = 0, sessionChanged = false;
let replayTimer, unlocked, pendingCancel = false;

class RequestError extends Error {
  constructor(message, status, field) {
    super(message);
    this.status = status;
    this.field = field;
  }
}

async function request(path, value) {
  if (backup) {
    const local = {"/api/days": "./api/days.json", "/api/recorded": "./api/recorded.json",
      "/api/measured": "./api/measured.json"}[path];
    if (!local || value !== undefined) throw new RequestError("Only recorded cases are available here.", 404);
    path = local;
  }
  const response = await fetch(path, value === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(value)
  });
  let data;
  try { data = await response.json(); } catch { throw new RequestError("The page could not reach the case worker.", response.status); }
  if (!response.ok) throw new RequestError(data.message || "The request could not be completed.", response.status, data.field);
  return data;
}

function node(tag, value, className) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  if (className) item.className = className;
  return item;
}

function update(target, text) {
  if (target.textContent !== text) target.textContent = text;
}

function notice(message = "") {
  update(el("page-status"), message);
  el("page-status").hidden = !message;
}

function show(name, focus = false) {
  const changed = screen !== name;
  screen = name;
  document.body.dataset.screen = name;
  for (const section of ["start", "setup", "investigate", "answer"]) {
    el(section).hidden = section !== name && !(name === "answer" && section === "investigate");
  }
  el("short-answer").hidden = name !== "answer";
  el("recorded-controls").hidden = mode !== "recorded";
  if (changed && name !== "answer") scrollTo({top: 0, behavior: "instant"});
  if (focus && changed) el(name).querySelector("[tabindex='-1']")?.focus();
}

function readStored() {
  try { return JSON.parse(sessionStorage.getItem(storageKey)); } catch { return null; }
}

function storeCase(value) {
  try {
    if (value) sessionStorage.setItem(storageKey, JSON.stringify(value));
    else sessionStorage.removeItem(storageKey);
  } catch { /* The case can still be run without browser storage. */ }
}

function addOptions() {
  const dayOptions = el("day-options");
  for (const [index, day] of catalogue.days.entries()) {
    const label = node("label", undefined, "day-option");
    const input = node("input");
    Object.assign(input, {name: "day", type: "radio", value: day.id, required: true, checked: index === 0});
    label.append(input, node("strong", day.name));
    const frames = node("span", undefined, "day-frames");
    for (const frame of day.checkpoints) {
      const small = node("span");
      small.append(node("b", frame.time), document.createTextNode(frame.note));
      frames.append(small);
    }
    label.append(frames);
    dayOptions.append(label);
  }
  for (const [index, choice] of catalogue.replies.entries()) {
    const label = node("label", undefined, "reply-option");
    const input = node("input");
    Object.assign(input, {name: "choice", type: "radio", value: choice.id, required: true, checked: index === 0});
    input.addEventListener("change", toggleTyped);
    label.append(input, node("strong", choice.label));
    if (choice.id === "unchanged") label.append(node("span", "Nothing is broken yet. The agent looks ahead.", "reply-hint"));
    if (choice.reply !== null && !["typed", "own"].includes(choice.id)) label.append(node("code", JSON.stringify(choice.reply)));
    else if (choice.id === "own") label.append(node("span", "Tested for real, as data.", "reply-hint"));
    else if (choice.id === "not_recorded") label.append(node("code", "No reply to replay"));
    el("reply-options").append(label);
  }
  if (!el("complaint").value) el("complaint").value = catalogue.examples[0] || "";
}

const aheadComplaint = "Please check settle-up. It works today, but will it keep working?";

function toggleTyped() {
  const enabled = new FormData(el("case-form")).get("choice") === "typed";
  el("typed-field").hidden = !enabled;
  el("typed").required = enabled;
  el("typed").disabled = !enabled;
  const whole = new FormData(el("case-form")).get("choice") === "own";
  el("own-field").hidden = !whole;
  el("own").required = whole;
  el("own").disabled = !whole;
  const normal = catalogue.replies.find(item => item.id === "unchanged")?.reply;
  if (whole && !el("own").value && normal) el("own").value = JSON.stringify(normal, null, 2);
  if (new FormData(el("case-form")).get("choice") !== "unchanged" && el("complaint").value === aheadComplaint) {
    el("complaint").value = catalogue.examples[0] || "";
  }
  typedError("");
  typedError("", "own");
  previewTyped();
}

function previewTyped() {
  const output = el("typed-preview");
  output.hidden = true;
  const template = catalogue.replies.find(item => item.id === "typed")?.reply;
  if (el("typed").disabled || !template) return;
  try {
    const value = JSON.parse(el("typed").value);
    if (value !== null && !["string", "boolean", "number"].includes(typeof value)) return;
    if (typeof value === "number" && !Number.isFinite(value)) return;
    update(output, JSON.stringify({...template, reference: value}));
    output.hidden = false;
  } catch { /* The server supplies the validation message when the form is submitted. */ }
}

function typedError(message, field = "typed") {
  update(el(field + "-error"), message);
  el(field).setAttribute("aria-invalid", message ? "true" : "false");
  if (message) el(field).focus();
}

function newJourney(info = {}) {
  return {info, cells: [], fixed: [], lanes: new Map(), ahead: new Map(), machine: [], notes: [], cursor: 0, opened: 0, state: "LISTENING"};
}

function note(journey, voice, text) {
  journey.notes.push({voice, text});
}

/* When the agent looks ahead, the second lane shows the later reply that matters most. */
function laneResult(journey, lane, position) {
  if (lane === "today" && journey.ahead.size) return journey.ahead.get(leading(journey))?.at.get(position);
  return journey.lanes.get(position + ":" + lane)?.result;
}
function leading(journey) {
  if (journey.leading) return journey.leading;
  return [...journey.ahead].find(([, row]) => row.at.get(6) === "F")?.[0] || journey.ahead.keys().next().value;
}
const lower = text => text.charAt(0).toLowerCase() + text.slice(1);
const named = items => items.length < 2 ? items.join("") : items.slice(0, -1).join(", ") + " and " + items.at(-1);

function outlookText(journey) {
  const seen = journey.outlook, tried = seen.tried || [];
  if (seen.result === "fragile") {
    const day = catalogue.days.find(item => item.id === journey.info.day);
    const time = day?.checkpoints[seen.since - 1]?.time || "copy " + seen.since;
    return "Settle-up works with today's reply. If " + lower(seen.label) + ", it breaks. That started with your " + time + " copy" +
      (seen.library ? ", when the library went from " + seen.library.join(" to ") : "") + ".";
  }
  if (seen.result === "steady") return "Settle-up works with today's reply. I also tried " + tried.length + " replies the service could send later, and nothing broke.";
  if (seen.result === "exposed") return "Settle-up works with today's reply. It would break if " + named(tried.filter(row => row.result === "F").map(row => lower(row.label))) +
    ". Your oldest copy breaks too, so none of today's changes caused that.";
  return "Settle-up works with today's reply. I couldn't finish checking later replies, so I'm not making a claim about them.";
}

function checkName(name) {
  const journey = mode === "recorded" ? replay?.journey : live;
  if (journey?.outlook || journey?.ahead.size) {
    if (name === "new_reply") return "The possible reply works";
    if (name === "old_reply") return "Today's reply still works";
  }
  return checks[name] || name;
}

function attemptLine(event) {
  if (event.result === "passed") return "Fix " + event.number + " passed all seven checks.";
  const reasons = {new_reply: "Today's reply still failed.", old_reply: "The old reply stopped working.",
    failure_returns: "Taking the fix away did not bring the failure back.", fingerprint: "The tested copy changed unexpectedly."};
  const reason = reasons[event.failed_check] || (checks[event.failed_check] ?
    "This check failed: " + checks[event.failed_check] + "." : "The proposed change did not pass the safety check.");
  return "Fix " + event.number + " did not work. " + reason;
}

function consume(journey, event) {
  if (event.seq <= journey.cursor) return;
  journey.cursor = event.seq;
  switch (event.type) {
    case "state":
      journey.state = event.state;
      journey.message = event.message;
      reachStage(journey);
      if (event.state === "FREEZING") note(journey, "I think", "The app or the reply may have changed. I'll set aside the replies we can verify.");
      if (event.state === "REPRODUCING") note(journey, "I tried", "Running today's copy three times with today's reply.");
      if (event.state === "SCANNING") note(journey, "I tried", "Reopening earlier copies with both sets of replies.");
      if (event.state === "FIXING") note(journey, "I think", "One small change may keep both replies working.");
      if (event.state === "PROVING") note(journey, "I tried", "Testing the repair and checking today's work.");
      if (terminal.has(event.state)) journey.active = null;
      break;
    case "computers":
      journey.opened = event.opened;
      journey.active = event.position;
      break;
    case "computer_closed":
      if (journey.active === event.position) journey.active = null;
      break;
    case "measurement":
      journey.lanes.set(event.position + ":" + event.lane, event);
      if (event.position === 6 && event.lane === "today") {
        journey.failure = event.signature;
        note(journey, "I found", "Today with today's reply: " + (results[event.result]?.[0] || "? unknown") + ".");
      }
      break;
    case "forecast_plan":
      note(journey, "I think", "It works today, but the service could change its reply. I'll try three changes" + (event.by_ai ? ". The AI picked two of them." : "."));
      break;
    case "forecast": {
      const row = journey.ahead.get(event.reply) || {label: event.label, at: new Map()};
      row.at.set(event.position, event.result);
      journey.ahead.set(event.reply, row);
      if (event.position === 6) note(journey, "I found", "If " + lower(event.label) + ": " + (results[event.result]?.[0] || "? unknown") + ".");
      break;
    }
    case "fragile":
      journey.leading = [...journey.ahead].find(([, row]) => row.label === event.label)?.[0];
      note(journey, "I found", "One of your changes made the app fragile. Older copies accept that reply.");
      break;
    case "outlook":
      journey.outlook = event;
      if (event.result === "fragile") journey.failure = event.signature;
      break;
    case "recalled":
      note(journey, "I remember", "I've seen this break before, on " + new Date(event.saved + "T12:00").toLocaleDateString("en-GB", {day: "numeric", month: "long"}) + ". The fix from case " + event.case.slice(0, 8) + " is still in Box. I'll test it again before asking the AI.");
      break;
    case "remembered":
      note(journey, "I remember", "I saved this fix in Box for next time.");
      break;
    case "terminal":
      journey.machine.push(event);
      break;
    case "grid":
      journey.cells = event.cells;
      break;
    case "verdict":
      journey.verdict = event.verdict;
      note(journey, "I found", event.message);
      break;
    case "fix_attempt":
      note(journey, "I found", attemptLine(event));
      break;
    case "fixed_grid":
      journey.fixed = event.cells;
      break;
    case "notice":
    case "cancelling":
      journey.message = event.message;
      note(journey, "I found", event.message);
      break;
  }
  hooks.event?.(journey, event);
}

function updateJourney(journey, value) {
  for (const event of value.events || []) consume(journey, event);
  journey.state = value.state;
  journey.status = value;
  journey.offset = Date.now() / 1000 - (value.server_time || Date.now() / 1000);
  if (value.started_at) journey.started = value.started_at;
  if (terminal.has(value.state)) journey.active = null;
}

function shortTime(seconds) {
  const n = Math.floor(Math.max(0, seconds || 0));
  return Math.floor(n / 60) + ":" + String(n % 60).padStart(2, "0");
}

function updateClock() {
  if (mode === "recorded" && replay) {
    const elapsed = replay.journey.finishedRecording ? replay.elapsed :
      replay.started ? replay.base + replay.elapsed - replay.started : 0;
    return update(el("elapsed"), shortTime(elapsed));
  }
  if (!live) return;
  const current = Date.now() / 1000 - (live.offset || 0);
  if (live.status?.confirm_by) {
    const left = live.status.confirm_by - current;
    update(el("confirm-clock"), shortTime(Math.ceil(left)));
    if (left <= 0) el("confirm").disabled = true;
  }
  update(el("elapsed"), shortTime(live.status?.seconds ?? (live.started ? current - live.started : 0)));
}

function renderConfirmation() {
  show("setup");
  const panel = el("confirmation");
  if (panel.hidden) {
    panel.hidden = false;
    panel.querySelector("h2").focus();
  }
  el("case-form").hidden = true;
  const lock = live.status.lock_code;
  update(el("lock"), lock.slice(0, 8) + "…" + lock.slice(-6));
  el("full-lock").value = lock;
  el("confirm").disabled = false;
  el("cancel-setup").disabled = pendingCancel;
  updateClock();
}

function framesFor(journey) {
  const day = catalogue.days.find(day => day.id === journey.info.day);
  if (!day) return;
  const heading = node("tr");
  const head = node("th", "Checkpoint");
  head.scope = "col";
  heading.append(head);
  for (const frame of day.checkpoints) {
    const item = node("th");
    item.scope = "col";
    item.id = "frame-" + frame.position;
    item.append(node("strong", frame.time), node("span", frame.note), node("span", "", "open-label"), node("span", "", "marker"));
    heading.append(item);
  }
  el("film-times").replaceChildren(heading);
  const lanes = [["own", "Reply it had then"], ["today", "Today's reply"]].map(([key, label]) => {
    const row = node("tr");
    const heading = node("th", label);
    heading.scope = "row";
    heading.id = "lane-" + key;
    row.append(heading);
    for (const frame of day.checkpoints) {
      const cell = node("td");
      cell.id = key + "-" + frame.position;
      row.append(cell);
    }
    return row;
  });
  el("film-lanes").replaceChildren(...lanes);
  shownFilm = journey;
}

function boundary(journey, lane) {
  if (lane === "today" && journey.ahead.size) return journey.outlook?.result === "fragile" ? journey.outlook.since : null;
  const tested = Array.from({length: 6}, (_, i) => journey.lanes.get(i + 1 + ":" + lane)?.result);
  const pass = tested.lastIndexOf("P");
  if (pass >= 0 && pass < 5 && tested.slice(pass + 1).every(result => result === "F")) return pass + 2;
  return null;
}

function markResult(cell, result, empty = "") {
  const shown = results[result];
  update(cell, shown?.[0] || empty);
  for (const style of ["works", "broken", "unknown"]) cell.classList.toggle(style, shown?.[1] === style);
}

function showFrame(position) {
  const frame = el("frame-" + position);
  if (!frame) return;
  const label = el("film").querySelector("th").offsetWidth;
  if (el("film-scroll").scrollWidth > el("film-scroll").clientWidth) el("film-scroll").scrollLeft = frame.offsetLeft - label - 12;
}

function renderFilm(journey, done) {
  if (shownFilm !== journey) framesFor(journey);
  const later = journey.ahead.size > 0;
  update(el("lane-today"), later ? "If " + lower(journey.ahead.get(leading(journey)).label) : "Today's reply");
  const fragile = journey.verdict ? boundary(journey, "today") : null;
  const failed = journey.verdict ? boundary(journey, "own") : null;
  for (let position = 1; position <= 6; position++) {
    const frame = el("frame-" + position);
    if (!frame) continue;
    frame.classList.toggle("active", journey.active === position);
    update(frame.querySelector(".open-label"), journey.active === position ? "Open now" : "");
    const marker = frame.querySelector(".marker");
    update(marker, fragile === position && failed === position ? "broke here" :
      failed === position ? "failed" : fragile === position ? "became fragile" : "");
    marker.classList.toggle("failed", failed === position);
    for (const lane of ["own", "today"]) {
      markResult(el(lane + "-" + position), laneResult(journey, lane, position), done ? "not needed" : "");
    }
  }
  const watched = done ? fragile || failed || 6 : journey.active;
  if (watched && watched !== journey.watched) {
    journey.watched = watched;
    showFrame(watched);
  }
}

function renderJourney(journey, finished = false) {
  show(finished ? "answer" : "investigate", !finished);
  update(el("case-complaint"), journey.info.complaint || (mode === "recorded" ? "Recorded investigation" : "Investigation"));
  update(el("case-day"), catalogue.days.find(day => day.id === journey.info.day)?.name || "");
  update(el("computers"), "Computers opened: " + journey.opened);
  const queued = journey.state === "QUEUED" && mode === "live";
  const message = queued && journey.status?.queue_place
    ? "One case at a time. You're number " + journey.status.queue_place + ". Watch a recorded case while you wait."
    : journey.message || "Waiting for the case worker.";
  update(el("doing"), pendingCancel && mode === "live" && !finished ? "Closing the computer. Please wait." : message);
  el("queue-recorded").hidden = !queued;
  el("cancel-live").hidden = mode !== "live" || finished;
  el("cancel-live").disabled = pendingCancel;
  el("notebook").hidden = !!journey.finishedRecording;
  renderFilm(journey, finished || !!journey.verdict);
  ["a", "b", "c", "d"].forEach((id, index) => markResult(el(id), journey.cells[index], "—"));
  ["e", "f"].forEach((id, index) => markResult(el(id), journey.fixed[index]));
  update(el("old-side"), journey.ahead.size ? "Today's reply" : "Old reply");
  update(el("new-side"), journey.ahead.size ? "Possible reply" : "New reply");
  const verified = journey.fixed.length === 2 && journey.fixed.every(result => result === "P");
  el("fixed-row").classList.toggle("verified", verified);
  update(el("fixed-label"), verified ? "verified" : finished ? "no verified fix" : "waiting");
  const length = Math.max(0, journey.notes.length - 10);
  if (journey !== renderJourney.previous || journey.notes.length !== renderJourney.noteCount) {
    el("notes").replaceChildren(...journey.notes.slice(length).map(note => {
      const item = node("li");
      item.append(node("b", note.voice + " · "), document.createTextNode(note.text));
      return item;
    }));
    renderJourney.previous = journey;
    renderJourney.noteCount = journey.notes.length;
  }
  renderMachine(journey);
  hooks.journey?.(journey, finished);
  updateClock();
}

function renderMachine(journey) {
  const box = el("machine"), log = el("machine-log"), peek = el("machine-peek");
  box.hidden = !journey.machine.length;
  peek.hidden = box.hidden || !!journey.verdict && terminal.has(journey.state);
  if (box.hidden) return;
  if (box.journey !== journey) { box.journey = journey; box.shown = 0; log.replaceChildren(); }
  const fresh = journey.machine.slice(box.shown);
  if (!fresh.length) return;
  for (const event of fresh) {
    const step = node("li"), head = node("p");
    head.append(node("code", event.command), node("span", event.seconds ? event.seconds.toFixed(1) + " s" : ""));
    step.append(head, ...event.lines.map((line, index) => {
      const text = node("code", line, / broken |^fail/.test(line) ? "bad" : "");
      text.style.setProperty("--n", index);
      return text;
    }));
    log.append(step);
  }
  box.shown = journey.machine.length;
  const last = journey.machine.at(-1);
  update(el("machine-name"), last.computer);
  const line = node("code", last.command + (last.lines[0] ? "  →  " + last.lines[0] : ""));
  peek.replaceChildren(line);
  update(el("machine-count"), journey.machine.length + (journey.machine.length === 1 ? " step" : " steps"));
  log.scrollTop = log.scrollHeight;
}

function changeText(proof) {
  const attempt = proof.attempts?.find(item => item.failed_check === null);
  if (attempt?.code) return attempt.code;
  if (proof.fix?.kind === "setting") return proof.fix.key + " → " + JSON.stringify(proof.fix.value);
  return "The exact change was not included in this recording.";
}

function renderReplies(proof) {
  const changes = proof.reply_difference || [];
  el("reply-difference").hidden = !changes.length;
  for (const [side, id] of [["old", "old-reply"], ["new", "new-reply"]]) {
    const reply = proof.replies?.[side];
    const fields = reply ? Object.keys(reply) : changes.filter(item => side === "old" ? item.was_present : item.is_present).map(item => item.field);
    const names = new Set(changes.map(item => item.field));
    const output = el(id);
    output.replaceChildren();
    output.append("{\n");
    fields.forEach((field, index) => {
      const difference = changes.find(item => item.field === field);
      const value = reply ? reply[field] : difference[side === "old" ? "before" : "after"];
      const line = "  " + JSON.stringify(field) + ": " + JSON.stringify(value);
      output.append(names.has(field) ? node("mark", line) : document.createTextNode(line));
      output.append(index === fields.length - 1 ? "\n" : ",\n");
    });
    output.append("}");
  }
}

function showPreserved(proof, journey) {
  const checked = proof.checks || {};
  const library = checked.library_unchanged === true ? "The library version is unchanged" : "The upgraded library is still here";
  el("preserved").replaceChildren(...[library, "The poster is still here", "The new expense is still here"]
    .map(text => node("li", "✓ " + text, "works")));
  update(el("repair-text"), proof.fix?.kind === "setting"
    ? "We put the " + proof.fix.key + " setting back to " + JSON.stringify(proof.fix.value) + "."
    : "We added a small adapter so settle-up accepts both reply formats.");
  update(el("change"), changeText(proof));
  update(el("removed"), checked.failure_returns ? "We took the fix away, and it broke again." : "");
  const later = journey.outlook?.result === "fragile" ? "If " + lower(journey.outlook.label) + ", settle-up breaks. " : "";
  update(el("before"), later + (failures[journey.failure] || (later ? "" : "Settle-up failed with today's reply.")));
  const balances = Object.entries(proof.balances_cents || {}).map(([name, cents]) =>
    name + " " + (cents < 0 ? "owes" : "gets") + " " + (Math.abs(cents) / 100).toFixed(2) + " INR.");
  update(el("after"), balances.join(" "));
}

function reasonWithoutFix(verdict, proof) {
  if (proof.attempts?.length && verdict !== "cannot_reproduce") return "No proposed fix passed all seven checks.";
  if (verdict === "outside_change") return "The earlier reply works here. We didn't change your app to accommodate this reply.";
  if (verdict === "either_one") return "Undoing only your change is not enough. The new reply also breaks the old app.";
  if (verdict === "cannot_reproduce") return proof.outlook?.result === "fragile" ? "I couldn't prove a safe fix for that reply. Your app still works today." : "The checks passed, so there was nothing to fix.";
  if (verdict === "not_sure") return proof.missing_evidence || "We couldn't verify enough evidence to propose a fix.";
  if (proof.attempts?.length) return "No proposed fix passed all seven checks.";
  return "";
}

async function verifyLock(reveal, expected) {
  const sorted = Object.fromEntries(Object.entries(reveal).sort(([a], [b]) => a.localeCompare(b, "en")));
  const json = JSON.stringify(sorted).replace(/[\u007f-\uffff]/g, char => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"));
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(json));
  return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("") === expected;
}

function renderReveal(value) {
  el("reveal").hidden = !value?.reveal;
  if (!value?.reveal) return;
  const reveal = value.reveal;
  if (unlocked === value.lock_code) return;
  unlocked = value.lock_code;
  const knownDay = catalogue.days.find(item => item.id === reveal.day);
  const knownReply = catalogue.replies.find(item => item.id === reveal.choice);
  const pairs = [["Day", knownDay?.name || reveal.day], ["Reply", knownReply?.label || reveal.choice], ["Salt", reveal.salt]];
  if (reveal.typed !== null && reveal.typed !== undefined) pairs.splice(2, 0, [reveal.choice === "own" ? "Whole reply" : "Typed value", reveal.typed]);
  el("reveal-data").replaceChildren(...pairs.flatMap(([key, text]) => [node("dt", key), node("dd", text)]));
  update(el("lock-check"), "Checking the lock code…");
  verifyLock(reveal, value.lock_code).then(ok => {
    if (unlocked === value.lock_code) update(el("lock-check"), ok ? "✓ The lock code matches." : "✕ The lock code did not match.");
  }).catch(() => {
    if (unlocked === value.lock_code) update(el("lock-check"), "? This browser could not verify the lock code.");
  });
}

function renderAnswer(journey) {
  const value = journey.status || {};
  const proof = journey.proof || {};
  const verdict = proof.verdict || value.verdict || journey.verdict;
  journey.outlook ||= proof.outlook || value.outlook;
  const labels = journey.outlook && verdict === "cannot_reproduce" ? [journey.outlook.result === "fragile" ? "It works. For now." : "It works today.",
    outlookText(journey)] : verdicts[verdict] || [];
  update(el("old-title"), journey.outlook ? "Today's reply" : "Old reply");
  update(el("new-title"), journey.outlook ? "Possible reply" : "New reply");
  update(el("difference-title"), journey.outlook ? "What could change in the reply" : "What changed in the reply");
  const expired = journey.state === "CANCELLED" && /expired/i.test(value.message || "");
  const unavailable = value.reason === "model_unavailable";
  const unmatched = value.reason === "complaint_unmatched";
  const last = unavailable ? "The AI couldn't be reached." : unmatched ? "That complaint didn't match a test." :
    expired ? "The case expired." : journey.state === "CANCELLED" ? "The case was cancelled." : "The case stopped.";
  update(el("verdict"), labels[0] || last);
  const detail = labels[1] || value.message || proof.message || journey.message || "";
  const examples = unmatched ? " Try: " + (value.examples || catalogue.examples).join(" ") : "";
  const next = unavailable ? " Try again in a moment or watch a recorded case." : expired ? " Start a fresh case when you're ready." :
    journey.state === "FAILED" ? " Try another day or watch a recorded case." : "";
  update(el("verdict-detail"), detail + examples + next);
  el("answer-recorded").hidden = mode === "recorded";
  const repaired = journey.fixed.length === 2 && journey.fixed.every(result => result === "P") &&
    Object.keys(proof.checks || {}).length === 7 && Object.values(proof.checks).every(Boolean);
  el("repair").hidden = !repaired;
  if (repaired) showPreserved(proof, journey);
  renderReplies(proof);
  const reason = repaired ? "" : reasonWithoutFix(verdict, {...value, ...proof});
  el("no-fix").hidden = !reason;
  update(el("no-fix"), reason);
  renderReveal(value);
  hooks.answer?.(journey, verdict, repaired);
  if (!journey.answerFocused) {
    journey.answerFocused = true;
    el("verdict").focus({preventScroll: true});
    el("workbench").scrollIntoView();
  }
}

function renderLive() {
  if (!live || mode !== "live") return;
  if (live.state === "CONFIRMING") return renderConfirmation();
  const done = terminal.has(live.state);
  renderJourney(live, done);
  if (done) renderAnswer(live);
}

function accept(value) {
  updateJourney(live, value);
  // A visitor may wait in another tab.
  document.title = terminal.has(value.state) ? (verdicts[value.verdict]?.[0] || "Case finished") + " · It Worked Yesterday" : "Investigating… · It Worked Yesterday";
  if (terminal.has(value.state)) {
    pendingCancel = false;
    if (readStored()?.id === value.id) storeCase(null);
  }
  renderLive();
}

async function poll(run) {
  if (run !== serial || !live) return;
  const active = live;
  const path = "/api/cases/" + active.info.id;
  try {
    const value = await request(path + "?since=" + active.cursor);
    if (run !== serial) return;
    if (mode === "live") notice("");
    accept(value);
    if (terminal.has(value.state)) {
      const finished = await request(path + "/proof");
      if (run !== serial) return;
      active.proof = finished.proof;
      if (mode === "live") renderAnswer(active);
      return;
    }
  } catch (error) {
    if (run !== serial) return;
    if (error.status === 404) {
      storeCase(null);
      active.state = "FAILED";
      active.status = {message: "This case is no longer available. Start a new case or watch a recorded case."};
      renderLive();
      return;
    }
    if (mode === "live") notice("Connection lost. I'll keep trying and continue from the last event.");
  }
  if (run === serial) polling = setTimeout(() => poll(run), 1000);
}

function beginPoll() {
  clearTimeout(polling);
  const run = ++serial;
  polling = setTimeout(() => poll(run), 500);
}

function readyPrompt() {
  if (backup) return;
  request("/api/health").then(health => {
    if (screen !== "start" && (screen !== "setup" || live && !terminal.has(live.state))) return;
    if (!health.ready) notice("The case worker is not ready. Try again in a moment or watch a recorded case.");
    else if (!health.cases_left_today) notice("Today's case budget is used up. You can watch a recorded case.");
    else notice("");
  }).catch(() => {
    if (screen === "start" || screen === "setup") notice("The service may be waking up. Try again in a moment or watch a recorded case.");
  });
}

function beginSetup() {
  mode = "live";
  stopPlayback();
  if (live && !terminal.has(live.state)) return renderLive();
  live = null;
  pendingCancel = false;
  clearTimeout(polling);
  serial++;
  unlocked = null;
  document.title = "It Worked Yesterday";
  notice("");
  el("case-form").hidden = false;
  el("confirmation").hidden = true;
  el("full-lock").hidden = true;
  el("submit").disabled = false;
  show("setup", true);
  readyPrompt();
}

async function newCase(event) {
  event.preventDefault();
  if (el("submit").disabled) return;
  const form = new FormData(el("case-form"));
  const data = {day: form.get("day"), choice: form.get("choice"), complaint: el("complaint").value};
  if (data.choice === "typed") data.typed = el("typed").value;
  if (data.choice === "own") data.typed = el("own").value;
  typedError("");
  typedError("", "own");
  el("submit").disabled = true;
  notice("I'm choosing a test for your complaint.");
  try {
    const value = await request("/api/cases", data);
    sessionChanged = true;
    const info = {...data, id: value.id, cancel: value.cancel_secret};
    if (!terminal.has(value.state)) storeCase(info);
    live = newJourney(info);
    notice("");
    accept(value);
    beginPoll();
  } catch (error) {
    if (error.field) { notice(""); typedError(error.message, error.field); }
    else notice(error.message + (error.status === 429 || error.status === 503 ? " Use Watch a recorded case to see a finished run." : ""));
    el("submit").disabled = false;
  }
}

async function confirm() {
  el("confirm").disabled = true;
  try { accept(await request("/api/cases/" + live.info.id + "/confirm", {test: "settle_total"})); }
  catch (error) { notice(error.message); el("confirm").disabled = false; }
}

async function cancel() {
  if (!live || pendingCancel) return;
  pendingCancel = true;
  renderLive();
  try { accept(await request("/api/cases/" + live.info.id + "/cancel", {secret: live.info.cancel})); }
  catch (error) { notice(error.message); pendingCancel = false; renderLive(); }
}

function stopPlayback() {
  clearTimeout(replayTimer);
  replay = null;
}

function recordedFinal() {
  const journey = replay.journey;
  const saved = replay.saved;
  journey.proof = saved.proof || saved;
  journey.status = saved;
  journey.state = saved.state || "CLOSED";
  journey.verdict = journey.proof.verdict;
  journey.active = null;
  if (journey.finishedRecording) {
    // An untimed recording still has real results, so show them without a timeline.
    for (const row of journey.proof.measurements || []) {
      if (row.reply_position === 6) journey.lanes.set(row.position + ":today", row);
      if (row.reply_position === row.position) journey.lanes.set(row.position + ":own", row);
    }
    journey.message = journey.proof.message || "This case is finished.";
    journey.cells = journey.proof.cells || [];
    journey.fixed = journey.proof.fixed_cells || [];
    journey.opened = journey.proof.opened || 0;
    replay.elapsed = journey.proof.seconds || 0;
  } else replay.elapsed = Math.min(replay.elapsed, replay.events.at(-1).at - replay.base);
  replay.finished = true;
  if (replay.events.length) showSeek();
  el("pause").hidden = true;
  renderJourney(journey, true);
  renderAnswer(journey);
}

function showSeek() {
  const events = replay.events, length = events.length ? events.at(-1).at - replay.base : 0;
  el("seek").value = length ? Math.min(1000, Math.round(replay.elapsed / length * 1000)) : 0;
  el("seek").setAttribute("aria-valuetext", shortTime(replay.elapsed));
  hooks.seek?.(replay);
}

function seek(share) {
  if (replay?.events.length) seekTo((replay.events.at(-1).at - replay.base) * share);
}

function seekTo(seconds) {
  if (!replay?.events.length) return;
  clearTimeout(replayTimer);
  const old = replay.journey;
  replay.journey = newJourney(old.info);
  replay.journey.guess = old.guess;
  replay.journey.rang = replay.journey.answerFocused = true;
  Object.assign(replay, {elapsed: seconds, index: 0, finished: false, wall: performance.now()});
  el("pause").hidden = false;
  while (replay.index < replay.events.length && replay.events[replay.index].at - replay.base <= replay.elapsed) {
    consume(replay.journey, replay.events[replay.index++]);
  }
  if (replay.index >= replay.events.length) return recordedFinal();
  renderJourney(replay.journey);
  showSeek();
  if (!replay.paused) playTick();
}

function playTick() {
  if (!replay || replay.paused || replay.finished || mode !== "recorded") return;
  const now = performance.now();
  replay.elapsed += (now - replay.wall) / 1000 * replay.speed;
  replay.wall = now;
  const journey = replay.journey;
  while (replay.index < replay.events.length && replay.events[replay.index].at - replay.base <= replay.elapsed) {
    consume(journey, replay.events[replay.index++]);
  }
  if (replay.index >= replay.events.length) return recordedFinal();
  renderJourney(journey);
  showSeek();
  replayTimer = setTimeout(playTick, 125);
}

function startRecording(saved, from) {
    stopPlayback();
    mode = "recorded";
    unlocked = null;
    const events = (saved.events || []).filter(event => Number.isFinite(event.at));
    const journey = newJourney({day: saved.reveal?.day || saved.day || "monday", complaint: saved.complaint});
    journey.finishedRecording = !events.length;
    replay = {saved, events, journey, from, elapsed: 0, index: 0, speed: 8, wall: performance.now(),
      base: events[0]?.at || 0, started: saved.started_at ||
        events.find(event => ["FREEZING", "REPRODUCING"].includes(event.state))?.at};
    el("speed-one").hidden = el("speed-eight").hidden = el("pause").hidden = el("seek-label").hidden = !events.length;
    el("speed-one").setAttribute("aria-pressed", "false");
    el("speed-eight").setAttribute("aria-pressed", "true");
    update(el("pause"), "Pause");
    const duration = (saved.proof || saved).seconds;
    update(el("recorded-time"), !events.length && duration ? "Finished in " + duration + " seconds" : "");
    notice("");
    hooks.recording?.(replay);
    if (!events.length) recordedFinal();
    else playTick();
}

async function watchRecorded() {
  const from = screen;
  notice("Finding the recorded case.");
  try {
    const value = await request("/api/recorded");
    const recordings = value.cases || [value.case];
    if (recordings.length === 1) return startRecording(recordings[0], from);
    const picker = el("recording-picker");
    el("recording-options").replaceChildren(...recordings.map(saved => {
      const day = catalogue.days.find(item => item.id === saved.reveal?.day)?.name || "Recorded day";
      const title = saved.proof?.outlook?.result === "fragile" ? "It works. For now." : verdicts[(saved.proof || saved).verdict]?.[0] || "Finished case";
      const button = node("button", day + " · " + title, "secondary");
      button.type = "button";
      button.onclick = () => { picker.close(); startRecording(saved, from); };
      return button;
    }));
    notice("");
    picker.showModal();
  } catch (error) { notice(error.message + " Try again in a moment."); }
}

function playbackSpeed(speed) {
  if (replay) replay.speed = speed;
  el("speed-one").setAttribute("aria-pressed", String(speed === 1));
  el("speed-eight").setAttribute("aria-pressed", String(speed === 8));
}

function back() {
  const source = replay?.from;
  stopPlayback();
  mode = "live";
  unlocked = null;
  if (live) renderLive();
  else if (source === "setup") beginSetup();
  else { show("start", true); readyPrompt(); }
}

function proofCheckText(name, value) {
  return (value === true ? "✓ works" : value === false ? "✕ broken" : "? unknown") + " · " + checkName(name);
}

function showProof() {
  const proof = (mode === "recorded" ? replay?.journey : live)?.proof;
  const body = el("proof-body");
  body.replaceChildren();
  if (!proof) body.append(node("p", "The case proof is still loading. Close this panel and try again."));
  else {
    body.append(node("h3", "Measured runs"));
    for (const row of proof.measurements || []) {
      const details = node("details");
      details.append(node("summary", "Checkpoint " + row.position + " · Reply " + row.reply_position + " · " + (results[row.result]?.[0] || "? unknown")));
      details.append(node("p", (row.seconds === undefined ? "" : row.seconds + " seconds · ") + (row.probe || "No computer was opened.")));
      details.append(node("pre", row.reply_sha256 || "No reply hash"));
      const runs = node("ol");
      for (const run of row.runs || []) runs.append(node("li", (results[run.result]?.[0] || "? unknown") +
        (run.seconds === undefined ? "" : " · " + run.seconds + " s") + (run.signature ? " · " + (failures[run.signature] || run.signature) : "")));
      details.append(runs);
      body.append(details);
    }
    if (!proof.measurements?.length) body.append(node("p", "No measured runs were saved for this case."));
    body.append(node("h3", "Fix attempts"));
    for (const attempt of proof.attempts || []) {
      const details = node("details");
      details.append(node("summary", "Fix " + attempt.number + " · " + (attempt.failed_check ? "rejected" : "passed") + ({memory: " · remembered", ai: " · written by the AI", rules: " · written by fixed rules, without the AI"}[attempt.by] || (attempt.remembered ? " · remembered" : ""))));
      details.append(node("p", attempt.failed_check ? (checks[attempt.failed_check] || attempt.failed_check) : "All seven checks passed."));
      if (attempt.code) {
        const code = node("pre", attempt.code);
        code.tabIndex = 0;
        details.append(code);
      }
      if (attempt.key) details.append(node("p", attempt.key + " → " + JSON.stringify(attempt.previous)));
      if (attempt.proof?.checks) {
        const list = node("ul");
        for (const [check, value] of Object.entries(attempt.proof.checks)) list.append(node("li", proofCheckText(check, value)));
        details.append(list);
      }
      const probe = attempt.proof?.probe;
      if (probe) details.append(node("p", "Computer: " + probe));
      for (const [name, observations] of Object.entries(attempt.proof?.runs || {})) {
        details.append(node("p", checks[name] || name));
        const runs = node("ol");
        for (const run of observations) runs.append(node("li", (results[run.result]?.[0] || "? unknown") +
          (run.seconds === undefined ? "" : " · " + run.seconds + " s")));
        details.append(runs);
      }
      body.append(details);
    }
    if (!proof.attempts?.length) body.append(node("p", "No fix was attempted."));
    body.append(node("h3", "Seven checks"));
    const list = node("ul");
    const names = ["new_reply", "old_reply", "reject_invalid", "library_unchanged" in (proof.checks || {}) ?
      "library_unchanged" : "upgraded_library", "poster", "new_expense", "failure_returns"];
    for (const name of names) list.append(node("li", proofCheckText(name, proof.checks?.[name])));
    body.append(list);
  }
  el("proof-drawer").showModal();
}

el("begin").onclick = beginSetup;
el("again").onclick = beginSetup;
el("home").onclick = () => {
  if (mode === "recorded") back();
  else if (live && !terminal.has(live.state)) renderLive();
  else { notice(""); if (screen === "start") backToTop(); else show("start", true); }
};
el("case-form").addEventListener("submit", newCase);
el("typed").addEventListener("input", () => { typedError(""); previewTyped(); });
el("own").addEventListener("input", () => typedError("", "own"));
el("confirm").onclick = confirm;
el("cancel-setup").onclick = cancel;
el("cancel-live").onclick = cancel;
el("copy-lock").onclick = async () => {
  try { await navigator.clipboard.writeText(el("full-lock").value); notice("Copied the full lock code."); }
  catch { el("full-lock").hidden = false; el("full-lock").select(); notice("The full lock code is selected for copying."); }
};
for (const button of document.querySelectorAll("[data-recorded]")) button.onclick = watchRecorded;
el("back-live").onclick = back;
el("speed-one").onclick = () => playbackSpeed(1);
el("speed-eight").onclick = () => playbackSpeed(8);
el("pause").onclick = () => {
  if (!replay || replay.finished) return;
  replay.paused = !replay.paused;
  replay.wall = performance.now();
  clearTimeout(replayTimer);
  update(el("pause"), replay.paused ? "Play" : "Pause");
  if (!replay.paused) playTick();
};
el("seek").addEventListener("input", event => seek(event.target.value / 1000));
el("show-proof").onclick = showProof;
el("machine-peek").onclick = () => { el("machine").scrollIntoView({block: "center"}); el("machine-log").focus({preventScroll: true}); };
setInterval(updateClock, 250);

async function initialise() {
  el("begin").disabled = true;
  for (;;) {
    try {
      catalogue = await request("/api/days");
      addOptions();
      el("begin").disabled = false;
      const restored = backup ? null : readStored();
      if (!sessionChanged && restored?.id) {
        live = newJourney(restored);
        if (mode === "live") {
          notice("Returning to your case from the last saved event.");
          renderJourney(live);
        }
        await poll(++serial);
      } else readyPrompt();
      return;
    } catch {
      notice("The service may be waking up. I'll try again.");
      await new Promise(resolve => setTimeout(resolve, 1200));
    }
  }
}
initialise();
