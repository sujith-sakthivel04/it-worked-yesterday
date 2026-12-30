"use strict";
// The start page, the guesses and the case report. app.js runs the case itself.

const NAMES = {your_change: "My change", outside_change: "Their change", both_together: "Both together",
  either_one: "Either one alone", cannot_reproduce: "Nothing is broken", not_sure: "Not sure"};
const HOURS = ["09:10", "10:00", "11:30", "13:15", "15:40", "Now"];
const SAYS = [
  "09:10. It works, but your whole day is gone.",
  "10:00. It works at last. You lost the upgrade, the notes, the poster and the expense.",
  "11:30. Still broken, and now the packing note is gone too.",
  "13:15. Still broken, and the meetup note is gone too.",
  "15:40. Still broken, and your poster and new expense are gone.",
  "Now. Settle-up crashes. Everything you made today is still here."];
const FIXED = "Now, with a small fix. It works, and nothing is missing. That is the agent's job.";
let measured, soundOn = false, audio;

function many(tag, texts, className) { return texts.map(text => node(tag, text, className)); }

/* The day */
const resting = {name: "", timer: 0};
function setHour(hour, fixed = false) {
  clearTimeout(resting.timer);
  const desk = el("desk");
  desk.dataset.time = hour;
  desk.dataset.works = String(fixed || hour <= 2);
  desk.dataset.fixed = String(fixed);
  document.body.dataset.fixed = String(fixed);
  el("clock").value = hour;
  el("clock").setAttribute("aria-valuetext", HOURS[hour - 1]);
  update(el("clock-says"), fixed ? FIXED : SAYS[hour - 1]);
  [...el("hours-shown").children].forEach((item, index) => item.classList.toggle("at", index + 1 === hour));
  stage.hour(hour);
  stage.fix(fixed);
}

