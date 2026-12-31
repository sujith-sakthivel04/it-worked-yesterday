"use strict";

/* After a proven fix: open one more copy of today, put the fix in, and let the visitor keep it or undo it. */
const putting = {run: 0, journey: null, job: null, by: 0, steps: new Map(), guard: []};
const putWords = {before: ["Broken", "bad"], after: ["Works", "good"], undone: ["Undone", ""], stuck: ["Not undone", "bad"]};

function putStep(name, text, good) {
  putting.steps.set(name, [text, good]);
  el("put-steps").replaceChildren(...[...putting.steps].map(([, [line, fine]]) => node("li", (fine === null ? "" : fine ? "✓ " : "✕ ") + line, fine === false ? "broken" : "works")));
}

function putWord(name) {
  const [word, kind] = putWords[name], big = el("put-word");
  if (big.textContent === word && big.dataset.kind === kind) return;
  update(big, word);
  big.dataset.kind = kind;
  // Undoing folds the word back the way it came.
  if (!calm.matches) big.animate(name === "undone" ? [{transform: "perspective(60rem) rotateY(-80deg)", opacity: 0}, {transform: "none", opacity: 1}] : kind === "good" ?
    [{fontVariationSettings: '"wdth" 62, "wght" 300', transform: "skewX(-16deg)"}, {fontVariationSettings: '"wdth" 108, "wght" 850', transform: "none"}] :
    [{fontVariationSettings: '"wdth" 108, "wght" 850', transform: "none"}, {fontVariationSettings: '"wdth" 62, "wght" 800', transform: "rotate(-2.5deg)"}, {transform: "none"}],
  {duration: 620, easing: "cubic-bezier(.2, 1.4, .3, 1)"});
}

function putEvent(event) {
  if (event.type === "state") update(el("put-says"), event.message);
  if (event.type === "computers") putStep("open", "One more copy of today is open", null);
  if (event.type === "applied") {
    putWord(event.step === "undone" && !event.same ? "stuck" : event.step);
    if (event.step === "before") putStep("before", "Before the fix, settle-up " + (event.result === "F" ? "crashes" : "gave an unexpected result"), event.result !== "F" ? null : false);
    if (event.step === "after") {
      putStep("after", "With the fix, both replies work", event.result === "P" && event.old === "P");
      putStep("files", event.files.length === 1 ? "Only " + event.files[0] + " changed" : "Files changed: " + event.files.length, event.files.length === 1);
      putStep("work", "The poster and the new expense are still there", event.kept);
    }
    if (event.step === "undone") {
      putStep("undone", "After the undo, every file is the same as before", event.same);
      if (event.result === "F") putStep("again", "Settle-up crashes again, because the fix is out", null);
    }
    tone(event.step === "after" && event.result === "P" ? "good" : event.step === "undone" && event.same ? "back" : "crack");
  }
  if (event.type === "decide") putting.by = event.by;
  if (event.type === "guarded") {
    putting.guard.push(event);
    putStep("guard-" + event.reply, "Guard: if " + lower(event.label) + ", the app " + (event.result === "P" ? "works" : event.result === "F" ? "still refuses it" : "gave no clear answer"), event.result === "P" ? true : null);
  }
}

function renderPut(journey, repaired) {
  const box = el("put-in"), live_ = mode === "live" && !backup;
  if (putting.journey !== journey) {
    putting.run++;
    Object.assign(putting, {journey, job: null, by: 0, steps: new Map(), guard: [], cursor: 0});
    el("put-steps").replaceChildren();
    el("put-view").hidden = true;
    update(el("put-says"), "Nothing changes until you say so. I'll open one more copy of today, put the fix in, and test it again. You can undo it.");
  }
  box.hidden = !repaired || !live_ || !journey.info.cancel;
  putButtons();
}

function putButtons() {
  const job = putting.job, open = job && !terminal.has(job.state), choosing = open && job.state === "DECIDING" && !putting.chose;
  el("put-start").hidden = !!open;
  update(el("put-start"), job ? "Put it in again" : "Approve the fix");
  el("put-undo").hidden = el("put-keep").hidden = !choosing;
  el("put-time").hidden = !choosing;
}

async function putIn() {
  const run = ++putting.run, source = putting.journey;
  Object.assign(putting, {steps: new Map(), guard: [], by: 0, cursor: 0, chose: null});
  el("put-start").disabled = true;
  el("put-steps").replaceChildren();
  try {
    putting.job = await request("/api/cases/" + source.info.id + "/apply", {});
    putting.secret = putting.job.cancel_secret;
    el("put-view").hidden = false;
    update(el("put-word"), "Opening");
    el("put-word").dataset.kind = "";
    el("put-in").scrollIntoView({behavior: calm.matches ? "instant" : "smooth"});
    putPoll(run);
  } catch (error) { update(el("put-says"), error.message); }
  el("put-start").disabled = false;
  putButtons();
}

async function putPoll(run) {
  if (run !== putting.run) return;
  try {
    const value = await request("/api/cases/" + putting.job.id + "?since=" + putting.cursor);
    if (run !== putting.run) return;
    for (const event of value.events) { putting.cursor = event.seq; putEvent(event); }
    putting.offset = Date.now() / 1000 - value.server_time;
    putting.job = value;
    if (value.queue_place > 1) update(el("put-says"), "You're number " + value.queue_place + " in line.");
    putButtons();
    if (terminal.has(value.state)) return update(el("put-says"), value.message);
  } catch (error) {
    if (run !== putting.run) return;
    if (error.status === 404) { putting.job = null; update(el("put-says"), "That copy is gone. The shared app didn't change."); return putButtons(); }
    update(el("put-says"), "Connection lost. I'll keep trying.");
  }
  setTimeout(putPoll, 700, run);
}

async function putChoose(choice) {
  putting.chose = choice;
  putButtons();
  try { await request("/api/cases/" + putting.job.id + "/decide", {secret: putting.secret, choice}); }
  catch (error) { putting.chose = null; update(el("put-says"), error.message); putButtons(); }
}

el("put-start").onclick = putIn;
el("put-undo").onclick = () => putChoose("undo");
el("put-keep").onclick = () => putChoose("keep");
setInterval(() => {
  if (el("put-time").hidden) return;
  const left = Math.max(0, putting.by - (Date.now() / 1000 - (putting.offset || 0)));
  el("put-time").style.setProperty("--left", Math.min(1, left / 45).toFixed(3));
  update(el("put-time").firstElementChild, Math.ceil(left) + " seconds to choose");
}, 250);