function openingShot() {
  if (scrollY > 40 || location.hash || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  // The day builds up copy by copy, then the last one breaks.
  let hour = 1;
  stage.hour(1, true);
  const next = () => { stage.hour(++hour); if (hour < 6) resting.timer = setTimeout(next, 430); };
  resting.timer = setTimeout(next, 900);
}

function dragDay(event) {
  const slot = el("day-slot"), from = Number(el("clock").value), start = event.clientX, step = Math.max(46, slot.clientWidth / 7);
  let hour = from;
  slot.setPointerCapture(event.pointerId);
  slot.classList.add("held");
  const move = next => {
    const raw = Math.min(6, Math.max(1, from + (next.clientX - start) / step));
    if (Math.round(raw) !== hour) { hour = Math.round(raw); setHour(hour); tone("tick"); }
    stage.hour(raw);
  };
  const stop = () => { slot.classList.remove("held"); slot.removeEventListener("pointermove", move); stage.hour(hour); };
  slot.addEventListener("pointermove", move);
  slot.addEventListener("pointerup", stop, {once: true});
  slot.addEventListener("pointercancel", stop, {once: true});
}

/* Break it yourself */
const daySwitch = [["monday", "I upgraded a library", "Pydantic 1.10.27 → 2.14.4"], ["tuesday", "I edited a setting", "currency: \"INR\" → \"inr\""]];
const replySwitch = [["unchanged", null, "The same as before"], ["number", null, "The reference as a number"], ["renamed", null, "\"rate\" renamed to \"price\""],
  ["not_recorded", null, "We never saved the reply"], ["typed", "\"A12\"", "The reference \"A12\""], ["typed", "null", "An empty reference"], ["typed", "10.5", "The reference 10.5"]];
const whys = {
  both_together: "The old app handles the new reply. Today's app handles the old reply. Only the new pair fails, so neither change is guilty alone.",
  your_change: "The old app works with both replies. Today's app fails with both. The service is innocent.",
  outside_change: "The new reply breaks even the old app, which you never touched.",
  either_one: "Your change breaks it, and so does theirs. Undoing just one won't help.",
  cannot_reproduce: "Today's app works with today's reply. There is nothing to fix.",
  not_sure: "Without today's reply there is nothing to test, so the agent says so instead of guessing."};
const picked = {day: "monday", reply: 1, fixed: false, seen: false};

function switchButtons(holder, rows, isOn, choose) {
  holder.replaceChildren(...rows.map((row, index) => {
    const button = node("button", undefined, "choice");
    button.type = "button";
    button.append(node("strong", row[0]));
    if (row[1]) button.append(node("code", row[1]));
    button.setAttribute("aria-pressed", String(isOn(index)));
    button.onclick = () => {
      choose(index);
      [...holder.children].forEach((item, at) => item.setAttribute("aria-pressed", String(isOn(at))));
      picked.fixed = false;
      renderTry(true);
    };
    return button;
  }));
}

function lossText(rollback) {
  if (!rollback) return "Rolling back can't help. No earlier copy handles today's reply.";
  if (!rollback.lost.length) return "";
  const names = {"library upgrade": "the upgrade", notes: "your later notes", poster: "the poster", "new expense": "the new expense"};
  const lost = rollback.lost.map(item => names[item] || item);
  const last = lost.pop();
  return "Rolling back to " + HOURS[rollback.position - 1] + " works too, but you lose " + (lost.length ? lost.join(", ") + " and " : "") + last + ".";
}

function measuredCase() {
  const [choice, typed] = replySwitch[picked.reply];
  return measured?.cases.find(item => item.day === picked.day && item.choice === choice && item.typed === typed);
}
const beamFor = day => measured?.cases.find(item => item.day === day && item.choice === "unchanged")?.lane || [];
const patched = lane => [...lane.slice(0, 5), "P"];

function copies(holder, lanes, focusable) {
  holder.replaceChildren(...HOURS.map((hour, index) => {
    const item = node(focusable ? "button" : "div", undefined, "copy");
    if (focusable) {
      item.type = "button";
      item.setAttribute("aria-pressed", "false");
      item.onclick = () => {
        const on = item.getAttribute("aria-pressed") !== "true";
        for (const other of holder.children) other.setAttribute("aria-pressed", String(other === item && on));
        stage.focus(on ? index + 1 : 0);
      };
    }
    item.append(node("b", hour));
    lanes.forEach((lane, at) => {
      const [text, style] = results[lane[index]] || ["", ""];
      item.append(node("span", (at ? "Today's reply: " : "Yesterday's reply: "), "sr-only"), node("span", text, style));
    });
    return item;
  }));
}

function renderTry(again = false) {
  if (!measured) return;
  const found = measuredCase();
  el("try-fix").hidden = !found?.fixed;
  update(el("try-fix"), picked.fixed ? "Take the fix out" : "Slide in the fix");
  if (!found) {
    copies(el("try-copies"), [], true);
    aimBench();
    update(el("try-verdict"), "We haven't measured this pair.");
    update(el("try-why"), "Run it for real to find out.");
    update(el("try-rollback"), "");
    return;
  }
  const own = beamFor(picked.day), lanes = picked.fixed ? [patched(own), patched(found.lane)] : [own, found.lane];
  copies(el("try-copies"), lanes, true);
  stage.focus(0);
  aimBench(again);
  const broken = !["cannot_reproduce", "not_sure"].includes(found.verdict);
  update(el("try-verdict"), picked.fixed ? "Both replies get through." : verdicts[found.verdict][0]);
  update(el("try-why"), picked.fixed ? "The fix sits in front of today's copy. Your upgrade, notes, poster and expense stay where they are." : whys[found.verdict]);
  update(el("try-rollback"), broken && !picked.fixed ? lossText(found.rollback) + (found.fixed ? " The fix loses nothing." : "") : "");
}

function aimBench(again = false) {
  if (resting.name !== "try") return;
  const found = measuredCase(), own = beamFor(picked.day), today = found?.lane || [];
  stage.lanes(picked.fixed ? patched(own) : own, picked.fixed ? patched(today) : today, again);
  stage.fix(picked.fixed);
}

/* Only the scene in view owns the glass. */
function enterScene(name) {
  if (resting.name === name) return;
  resting.name = name;
  stage.focus(0);
  stage.open(0);
  if (name === "day") { stage.lanes([], []); stage.fix(el("desk").dataset.fixed === "true"); }
  if (name === "try") { stage.lanes([], []); aimBench(true); }
  if (name === "game") { stage.fix(false); showRound(); }
  if (name === "case") hooks.scene?.();
}

function showRound(again = true) {
  if (resting.name !== "game") return;
  const item = game.shown;
  stage.lanes(item ? beamFor(item.day) : [], item ? item.lane : [], again);
}

function runForReal() {
  const [choice, typed] = replySwitch[picked.reply];
  beginSetup();
  if (screen !== "setup" || el("case-form").hidden) return;
  document.querySelector('[name=day][value="' + picked.day + '"]').checked = true;
  document.querySelector('[name=choice][value="' + choice + '"]').checked = true;
  toggleTyped();
  if (choice === "typed") { el("typed").value = typed; previewTyped(); }
  scrollTo(0, 0);
}

/* Beat the AI */
const rounds = ["typed-digits", "monday-number", "tuesday-number", "monday-renamed", "tuesday-renamed"];
const game = {round: 0, you: [], ai: [], shown: null};
const before = {currency: "INR", rate: 83.2, reference: "1042"};

function clues(item) {
  const reply = item.choice === "number" ? {...before, reference: 1042} : item.choice === "renamed" ?
    {currency: "INR", price: 83.2, reference: "1042"} : item.choice === "typed" ? {...before, reference: JSON.parse(item.typed)} : before;
  const yours = daySwitch.find(row => row[0] === item.day);
  const list = node("div", undefined, "clues");
  const mine = node("div");
  mine.append(node("h3", "Your side"), node("p", yours[1] + "."), node("code", yours[2]));
  const theirs = node("div");
  theirs.append(node("h3", "Their side"), node("p", "The service sent this before, and this now."),
    node("code", JSON.stringify(before)), node("code", JSON.stringify(reply)));
  list.append(mine, theirs);
  return list;
}

function renderGame(focus = false) {
  const box = el("game");
  game.shown = null;
  showRound();
  if (game.round >= rounds.length) {
    const mine = game.you.filter(Boolean).length, theirs = game.ai.filter(Boolean).length;
    const line = node("h3", "You got " + mine + " of 5. The AI got " + theirs + ".", "big-answer");
    line.tabIndex = -1;
    const again = node("button", "Play again", "secondary");
    again.type = "button";
    again.onclick = () => { Object.assign(game, {round: 0, you: [], ai: []}); renderGame(true); el("guess").scrollIntoView(); };
    box.replaceChildren(line, node("p", "The agent got all five, because it ran the old copies instead of reading the changes. " +
      (mine === 5 ? "So did you. Nicely reasoned." : "The clues alone were never quite enough.")), again);
    if (focus) line.focus({preventScroll: true});
    return;
  }
  const item = measured.cases.find(row => row.id === rounds[game.round]);
  const title = node("h3", "Day " + (game.round + 1) + " of 5. What broke settle-up?");
  title.tabIndex = -1;
  const answers = node("div", undefined, "answers");
  const reveal = node("div", undefined, "game-reveal");
  reveal.setAttribute("role", "status");
  for (const name of ["your_change", "outside_change", "both_together", "either_one", "cannot_reproduce"]) {
    const button = node("button", NAMES[name], "answer");
    button.type = "button";
    button.onclick = () => {
      const right = name === item.verdict;
      game.you.push(right);
      game.ai.push(item.ai === item.verdict);
      for (const other of answers.children) other.disabled = true;
      button.classList.add(right ? "right" : "wrong");
      [...answers.children].find(other => other.textContent === NAMES[item.verdict]).classList.add("right");
      const next = node("button", game.round === 4 ? "See the score" : "Next day", "primary");
      next.type = "button";
      next.onclick = () => { game.round++; renderGame(true); };
      const words = node("div");
      words.append(node("p", (right ? "Right. " : "Not quite. ") + verdicts[item.verdict][0], "big-answer"), node("p", whys[item.verdict]),
        node("p", "The AI said “" + NAMES[item.ai].toLowerCase() + "”" + (item.ai === item.verdict ? ", which is right." : "."), "ai-said"), next);
      reveal.replaceChildren(words);
      game.shown = item;
      showRound();
      tone(right ? "good" : "bad");
    };
    answers.append(button);
  }
  const ask = node("div", undefined, "ask");
  ask.append(title, answers, reveal);
  box.replaceChildren(ask, clues(item));
  if (focus) title.focus({preventScroll: true});
}

/* Results */
const methods = [
  ["agent", "This agent", () => "yes"],
  ["rollback", "Rolling back to the last copy that worked", item => item.undo === "P" ? "yes" : item.undo === "F" ? "no" : "unsure",
    item => item.undo === "P" ? "Rolling back worked." : item.undo === "F" ? "Rolling back left it broken." : "There was no good copy to roll back to."],
  ["history", "Testing old copies with only today's reply", item => item.history === null ? "unsure" : item.history === item.verdict ? "yes" : "no",
    item => item.history === null ? "Old copies alone couldn't tell." : "Old copies alone said “" + NAMES[item.history].toLowerCase() + "”."],
  ["ai", "AI reading the changes", item => item.ai === item.verdict ? "yes" : item.ai === "not_sure" ? "unsure" : "no",
    item => "The AI said “" + NAMES[item.ai].toLowerCase() + "”."]];
const tally = {agent: ["right", "not sure", "wrong"], rollback: ["works again", "no such copy", "still broken"],
  history: ["right", "can't tell", "wrong"], ai: ["right", "not sure", "wrong"]};

function renderScore() {
  el("score").replaceChildren(...methods.map(([key, name, mark]) => {
    const row = node("div", undefined, "score-row");
    const slats = node("div", undefined, "slats");
    slats.setAttribute("aria-hidden", "true");
    measured.cases.forEach((item, index) => { const slat = node("i", undefined, mark(item)); slat.dataset.at = index; slats.append(slat); });
    row.append(node("h3", name), node("p", measured.methods[key].map((count, kind) => count ? count + " " + tally[key][kind] : "").filter(Boolean).join(", ")), slats);
    return row;
  }));
  const pick = at => {
    const item = measured.cases[at];
    el("case-pick").value = at + 1;
    for (const slat of el("score").querySelectorAll("i")) slat.classList.toggle("on", Number(slat.dataset.at) === at);
    const yours = daySwitch.find(row => row[0] === item.day), theirs = replySwitch.find(row => row[0] === item.choice && row[1] === item.typed);
    const title = item.other || yours[1] + ". " + (theirs ? "They send: " + theirs[2].replace(/^The /, "the ").replace(/^We /, "we ").replace(/^An /, "an ") : "The reply had a different value");
    el("case-story").replaceChildren(node("b", title + "."), document.createTextNode(" " + (item.verdict === "not_sure" ? "The right answer was “not sure”." : verdicts[item.verdict][0]) + " " +
      methods.slice(1).map(row => row[3](item)).join(" ")));
  };
  el("case-pick").oninput = event => { pick(event.target.value - 1); tone("tick"); };
  el("score").onpointermove = event => { const at = event.target.dataset?.at; if (at !== undefined && Number(at) !== el("case-pick").value - 1) pick(Number(at)); };
  pick(1);
  const live = measured.live;
  update(el("live-record"), "On real Fly computers so far: " + live.cases + " cases, " + live.right_cause + " with the right cause and " +
    live.fixed + " with a proven fix. One AI fix failed its checks, and one case stopped when a saved reply couldn't be read.");
}

/* During and after a case */
const stageNames = [["FREEZING", "Check the saved replies"], ["REPRODUCING", "Run today's copy"], ["SCANNING", "Open earlier copies"],
  ["COMPARING", "Compare"], ["FIXING", "Write a fix"], ["PROVING", "Prove it"]];

function renderStages(journey, finished) {
  const reached = stageNames.findIndex(([state]) => state === journey.state);
  if (reached >= 0) journey.stage = reached;
  const at = journey.stage ?? -1;
  const holder = el("stages");
  if (holder.children.length !== 6) holder.replaceChildren(...many("li", stageNames.map(row => row[1])));
  const fixed = journey.fixed.length === 2;
  [...holder.children].forEach((item, index) => {
    const done = index < at || finished && index <= at && (index < 4 || fixed);
    const state = done ? "done" : index === at && !finished ? "now" : "";
    if (item.className !== state) item.className = state;
    if (state === "now") item.setAttribute("aria-current", "step"); else item.removeAttribute("aria-current");
  });
}

function renderPredict(journey, finished) {
  const box = el("predict");
  box.hidden = finished || journey.finishedRecording || journey.state === "QUEUED";
  const locked = !!journey.verdict;
  if (box.hidden || box.journey === journey && box.guess === journey.guess && box.locked === locked) return;
  box.journey = journey;
  box.guess = journey.guess;
  box.locked = locked;
  const answers = node("div", undefined, "answers");
  for (const name of ["your_change", "outside_change", "both_together", "either_one", "cannot_reproduce"]) {
    const button = node("button", NAMES[name], "answer");
    button.type = "button";
    button.setAttribute("aria-pressed", String(journey.guess === name));
    button.disabled = locked;
    button.onclick = () => { journey.guess = name; renderPredict(journey, false); };
    answers.append(button);
  }
  box.replaceChildren(node("h2", "What's your guess?"), node("p", locked ? "The answer is in. Now for the fix." :
    journey.guess ? "You can change it until the answer arrives." : "Pick one while the agent works."), answers);
}

function earlierCopy(journey) {
  const lane = position => journey.lanes.get(position + ":today")?.result;
  if (lane(6) !== "F") return undefined;
  for (let position = 5; position >= 1; position--) if (lane(position) === "P") return position;
  return null;
}

function renderRollback(journey, verdict, repaired) {
  const box = el("rollback");
  const position = earlierCopy(journey);
  box.hidden = position === undefined || !journey.info.day || !Object.hasOwn(whys, verdict) || verdict === "not_sure";
  if (box.hidden) return;
  const lost = !position ? [] : [...(journey.info.day === "monday" && position < 3 ? ["The library upgrade"] : []),
    ...(position < 5 ? ["Your later notes"] : []), "The poster", "The new expense"];
  const old = node("div", undefined, "undo");
  old.append(node("h3", position ? "Roll back to " + HOURS[position - 1] : "Roll back"));
  if (position) {
    old.append(node("p", "Settle-up works again, and you lose:"));
    const list = node("ul");
    list.append(...many("li", lost));
    old.append(list);
  } else old.append(node("p", "It doesn't help. None of the earlier copies we tested works with today's reply."));
  const keep = node("div", undefined, "keep-work");
  keep.append(node("h3", repaired ? "Keep today and add the fix" : "Keep today"), node("p", repaired ?
    "Settle-up works with both replies, and you lose nothing." : "Nothing is lost, and now you know where to look."));
  box.replaceChildren(node("h2", "What if you had just rolled back?"), old, keep);
}

function reportText(journey) {
  const value = journey.status || {}, proof = journey.proof || {};
  const say = result => (results[result]?.[0] || "not needed").replace(/^[✓✕?] /, "");
  const day = catalogue.days.find(item => item.id === journey.info.day);
  const lines = ["# It worked yesterday: case report", "", "**" + el("verdict").textContent + "** " + el("verdict-detail").textContent, "",
    "- Complaint: " + (journey.info.complaint || value.complaint || "not saved"), "- Day: " + (day?.name || "unknown"),
    "- Time: " + (value.seconds ?? proof.seconds ?? "unknown") + " seconds", "- Computers opened: " + journey.opened,
    "- Lock code: " + (value.lock_code || "not saved"), ""];
  if (mode === "recorded") lines.push("This report comes from a recorded real run.", "");
  if (el("page-mode")?.textContent === "LOCAL TEST" || document.querySelector(".mode")?.textContent === "LOCAL TEST") lines.push("This was a local test, not a run on Fly.", "");
  if (journey.cells.length) {
    lines.push("| App | Old reply | New reply |", "|---|---|---|", "| Old app | " + say(journey.cells[0]) + " | " + say(journey.cells[1]) + " |",
      "| Today's app | " + say(journey.cells[2]) + " | " + say(journey.cells[3]) + " |");
    if (journey.fixed.length === 2) lines.push("| Today + fix | " + say(journey.fixed[0]) + " | " + say(journey.fixed[1]) + " |");
    lines.push("");
  }
  if (journey.lanes.size) {
    lines.push("| Copy | Reply it had then | Today's reply |", "|---|---|---|");
    for (let i = 1; i <= 6; i++) lines.push("| " + HOURS[i - 1] + " | " + say(journey.lanes.get(i + ":own")?.result) + " | " + say(journey.lanes.get(i + ":today")?.result) + " |");
    lines.push("");
  }
  if (Object.keys(proof.checks || {}).length) lines.push("## Checks on the fix", "", ...Object.entries(proof.checks).map(([name, ok]) => "- " + (ok ? "passed: " : "failed: ") + (checks[name] || name)), "");
  if (journey.fixed.length === 2) lines.push("## The change", "", "```", changeText(proof).trimEnd(), "```", "");
  lines.push("The exchange-rate service is simulated. We tested these inputs only.", "");
  return lines.join("\n");
}

function saveReport() {
  const journey = mode === "recorded" ? replay?.journey : live;
  if (!journey) return;
  const link = node("a");
  link.href = URL.createObjectURL(new Blob([reportText(journey)], {type: "text/markdown"}));
  link.download = "case-report.md";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  notice("Saved case-report.md.");
}

/* Cases seen in this browser, and links to them */
const historyKey = "iwy.cases";
function readHistory() {
  try { return JSON.parse(localStorage.getItem(historyKey)).filter(item => /^[0-9a-f]{40}$/.test(item.id)); } catch { return []; }
}
function writeHistory(items) { try { localStorage.setItem(historyKey, JSON.stringify(items.slice(0, 6))); } catch { /* Optional. */ } }

function remember(journey, verdict) {
  if (!journey.info.id || !verdict || journey.remembered) return;
  journey.remembered = true;
  writeHistory([{id: journey.info.id, day: journey.info.day, verdict}, ...readHistory().filter(item => item.id !== journey.info.id)]);
  renderHistory();
}

function renderHistory() {
  const items = backup ? [] : readHistory();
  el("your-cases").hidden = !items.length;
  el("case-list").replaceChildren(...items.map(item => {
    const line = node("li");
    const button = node("button", (item.day === "tuesday" ? "Tuesday" : "Monday") + " · " + (verdicts[item.verdict]?.[0] || "Finished"), "secondary");
    button.type = "button";
    button.onclick = () => openCase(item.id);
    line.append(button);
    return line;
  }));
}

async function openCase(id) {
  notice("Opening the saved case.");
  try {
    const saved = await request("/api/cases/" + id + "/proof");
    startRecording(saved, "start");
    replay.shareable = true;
  } catch (error) {
    if (error.status === 404) { writeHistory(readHistory().filter(item => item.id !== id)); renderHistory(); }
    notice(error.status === 404 ? "That case is no longer on this site. You can watch a recorded case." :
      error.status === 409 ? "That case is still running. Try the link again in a few minutes." : "I couldn't open that case. Try again in a moment.");
  }
}

async function shareCase() {
  const id = (mode === "recorded" ? replay?.saved : live?.status)?.id;
  if (!id) return;
  const link = location.origin + location.pathname + "#case=" + id;
  try { await navigator.clipboard.writeText(link); notice("Link copied. Anyone who opens it can see this case, including your complaint."); }
  catch { notice("Copy this link: " + link); }
}

/* Sound is off until the visitor turns it on. */
function tone(kind) {
  if (!soundOn) return;
  audio ||= new AudioContext();
  const notes = {open: [[330, 0]], good: [[523, 0], [659, .1], [784, .2]], bad: [[262, 0], [208, .14]], tick: [[880, 0]], pass: [[1174, 0]]}[kind];
  if (kind === "crack") return shatter();
  for (const [pitch, wait] of notes) {
    const wave = audio.createOscillator(), level = audio.createGain(), at = audio.currentTime + wait;
    wave.type = "triangle";
    wave.frequency.value = pitch;
    level.gain.setValueAtTime(.0001, at);
    level.gain.exponentialRampToValueAtTime(kind === "tick" || kind === "pass" ? .04 : .16, at + .01);
    level.gain.exponentialRampToValueAtTime(.0001, at + (kind === "tick" ? .06 : .3));
    wave.connect(level).connect(audio.destination);
    wave.start(at);
    wave.stop(at + .35);
  }
}

function shatter() {
  const long = .5, noise = audio.createBuffer(1, audio.sampleRate * long, audio.sampleRate), data = noise.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = (Math.random() * 2 - 1) * Math.exp(-i / data.length * 9) * (Math.random() < .12 ? 1 : .25);
  const source = audio.createBufferSource(), filter = audio.createBiquadFilter(), level = audio.createGain();
  source.buffer = noise;
  filter.type = "highpass";
  filter.frequency.value = 2600;
  level.gain.value = .35;
  source.connect(filter).connect(level).connect(audio.destination);
  source.start();
}

hooks.journey = (journey, finished) => {
  renderStages(journey, finished);
  renderPredict(journey, finished);
  hooks.scene = () => {
    if (resting.name !== "case") return;
    const lane = name => HOURS.map((_, index) => journey.lanes.get(index + 1 + ":" + name)?.result || null);
    const own = lane("own"), today = lane("today"), fixed = journey.fixed.length === 2 && journey.fixed.every(result => result === "P");
    if (hooks.drawn !== journey) { hooks.drawn = journey; stage.lanes([], []); }
    hooks.lane = today.map((result, index) => fixed && index === 5 ? "P" : result || own[index] || "-");
    hooks.day = journey.info.day;
    stage.lanes(fixed ? patched(own) : own, fixed ? patched(today) : today);
    stage.fix(fixed);
    stage.open(journey.active);
  };
  hooks.scene();
  if (journey.heard !== journey.opened) { if (journey.heard !== undefined && !finished) tone("open"); journey.heard = journey.opened; }
};
hooks.answer = (journey, verdict, repaired) => {
  renderRollback(journey, verdict, repaired);
  const guess = el("your-guess");
  guess.hidden = !journey.guess || !Object.hasOwn(whys, verdict);
  update(guess, guess.hidden ? "" : "You guessed “" + NAMES[journey.guess].toLowerCase() + "”. " + (journey.guess === verdict ? "You were right." : "Not this time."));
  el("share-case").hidden = backup || !/^[0-9a-f]{40}$/.test((mode === "recorded" ? replay?.saved : journey.status)?.id || "") ||
    mode === "recorded" && replay.from !== "start" || mode === "recorded" && !replay.shareable;
  if (mode === "live") remember(journey, verdict);
  if (!journey.rang) { journey.rang = true; tone(repaired || verdict === "cannot_reproduce" ? "good" : "bad"); }
};

el("hours-shown").replaceChildren(...many("span", HOURS));
stage.onland = result => tone(result === "F" ? "crack" : "pass");
stage.scene(el("day-slot"), {layout: "day", sky: "day", result: position => position > 2 ? "F" : "P", day: () => "monday"});
stage.scene(el("setup-slot"), {layout: "day", sky: "night", result: () => "-", day: () => document.querySelector("[name=day]:checked")?.value || "monday"});
stage.scene(el("try-slot"), {layout: "row", sky: "night", day: () => picked.day,
  result: position => picked.fixed && position === 6 ? "P" : measuredCase()?.lane[position - 1] || "-"});
stage.scene(el("game-slot"), {layout: "row", sky: "night", day: () => measured?.cases.find(row => row.id === rounds[game.round])?.day || "monday",
  result: position => game.shown?.lane[position - 1] || "-"});
stage.scene(el("case-slot"), {layout: "row", sky: "night", day: () => hooks.day || "monday", result: position => hooks.lane?.[position - 1] || "-"});
setHour(6);
openingShot();
el("day-slot").addEventListener("pointerdown", dragDay);
el("try-fix").onclick = () => { picked.fixed = !picked.fixed; renderTry(); if (picked.fixed) tone("good"); };
el("try-again").onclick = () => aimBench(true);
el("begin-again").onclick = beginSetup;
el("begin-again").hidden = backup;
function follow() {
  // The section nearest the middle of the window takes the glass, and the sky decides the text colour.
  const near = [["day", "day-slot"], ["try", "try-slot"], ["game", "game-slot"], ["case", "case-slot"]].map(([name, id]) => {
    const box = el(id).getBoundingClientRect();
    return [box.width && box.bottom > 0 && box.top < innerHeight ? Math.abs(box.top + box.height / 2 - innerHeight / 2) : Infinity, name];
  }).sort((a, b) => a[0] - b[0])[0];
  if (near[0] < innerHeight) enterScene(near[1]);
  const day = document.body.dataset.screen === "start" && el("desk").getBoundingClientRect().bottom > innerHeight * .45;
  if (document.body.dataset.sky !== (day ? "day" : "night")) document.body.dataset.sky = day ? "day" : "night";
}
addEventListener("scroll", follow, {passive: true});
addEventListener("resize", follow);
new MutationObserver(follow).observe(document.body, {attributes: true, attributeFilter: ["data-screen"]});
follow();
el("clock").addEventListener("input", event => { setHour(Number(event.target.value)); tone("tick"); });
el("keep-today").onclick = () => { setHour(6, true); tone("good"); };
el("save-report").onclick = saveReport;
el("share-case").onclick = shareCase;
el("try-live").onclick = runForReal;
el("try-live").hidden = backup;
el("sound").onclick = () => {
  soundOn = !soundOn;
  el("sound").setAttribute("aria-pressed", String(soundOn));
  update(el("sound"), soundOn ? "Sound on" : "Sound off");
  tone("good");
};
switchButtons(el("try-day"), daySwitch.map(row => [row[1], row[2]]), index => daySwitch[index][0] === picked.day, index => { picked.day = daySwitch[index][0]; });
switchButtons(el("try-reply"), replySwitch.map(row => [row[2]]), index => index === picked.reply, index => { picked.reply = index; });
renderHistory();
request("/api/measured").then(value => { measured = value; renderTry(); renderGame(); renderScore(); }).catch(() => {
  for (const id of ["try", "guess", "results"]) el(id).hidden = true;
});
const linked = /^#case=([0-9a-f]{40})$/.exec(location.hash);
if (linked && !backup) openCase(linked[1]);
