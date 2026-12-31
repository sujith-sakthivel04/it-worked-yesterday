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
  update(el("try-why"), found.verdict === "cannot_reproduce" && replySwitch[picked.reply][0] === "unchanged" ?
    "Nothing is broken yet. In a real run the agent now looks ahead: it tries replies the service could send later, and warns you which one would crash." : picked.fixed ? "The fix sits in front of today's copy. Your upgrade, notes, poster and expense stay where they are." : whys[found.verdict]);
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
  if (name === "solve") { stage.fix(false); showTests(); }
  if (name === "fly" || name === "dawn") { stage.lanes([], []); stage.fix(false); }
  if (name === "best") { stage.lanes([], []); if (showing.at >= 0) drawBest(); }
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

/* Be the agent: each test clears every suspect that could not have caused its result. */
const signatures = {both_together: ["F", "P", "P"], your_change: ["F", "P", "F"], outside_change: ["F", "F", "P"],
  either_one: ["F", "F", "F"], cannot_reproduce: ["P", null, null]};
const tests = [["Today's app", "today's reply", 6, 1], ["The 10:00 app", "today's reply", 2, 1], ["Today's app", "yesterday's reply", 6, 0]];
const solving = {item: null, seen: [], proven: 0, cases: 0, used: 0, over: false, left: []};
const tested = (item, at) => (tests[at][3] ? item.lane : beamFor(item.day))[tests[at][2] - 1];
const standing = () => Object.keys(signatures).filter(name => solving.seen.every(at => !signatures[name][at] || signatures[name][at] === tested(solving.item, at)));

async function copyText(text, done) {
  try { await navigator.clipboard.writeText(text); notice(done); } catch { notice("Copy this: " + text); }
}

function nextSuspects(number) {
  const asked = measured.cases[number - 1];
  if (!solving.left.length) {
    solving.left = measured.cases.filter(item => item.day && signatures[item.verdict]?.every((mark, at) => !mark || mark === tested(item, at)));
    for (let i = solving.left.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [solving.left[i], solving.left[j]] = [solving.left[j], solving.left[i]]; }
  }
  if (asked?.day && signatures[asked.verdict]) solving.left.push(asked);
  Object.assign(solving, {item: solving.left.pop(), seen: [], over: false});
  renderSolve();
}

function showTests() {
  if (resting.name !== "solve" || !solving.item) return;
  const own = Array(6).fill(null), today = Array(6).fill(null);
  for (const at of solving.seen) (tests[at][3] ? today : own)[tests[at][2] - 1] = tested(solving.item, at);
  stage.lanes(own, today);
}

function renderSolve(said) {
  const left = standing();
  el("tests").replaceChildren(...tests.map(([app, reply, position], at) => {
    const button = node("button", undefined, "answer test"), seen = solving.seen.includes(at);
    button.type = "button";
    button.disabled = seen || solving.over;
    button.append(node("strong", app), node("span", "with " + reply));
    if (seen) button.append(node("b", ...results[tested(solving.item, at)]));
    button.onclick = () => {
      solving.seen.push(at);
      stage.focus(position);
      const now = standing().length;
      renderSolve(now === 1 ? "Only one suspect is left. Accuse them." : left.length === now ? "That cleared nobody." :
        "That cleared " + (left.length - now) + ". " + now + " could still have done it.");
      ([...el("tests").children].find(item => !item.disabled) || el("suspects").querySelector(":enabled"))?.focus({preventScroll: true});
    };
    return button;
  }));
  el("suspects").replaceChildren(...Object.keys(signatures).map(name => {
    const button = node("button", NAMES[name], "suspect"), clear = !left.includes(name);
    button.type = "button";
    if (clear) { button.dataset.clear = ""; button.append(node("span", ", cleared", "sr-only")); }
    if (solving.over && name === solving.item.verdict) button.dataset.guilty = "";
    button.disabled = clear || solving.over;
    button.onclick = () => accuse(name, left.length);
    return button;
  }));
  const words = el("solve-says");
  words.replaceChildren(node("p", said || "Settle-up crashed, or so they say. Everyone is a suspect."));
  update(el("solve-tally"), solving.cases ? solving.proven + " of " + solving.cases + " proven, " + solving.used + (solving.used === 1 ? " test" : " tests") + " used" : "");
  if (solving.over) {
    const next = node("button", "Next case", "primary");
    next.type = "button";
    next.onclick = () => { stage.focus(0); nextSuspects(); el("tests").firstChild.focus({preventScroll: true}); };
    const dare = node("button", "Challenge someone", "secondary");
    dare.type = "button";
    dare.onclick = () => copyText(location.origin + location.pathname + "#solve=" + (measured.cases.indexOf(solving.item) + 1), "Link copied. It opens this same case.");
    const both = node("div", undefined, "actions");
    both.append(next, dare);
    words.append(both);
    next.focus({preventScroll: true});
  }
  showTests();
}

function accuse(name, left) {
  const truth = solving.item.verdict, right = name === truth, used = solving.seen.length;
  solving.over = true;
  solving.cases++;
  solving.used += used;
  if (right && left === 1) solving.proven++;
  tone(right ? "good" : "bad");
  renderSolve(right && left === 1 ? verdicts[truth][0] + " Proven in " + used + (used === 1 ? " test." : " tests.") :
    right ? "You're right, but that was a guess. " + left + " suspects were still standing." :
      verdicts[truth][0] + " You accused someone before the tests had cleared the rest.");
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

function saveResults() {
  const cell = value => '"' + String(value).replaceAll('"', '""') + '"', word = {yes: "right", no: "wrong", unsure: "not sure"};
  const rows = [["Case", "Day", "Reply", "Right answer", "This agent", "Rolling back", "Old copies with today's reply", "AI reading the changes"],
    ...measured.cases.map((item, index) => [index + 1, item.day || "other", item.other || item.typed || item.choice, NAMES[item.verdict],
      ...methods.map(([key, , mark]) => key === "rollback" ? {yes: "works again", no: "still broken", unsure: "no such copy"}[mark(item)] : word[mark(item)])])];
  saveFile("it-worked-yesterday-results.csv", "text/csv", rows.map(row => row.map(cell).join(",")).join("\r\n") + "\r\n");
}
function saveFile(name, type, content) {
  const link = node("a");
  link.href = URL.createObjectURL(content instanceof Blob ? content : new Blob([content], {type}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  notice("Saved " + name + ".");
}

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
  const live = measured.live, tough = measured.tough;
  if (tough) update(el("tough-record"), "Then we broke it on purpose. We cut off Fly, Box or Groq at " + tough.outages + " different moments, and it still answered in " + tough.outages_answered +
    ". We killed the server at " + tough.kills + ", and it finished " + tough.kills_answered + " of them after a restart. The rest said they weren't sure or had stopped. Wrong answers: " + tough.wrong + ". Computers left running: " + tough.wrong + ".");
  update(el("live-record"), "On real Fly computers so far: " + live.cases + " cases, " + live.right_cause + " with the right cause and " +
    live.fixed + " with a proven fix. One found the cause but no fix that passed, and one stopped when a saved reply couldn't be read.");
}

/* During and after a case */
const stageNames = [["FREEZING", "Check the saved replies"], ["REPRODUCING", "Run today's copy"], ["SCANNING", "Open earlier copies"],
  ["COMPARING", "Compare"], ["FIXING", "Write a fix"], ["PROVING", "Prove it"]];

function reachStage(journey) {
  const reached = stageNames.findIndex(([state]) => state === (journey.state === "LOOKING" ? "SCANNING" : journey.state));
  if (reached >= 0) journey.stage = reached;
}

function renderStages(journey, finished) {
  reachStage(journey);
  const at = journey.stage ?? -1;
  const holder = el("stages"), later = journey.ahead.size > 0 || journey.state === "LOOKING";
  if (holder.children.length !== 6) holder.replaceChildren(...many("li", stageNames.map(row => row[1])));
  update(holder.children[2], later ? "Look ahead" : stageNames[2][1]);
  update(holder.children[3], later ? "Find the change" : stageNames[3][1]);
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
  box.hidden = finished || journey.finishedRecording || journey.state === "QUEUED" || !!journey.verdict && !journey.guess;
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
  box.replaceChildren(node("h2", "What's your guess?"), node("p", locked ? journey.verdict === "cannot_reproduce" ? "It works today. Now I'm looking ahead." : "The answer is in. Now for the fix." :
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
  const lines = ["# It Worked Yesterday: case report", "", "**" + el("verdict").textContent + "** " + el("verdict-detail").textContent, "",
    "- Complaint: " + (journey.info.complaint || value.complaint || "not saved"), "- Day: " + (day?.name || "unknown"),
    "- Time: " + (value.seconds ?? proof.seconds ?? "unknown") + " seconds", "- Computers opened: " + journey.opened,
    "- Lock code: " + (value.lock_code || "not saved"), ""];
  if (mode === "recorded") lines.push("This report comes from a recorded real run.", "");
  if (el("page-mode")?.textContent === "LOCAL TEST" || document.querySelector(".mode")?.textContent === "LOCAL TEST") lines.push("This was a local test, not a run on Fly.", "");
  if (journey.outlook) {
    lines.push("## Looking ahead", "", ...(journey.outlook.tried || []).map(row => "- " + row.label + ": " + say(row.result) + " today" + (row.first_copy ? ", " + say(row.first_copy) + " in the oldest copy" : "")), "");
  }
  if (journey.cells.length) {
    lines.push(journey.outlook ? "| App | Today's reply | Possible reply |" : "| App | Old reply | New reply |", "|---|---|---|", "| Old app | " + say(journey.cells[0]) + " | " + say(journey.cells[1]) + " |",
      "| Today's app | " + say(journey.cells[2]) + " | " + say(journey.cells[3]) + " |");
    if (journey.fixed.length === 2) lines.push("| Today + fix | " + say(journey.fixed[0]) + " | " + say(journey.fixed[1]) + " |");
    lines.push("");
  }
  if (journey.lanes.size) {
    lines.push("| Copy | Reply it had then | " + el("lane-today").textContent + " |", "|---|---|---|");
    for (let i = 1; i <= 6; i++) lines.push("| " + HOURS[i - 1] + " | " + say(journey.lanes.get(i + ":own")?.result) + " | " + say(laneResult(journey, "today", i)) + " |");
    lines.push("");
  }
  if (Object.keys(proof.checks || {}).length) lines.push("## Checks on the fix", "", ...Object.entries(proof.checks).map(([name, ok]) => "- " + (ok ? "passed: " : "failed: ") + checkName(name)), "");
  if (journey.fixed.length === 2) lines.push("## The change", "", "```", changeText(proof).trimEnd(), "```", "");
  lines.push("The exchange-rate service is simulated. We tested these inputs only.", "");
  return lines.join("\n");
}

function saveReport() {
  const journey = mode === "recorded" ? replay?.journey : live;
  if (!journey) return;
  saveFile("case-report.md", "text/markdown", reportText(journey));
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
  const notes = {open: [[330, 0]], good: [[523, 0], [659, .1], [784, .2]], back: [[988, 0], [784, .12], [659, .24], [523, .36], [392, .48]], bad: [[262, 0], [208, .14]], tick: [[880, 0]], pass: [[1174, 0]]}[kind];
  if (kind === "crack") return shatter();
  for (const [pitch, wait] of notes) {
    if (kind === "good" || kind === "back") { chime(pitch, wait); continue; }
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

/* A struck glass: one clear note and two that a glass adds by itself. */
function chime(pitch, wait = 0, loud = .13) {
  const at = audio.currentTime + wait;
  for (const [times, share, long] of [[1, 1, 1.9], [2.76, .34, .9], [5.4, .12, .4]]) {
    const wave = audio.createOscillator(), level = audio.createGain();
    wave.frequency.value = pitch * times;
    level.gain.setValueAtTime(.0001, at);
    level.gain.exponentialRampToValueAtTime(loud * share, at + .008);
    level.gain.exponentialRampToValueAtTime(.0001, at + long);
    wave.connect(level).connect(audio.destination);
    wave.start(at);
    wave.stop(at + long);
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

/* Check your own: compare the shape of two replies in the browser, and write an adapter. */
const kindOf = value => value === null ? "empty" : Array.isArray(value) ? "a list" : {string: "text", number: "a number", boolean: "true or false", object: "an object"}[typeof value];
const pathName = path => path.reduce((name, key) => key === 0 ? name + "[ ]" : name ? name + "." + key : key, "") || "The reply";
function compareReplies(old, now, path = []) {
  const from = kindOf(old), to = kindOf(now), name = pathName(path), at = {path: path.slice(0, -1), key: path.at(-1)};
  if (from !== to) return [{...at, kind: "type", from, to, old, now, risk: true, text: to === "empty" ? name + " is empty now. It was " + from + "." : name + " was " + from + " and is " + to + " now."}];
  if (from === "a list") {
    if (old.length && !now.length) return [{...at, kind: "note", text: name + " has nothing in it now."}];
    return old.length ? compareReplies(old[0], now[0], [...path, 0]) : [];
  }
  if (from !== "an object") return old === now ? [] : [{...at, kind: "value", text: name + " has a new value of the same type."}];
  const gone = Object.keys(old).filter(key => !Object.hasOwn(now, key)), fresh = Object.keys(now).filter(key => !Object.hasOwn(old, key));
  const found = [];
  for (const key of gone) {
    const twin = fresh.findIndex(other => JSON.stringify(now[other]) === JSON.stringify(old[key]));
    if (twin >= 0) found.push({path, key, other: fresh.splice(twin, 1)[0], kind: "renamed", risk: true});
    else found.push({path, key, kind: "gone", risk: true, text: pathName([...path, key]) + " is gone."});
  }
  for (const item of found) if (item.other) item.text = pathName([...path, item.key]) + " is gone. " + pathName([...path, item.other]) + " has the same value, so it was probably renamed.";
  found.push(...fresh.map(key => ({path, key, kind: "new", text: pathName([...path, key]) + " is new. Most apps ignore extra fields."})));
  for (const key of Object.keys(old)) if (Object.hasOwn(now, key)) found.push(...compareReplies(old[key], now[key], [...path, key]));
  return found;
}
const plainNumber = text => /^-?(0|[1-9]\d*)(\.\d+)?$/.test(text);
function writeAdapter(found, language) {
  const python = language === "python", lines = python ? ["import copy", "", "def adapt(reply):", "    reply = copy.deepcopy(reply)"] : ["function adapt(reply) {", "  reply = structuredClone(reply);"];
  const pad = python ? "    " : "  ", note = python ? "# " : "// ", groups = new Map();
  for (const item of found.filter(item => item.risk)) { const key = JSON.stringify(item.path); groups.set(key, [...groups.get(key) || [], item]); }
  let count = 0;
  for (const [key, items] of groups) {
    let deep = 1, part = "reply", trail = "";
    for (const step of JSON.parse(key)) {
      if (step !== 0) { trail += "[" + JSON.stringify(step) + "]"; continue; }
      const each = "item" + (++count);
      lines.push(pad.repeat(deep) + (python ? "for " + each + " in " + part + trail + ":" : "for (const " + each + " of " + part + trail + ") {"));
      part = each; trail = ""; deep++;
    }
    const spot = part + trail, tab = pad.repeat(deep), inner = tab + pad;
    for (const item of items) {
      const name = JSON.stringify(item.key), field = spot + "[" + name + "]";
      const say = text => lines.push(...(python ? [tab + note + text] : [tab + note + text]));
      if (typeof item.key !== "string") say(item.text + " Decide how your app should read it.");
      else if (item.kind === "renamed") {
        const other = JSON.stringify(item.other);
        if (python) lines.push(tab + "if " + name + " not in " + spot + " and " + other + " in " + spot + ":", inner + field + " = " + spot + ".pop(" + other + ")");
        else lines.push(tab + "if (!(" + name + " in " + spot + ") && " + other + " in " + spot + ") {", inner + field + " = " + spot + "[" + other + "];", inner + "delete " + spot + "[" + other + "];", tab + "}");
      } else if (item.kind === "type" && item.from === "text" && item.to === "a number") {
        if (python) lines.push(tab + "if type(" + spot + ".get(" + name + ")) in (int, float):", inner + field + " = str(" + field + ")");
        else lines.push(tab + "if (typeof " + field + " === \"number\") " + field + " = String(" + field + ");");
      } else if (item.kind === "type" && item.from === "a number" && item.to === "text" && plainNumber(item.now)) {
        if (python) lines.push(tab + "if isinstance(" + spot + ".get(" + name + "), str):", inner + field + " = " + (item.now.includes(".") ? "float" : "int") + "(" + field + ")");
        else lines.push(tab + "if (typeof " + field + " === \"string\") " + field + " = Number(" + field + ");");
      } else say(item.text + " Decide what your app should do.");
    }
    if (!python) while (deep-- > 1) lines.push(pad.repeat(deep) + "}");
    else if (lines.at(-1).trim().startsWith("#") && deep > 1) lines.push(tab + "pass");
  }
  lines.push(pad + "return reply" + (python ? "" : ";"), ...(python ? [] : ["}"]));
  return lines.join("\n");
}
const checking = {language: "python", found: []};
function checkReplies() {
  const value = {}, said = el("check-says"), list = el("check-list");
  let wrong = "";
  for (const [id, name] of [["check-old", "The old reply"], ["check-new", "The new reply"]]) {
    try {
      value[id] = JSON.parse(el(id).value);
      if (value[id] === null || typeof value[id] !== "object") throw 0;
      el(id).removeAttribute("aria-invalid");
    } catch { el(id).setAttribute("aria-invalid", "true"); wrong ||= name + " isn't a JSON object or list yet."; }
  }
  list.replaceChildren();
  el("check-fix").hidden = true;
  if (wrong) return update(said, wrong);
  checking.found = compareReplies(value["check-old"], value["check-new"]);
  const risky = checking.found.filter(item => item.risk);
  update(said, risky.length ? risky.length + (risky.length === 1 ? " change" : " changes") + " could break your app." : "The shape is the same. Look at your own change next.");
  list.append(...[...risky, ...checking.found.filter(item => !item.risk)].slice(0, 40).map(item => node("li", item.text, item.risk ? "risk" : "calm")));
  el("check-fix").hidden = !risky.length;
  showAdapter();
  tone(risky.length ? "bad" : "good");
}
function showAdapter() {
  update(el("check-code"), writeAdapter(checking.found, checking.language));
  for (const id of ["python", "javascript"]) el("in-" + id).setAttribute("aria-pressed", String(checking.language === id));
}
const SAMPLE = [{order: 1042, customer: {name: "Asha", phone: "555-0142"}, items: [{sku: "A-7", price: 41.6}], paid: true},
  {order: "1042", customer: {full_name: "Asha", phone: "555-0142"}, items: [{sku: "A-7", price: "41.60"}], paid: true, currency: "INR"}];
function fillSample() {
  ["check-old", "check-new"].forEach((id, at) => { el(id).value = JSON.stringify(SAMPLE[at], null, 2); });
  checkReplies();
}

/* A quiet chord that follows the light in the sky. */
let hum, sounding = 6;
function ambience() {
  if (soundOn && !hum) {
    audio ||= new AudioContext();
    const level = audio.createGain(), filter = audio.createBiquadFilter();
    filter.type = "lowpass";
    level.gain.value = 0;
    filter.connect(level).connect(audio.destination);
    hum = {level, filter, waves: [110, 164.8, 220.9].map(pitch => {
      const wave = audio.createOscillator();
      wave.type = "triangle";
      wave.frequency.value = pitch;
      wave.connect(filter);
      wave.start();
      return wave;
    })};
  }
  if (!hum) return;
  const light = sounding, at = audio.currentTime;
  hum.level.gain.setTargetAtTime(soundOn && !document.hidden ? .06 : 0, at, .4);
  hum.filter.frequency.setTargetAtTime(light > 6.5 ? 190 : 760 - light * 70, at, .8);
  hum.waves[1].frequency.setTargetAtTime(light > 6.5 ? 130.8 : light > 5.5 ? 155.6 : 164.8, at, .8);
}

/* Now and then a glass rings by itself, higher in the morning and lower at night. */
let ringing;
function ringLater() {
  clearTimeout(ringing);
  if (!soundOn) return;
  ringing = setTimeout(() => {
    if (!document.hidden) chime([440, 523.3, 587.3, 659.3, 880][Math.floor(Math.random() * 5)] * (sounding > 6.5 ? .5 : 1), 0, .035);
    ringLater();
  }, 1800 + Math.random() * 3200);
}

/* A picture of the result, made in the browser. */
function savePicture(from) {
  const out = node("canvas"), g = out.getContext("2d");
  out.width = 1600;
  out.height = 840;
  if (!stage.photo(g, el(from === "try" ? "try-slot" : "case-slot"))) { g.fillStyle = "#2B0D0D"; g.fillRect(0, 0, 1600, 840); }
  const title = el(from === "try" ? "try-verdict" : "verdict").textContent;
  const line = from === "try" ? measuredCase() ? "Measured earlier on one computer." : "" :
    mode === "recorded" ? "A recorded real run." : document.querySelector(".mode")?.textContent === "LOCAL TEST" ? "A local test." : "A live run on Fly.io Sprites.";
  g.fillStyle = "#FFF8F1";
  let size = 176;
  do g.font = "800 extra-condensed " + (size -= 6) + "px Archivo, sans-serif"; while (g.measureText(title).width > 1450 && size > 60);
  g.fillText(title, 72, 700);
  g.font = "600 32px Archivo, sans-serif";
  g.fillText(line, 76, 772);
  g.textAlign = "right";
  g.fillText("It Worked Yesterday", 1526, 772);
  out.toBlob(blob => {
    saveFile("it-worked-yesterday.png", "image/png", blob);
  });
}

/* Scrolling flies back through the day */
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const FLY = [["09:10", "It works. Your whole day is gone."], ["10:00", "It works. The library upgrade went with it."],
  ["11:30", "Still broken. The packing note is gone."], ["13:15", "Still broken. The meetup note is gone."],
  ["15:40", "Still broken. Your poster and a new expense just vanished."], ["Now", "Settle-up crashed. You want yesterday back."]];
const MADE = [["Trip notes", 2], ["Library upgrade", 3], ["Packing note", 4], ["Meetup note", 5], ["Poster", 6], ["New expense", 6]];
function flight() {
  const box = el("fly").getBoundingClientRect(), gone = Math.min(1, Math.max(0, -box.top / Math.max(1, box.height - innerHeight)));
  // Rest on each copy for a moment, then move to the one before it.
  const raw = Math.min(5, gone / .72 * 5.3), step = Math.floor(raw), part = Math.min(1, Math.max(0, (raw - step - .35) / .65));
  return {hour: 6 - step - part * part * (3 - 2 * part), turn: Math.min(1, Math.max(0, (gone - .76) / .2))};
}
function showFlight() {
  const {hour, turn} = flight(), at = Math.round(hour), style = el("fly").style;
  update(el("fly-hour"), FLY[at - 1][0]);
  update(el("fly-says"), FLY[at - 1][1]);
  style.setProperty("--pull", calm.matches ? 0 : Math.min(1, Math.abs(hour - at) * 2).toFixed(3));
  style.setProperty("--turn", turn.toFixed(3));
  [...el("fly-list").children].forEach((item, index) => item.classList.toggle("lost", MADE[index][1] > at));
}
const dawnLight = () => el("dawn").getBoundingClientRect().top < innerHeight * .42;

/* The menu: each chapter has its own light, and the sky shows it. */
const CHAPTERS = [["desk", "Now", 6], ["fly", "Go back", 5], ["best", "What it does", 7], ["try", "Replay a day", 8], ["how", "How it works", 12],
  ["results", "Results", 10], ["check", "Check your own", 11], ["solve", "Be the agent", 7], ["guess", "Beat the AI", 9], ["dawn", "Tomorrow", 2.7]];
// Without the glass the page keeps one dark background, so its words stay light.
const bright = light => light <= 6 || stage.ready && (light === 9 || light === 11);
const RAIL = ["best", "try", "how", "results", "check"], rail = {links: [], reach: node("i", "", "reach"), head: node("i", "", "playhead")};
function fillRail() {
  rail.links = RAIL.map(id => {
    const link = node("a", CHAPTERS.find(row => row[0] === id)[1]);
    link.href = "#" + id;
    link.dataset.id = id;
    link.onclick = event => { event.preventDefault(); stopTour(); go(id); };
    link.onpointerenter = link.onfocus = () => reachTo(link);
    link.onpointerleave = link.onblur = () => el("rail").classList.remove("reaching");
    return link;
  });
  el("rail").replaceChildren(...rail.links, rail.reach, rail.head);
}
const middleOf = link => (link.offsetLeft + link.offsetWidth / 2) / Math.max(1, el("rail").clientWidth);
function followRail(here) {
  for (const link of rail.links) {
    link.hidden = el(link.dataset.id).hidden;
    if (link.dataset.id === here) link.setAttribute("aria-current", "true"); else link.removeAttribute("aria-current");
  }
  if (screen !== "start" || !el("rail").offsetWidth) return;
  // The marker reaches a name exactly when its part of the page arrives.
  const stops = [[0, 0], ...rail.links.filter(link => !link.hidden).map(link => [el(link.dataset.id).getBoundingClientRect().top + scrollY, middleOf(link)]),
    [document.documentElement.scrollHeight - innerHeight, 1]];
  const next = Math.max(1, stops.findIndex(stop => stop[0] > scrollY + 2)), done = stops.at(-1)[0] <= scrollY + 2;
  const [from, to] = [stops[next - 1], stops[next]], share = Math.min(1, Math.max(0, (scrollY - from[0]) / Math.max(1, to[0] - from[0])));
  rail.at = done ? 1 : from[1] + (to[1] - from[1]) * share;
  el("rail").style.setProperty("--at", rail.at.toFixed(4));
}
/* Pointing at a name draws the distance from here to there. */
function reachTo(link) {
  const at = screen === "start" ? rail.at || 0 : 0, to = middleOf(link), style = el("rail").style;
  style.setProperty("--from", Math.min(at, to).toFixed(4));
  style.setProperty("--span", Math.abs(to - at).toFixed(4));
  el("rail").classList.add("reaching");
}
fillRail();
function openMenu() {
  if (el("menu").open) return;
  stopTour();
  document.body.classList.add("menu-shown");
  el("menu").showModal();
  const here = el("chapters").querySelector("[aria-current]") || el("chapters").firstChild;
  here.focus();
  pointAt(here);
}
let pointed;
// The hovered word grows, and the glass around it grows with it.
const grown = window.ResizeObserver && new ResizeObserver(() => { if (pointed && el("menu").open) el("menu-lens").style.width = pointed.offsetWidth + 40 + "px"; });
// A phone's menu has its own sheets of light, so the sky stays as it is.
const sheetMenu = matchMedia("(max-width: 40rem) and (max-aspect-ratio: 1/1)");
function pointAt(item) {
  if (sheetMenu.matches) return;
  const style = el("menu-lens").style, spot = item.offsetParent.getBoundingClientRect();
  style.left = spot.left + item.offsetLeft - 20 + "px";
  style.top = spot.top + item.offsetTop - 1 + "px";
  pointed = item;
  style.width = item.offsetWidth + 40 + "px";
  style.height = item.offsetHeight + 4 + "px";
  stage.peek(Number(item.dataset.light));
  document.body.dataset.sky = bright(Number(item.dataset.light)) ? "day" : "night";
}
/* On a phone the chosen sheet opens up first, while the page is already on its way. */
function choose(link) {
  if (sheetMenu.matches && !calm.matches) {
    if (el("menu").querySelector(".chosen")) return;
    link.classList.add("chosen");
    setTimeout(() => { link.classList.remove("chosen"); el("menu").close(); }, 380);
  } else el("menu").close();
  go(link.dataset.id);
}
function go(id, long = 0) {
  if (screen !== "start") el("home").click();
  const top = id === "desk" ? 0 : el(id).getBoundingClientRect().top + scrollY;
  glide(top, long || Math.min(1500, 600 + Math.abs(top - scrollY) / 10));
}

/* The tour drives the real page. Any scroll, touch or Escape hands control back. */
const touring = {run: 0, on: false};
function glide(top, long) {
  const from = scrollY, run = touring.run, start = performance.now();
  if (calm.matches) return scrollTo({top, behavior: "instant"});
  const step = now => {
    if (run !== touring.run) return;
    const t = Math.min(1, Math.max(0, (now - start) / long));
    scrollTo({top: from + (top - from) * (long > 5000 ? t : t * t * (3 - 2 * t)), behavior: "instant"});
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
/* The title takes you back, all the way. */
function backToTop() {
  const far = scrollY, long = Math.min(1700, 600 + far / 9), title = el("home");
  stopTour();
  touring.run++;
  setHour(6, true);
  if (far < 2) return;
  title.classList.add("back");
  tone("back");
  glide(0, long);
  setTimeout(() => title.classList.remove("back"), long);
}
const flyTo = share => el("fly").offsetTop + (el("fly").offsetHeight - innerHeight) * share;
const TOUR = [
  ["This is your computer right now. Settle-up crashed.", 4200, () => { go("desk", 900); setHour(6); }],
  ["You could go back. Most copies are still broken, and each one costs you more of today.", 9000, () => glide(flyTo(.76), 8600)],
  ["So open all six copies at once.", 3600, () => glide(flyTo(1), 2800)],
  ["It finds the cause, proves a fix, warns you early and remembers. This part is a real recording.", 6500, () => { go("best", 1000); if (showing.ready) playBest(BEST.findIndex(moment => moment.saved)); }],
  ["Send yesterday's reply through each one, then today's. Watch where the glass cracks.", 6500, () => { go("try", 1300); setTimeout(() => aimBench(true), 1500); }],
  ["Neither change broke it alone. One small fix lets both replies through.", 5000, () => { if (!picked.fixed) el("try-fix").click(); }],
  ["Reading the changes got 1 case in 20. Running the copies got all 20.", 6800, () => { go("results", 1400); sweep(); }],
  ["Your day stays. Tomorrow it will work.", 4200, () => go("dawn", 1800)]];
function sweep() {
  const run = touring.run;
  let at = 0;
  const next = () => {
    if (run !== touring.run || ++at > 20) return;
    el("case-pick").value = at;
    el("case-pick").dispatchEvent(new Event("input"));
    setTimeout(next, 260);
  };
  setTimeout(next, 1700);
}
function startTour(first = 0) {
  el("menu").close();
  if (!measured) return notice("The tour isn't ready yet. Try again in a moment.");
  if (screen !== "start") el("home").click();
  const run = ++touring.run;
  touring.on = true;
  el("tour").hidden = false;
  Object.assign(picked, {day: "monday", reply: 1, fixed: false});
  fillSwitches();
  renderTry();
  const play = at => {
    if (run !== touring.run) return;
    if (at === TOUR.length) return stopTour();
    const [say, wait, act] = TOUR[at];
    update(el("tour-says"), say);
    runTicks(at, run);
    act();
    setTimeout(play, wait, at + 1);
  };
  if (first === 1) scrollTo({top: flyTo(0), behavior: "instant"});
  if (first === 2) scrollTo({top: flyTo(.76), behavior: "instant"});
  if (first === 5) { go("try", 900); aimBench(true); }
  play(first);
}
function stopTour() {
  if (!touring.on) return;
  touring.on = false;
  touring.run++;
  el("tour").hidden = true;
}

/* The tour's button is its 45 seconds, one line each. Point at a second to start from there. */
const LEGS = ["The crash", "Going back", "Six copies at once", "What it does", "Both replies", "The fix", "The results", "Tomorrow"];
const tourLength = TOUR.reduce((sum, row) => sum + row[1], 0);
const legStart = at => TOUR.slice(0, at).reduce((sum, row) => sum + row[1], 0) / tourLength;
const legAt = share => TOUR.findLastIndex((row, at) => legStart(at) <= share);
function ticks(parent, count) {
  parent.setAttribute("aria-hidden", "true");
  parent.replaceChildren(...Array.from({length: count}, () => document.createElement("i")));
  return [...parent.children];
}
/* Lines near the point stand up, and those already passed stay lit. */
function lift(lines, share) {
  lines.forEach((line, index) => {
    const away = (index + .5) / lines.length - share;
    line.style.setProperty("--up", share < 0 ? 0 : Math.exp(-away * away * 130).toFixed(3));
    line.classList.toggle("lit", away <= 0);
  });
}
const barTicks = ticks(el("tour-bar"), 45);
function runTicks(at, run) {
  const start = performance.now(), from = legStart(at), size = TOUR[at][1];
  const step = now => {
    if (run !== touring.run) return;
    const t = Math.min(1, Math.max(0, (now - start) / size));
    lift(barTicks, from + t * size / tourLength);
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
for (const button of document.querySelectorAll("[data-tour]")) {
  const whole = button.classList.contains("reel"), strip = document.createElement("span");
  strip.className = "ticks";
  const lines = ticks(strip, whole ? 45 : 15);
  button.append(strip);
  const says = whole && button.appendChild(document.createElement("small"));
  const rest = () => {
    button.from = 0;
    lift(lines, -1);
    if (says) says.textContent = "Point at a second to start there";
  };
  if (says) says.setAttribute("aria-hidden", "true");
  button.addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse") return;
    const box = strip.getBoundingClientRect(), share = Math.min(.999, Math.max(0, (event.clientX - box.left) / box.width));
    lift(lines, share);
    // Only the lines choose a second. The words always play the whole tour.
    if (!says || event.clientY < box.top - 6) { button.from = 0; if (says) says.textContent = "0:00 " + LEGS[0]; return; }
    button.from = legAt(share);
    says.textContent = "0:" + String(Math.round(legStart(button.from) * 45)).padStart(2, "0") + " " + LEGS[button.from];
  });
  button.addEventListener("pointerleave", rest);
  rest();
}
/* A recorded case shows as its six copies. Hover sends the reply through them, and the last two break. */
function deck(button) {
  const row = document.createElement("span");
  row.className = "deck";
  row.setAttribute("aria-hidden", "true");
  row.append(...Array.from({length: 6}, () => document.createElement("i")));
  button.append(row);
  return button;
}
for (const button of document.querySelectorAll("[data-recorded]")) deck(button);
new MutationObserver(() => {
  for (const button of el("recording-options").querySelectorAll("button")) if (!button.querySelector(".deck")) deck(button);
}).observe(el("recording-options"), {childList: true});

/* Every slider runs on a string. Dragging pulls it, and crossing it with the mouse plucks it. */
for (const input of document.querySelectorAll('input[type="range"]')) {
  const holder = document.createElement("span"), svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), line = svg.appendChild(document.createElementNS("http://www.w3.org/2000/svg", "path"));
  holder.className = "string";
  svg.setAttribute("aria-hidden", "true");
  input.replaceWith(holder);
  holder.append(svg, input);
  let pull = 0, speed = 0, spot = .5, last = 0, running = false, side = 0;
  const draw = () => {
    const wide = svg.clientWidth, middle = svg.clientHeight / 2, x = Math.min(.98, Math.max(.02, spot)) * wide;
    line.setAttribute("d", `M0 ${middle}Q${x * .55} ${middle} ${x} ${middle + pull}Q${x + (wide - x) * .45} ${middle} ${wide} ${middle}`);
  };
  const step = now => {
    const gap = Math.min(.03, (now - last) / 1000);
    last = now;
    // Two short steps keep the fast string steady.
    for (let half = 0; half < 2; half++) { speed += (-pull * 2600 - speed * 5) * gap / 2; pull += speed * gap / 2; }
    running = Math.abs(pull) > .15 || Math.abs(speed) > 8;
    if (!running) pull = speed = 0;
    draw();
    if (running) requestAnimationFrame(step);
  };
  const pluck = (at, force) => {
    if (calm.matches) return;
    spot = at;
    speed = Math.max(-750, Math.min(750, speed + force));
    if (!running) { running = true; last = performance.now(); requestAnimationFrame(step); }
  };
  input.addEventListener("input", () => pluck((input.value - input.min) / (input.max - input.min), 420));
  holder.addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse" || event.buttons) return;
    const box = holder.getBoundingClientRect(), now = Math.sign(event.clientY - box.top - box.height / 2);
    if (side && now && now !== side) pluck((event.clientX - box.left) / box.width, now * 600);
    side = now || side;
  });
  holder.addEventListener("pointerleave", () => { side = 0; });
  if (window.ResizeObserver) new ResizeObserver(draw).observe(svg);
  draw();
}
/* Headings turn into place word by word, like sheets of glass. */
for (const title of document.querySelectorAll(".act h2, .dawn h2")) {
  title.replaceChildren(...title.textContent.split(" ").flatMap((word, index) => {
    const part = node("span", word, "word");
    part.style.setProperty("--i", index);
    return index ? [document.createTextNode(" "), part] : [part];
  }));
}

hooks.journey = (journey, finished) => {
  renderStages(journey, finished);
  renderPredict(journey, finished);
  hooks.scene = () => {
    if (resting.name !== "case") return;
    const {own, today, fixed, shown} = lanesOf(journey);
    if (hooks.drawn !== journey) { hooks.drawn = journey; stage.lanes([], []); }
    hooks.lane = shown;
    hooks.day = journey.info.day;
    stage.lanes(own, today);
    stage.fix(fixed);
    stage.open(journey.active);
  };
  hooks.scene();
  const callout = el("callout"), label = journey.label;
  callout.hidden = finished || !label;
  // The label says what the plain status line says, with more detail. Screen readers keep the status line.
  el("doing").classList.toggle("sr-only", !callout.hidden && !pendingCancel);
  if (label && callout.label !== label) {
    callout.label = label;
    update(callout.firstElementChild, label.title);
    update(callout.lastElementChild, label.text || "");
    if (!calm.matches) callout.firstElementChild.animate([{fontVariationSettings: '"wdth" 118, "wght" 300'}, {fontVariationSettings: '"wdth" 75, "wght" 800'}], {duration: 480, easing: "cubic-bezier(.2, 1, .3, 1)"});
  }
  if (journey.heard !== journey.opened) { if (journey.heard !== undefined && !finished) tone("open"); journey.heard = journey.opened; }
};
hooks.answer = (journey, verdict, repaired) => {
  renderRollback(journey, verdict, repaired);
  renderPut(journey, repaired);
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
stage.scene(el("day-slot"), {layout: "day", result: position => position > 2 ? "F" : "P", day: () => "monday"});
stage.scene(el("setup-slot"), {layout: "day", result: () => "-", day: () => document.querySelector("[name=day]:checked")?.value || "monday"});
stage.scene(el("try-slot"), {layout: "row", day: () => picked.day,
  result: position => picked.fixed && position === 6 ? "P" : measuredCase()?.lane[position - 1] || "-"});
stage.scene(el("game-slot"), {layout: "row", day: () => measured?.cases.find(row => row.id === rounds[game.round])?.day || "monday",
  result: position => game.shown?.lane[position - 1] || "-"});
stage.scene(el("solve-slot"), {layout: "row", day: () => solving.item?.day || "monday", result: position => {
  const seen = solving.seen.filter(at => tests[at][2] === position).map(at => tested(solving.item, at));
  return seen.length ? seen.includes("F") ? "F" : "P" : "-"; }});
stage.scene(el("fly-slot"), {layout: "flight", day: () => "monday",
  result: position => position > 2 ? "F" : "P", flight});
stage.scene(el("best-slot"), {layout: "row", day: () => showing.journey?.info.day || "monday", result: position => showing.shown?.[position - 1] || "-"});
stage.scene(el("dawn-slot"), {layout: "stack", day: () => "monday", result: () => "P"});
stage.scene(el("case-slot"), {layout: "row", day: () => hooks.day || "monday", result: position => hooks.lane?.[position - 1] || "-"});
setHour(6);
openingShot();
el("day-slot").addEventListener("pointerdown", dragDay);
el("try-fix").onclick = () => { picked.fixed = !picked.fixed; renderTry(); if (picked.fixed) tone("good"); };
el("try-again").onclick = () => aimBench(true);
el("begin-again").onclick = beginSetup;
el("begin-again").hidden = backup;
function follow() {
  // The section nearest the middle of the window takes the glass, and the sky decides the text colour.
  const near = [["day", "day-slot"], ["fly", "fly-slot"], ["dawn", "dawn-slot"], ["solve", "solve-slot"], ["try", "try-slot"], ["best", "best-slot"], ["game", "game-slot"], ["case", "case-slot"]].map(([name, id]) => {
    const box = el(id).getBoundingClientRect();
    return [box.width && box.bottom > 0 && box.top < innerHeight ? Math.abs(box.top + box.height / 2 - innerHeight / 2) : Infinity, name];
  }).sort((a, b) => a[0] - b[0])[0];
  if (near[0] < innerHeight) enterScene(near[1]);
  const start = screen === "start";
  if (start) showFlight();
  if (showing.ready && showing.at < 0 && bestInView()) playBest(BEST.findIndex(moment => moment.saved));
  document.body.classList.toggle("away", scrollY > innerHeight * .6);
  const here = start ? CHAPTERS.findLast(([id]) => !el(id).hidden && el(id).getBoundingClientRect().top < innerHeight * .5) || CHAPTERS[0] : null;
  let light = here ? here[2] : 13;
  if (here?.[0] === "fly") { const {hour, turn} = flight(); light = turn > .12 ? 7 : hour; }
  if (here?.[0] === "dawn" && !dawnLight()) light = 12;
  stage.mood(here?.[0] === "desk" ? null : light);
  if (!el("menu").open) document.body.dataset.sky = bright(light) ? "day" : "night";
  sounding = light;
  update(el("where"), here ? here[1] : screen === "setup" ? "New case" : "Case");
  followRail(here?.[0]);
  for (const link of el("chapters").children) link.hidden = el(link.dataset.id).hidden;
  for (const link of el("chapters").children) if (link.dataset.id === here?.[0]) link.setAttribute("aria-current", "true"); else link.removeAttribute("aria-current");
  const done = start ? scrollY / Math.max(1, document.documentElement.scrollHeight - innerHeight) * 6 : 6;
  document.querySelectorAll(".sheets i").forEach((sheet, index) => sheet.classList.toggle("on", index <= done));
  ambience();
}
// Once for each picture on screen is enough, however many scroll events arrive.
let following = false;
addEventListener("scroll", () => {
  if (following) return;
  following = true;
  requestAnimationFrame(() => { following = false; follow(); });
}, {passive: true});
addEventListener("resize", follow);
el("fly-list").replaceChildren(...many("li", MADE.map(row => row[0])));
el("chapters").replaceChildren(...CHAPTERS.map(([id, name, light]) => {
  const link = node("a", name);
  link.href = "#" + id;
  Object.assign(link.dataset, {id, light});
  link.onclick = event => { event.preventDefault(); choose(link); };
  grown?.observe(link);
  link.onpointerenter = link.onfocus = () => pointAt(link);
  return link;
}));
new MutationObserver(follow).observe(document.body, {attributes: true, attributeFilter: ["data-screen"]});
follow();
el("clock").addEventListener("input", event => { setHour(Number(event.target.value)); tone("tick"); });
el("keep-today").onclick = () => { setHour(6, true); tone("good"); };
el("menu-open").onclick = openMenu;
el("menu").onclose = () => { document.body.classList.remove("menu-shown"); stage.peek(null); follow(); };
el("tour-stop").onclick = stopTour;
for (const button of document.querySelectorAll("[data-tour]")) button.onclick = () => startTour(button.from || 0);
for (const button of document.querySelectorAll("[data-picture]")) button.onclick = () => savePicture(button.dataset.picture);
el("menu").querySelector("[data-recorded]").addEventListener("click", () => el("menu").close());
el("to-top").onclick = backToTop;
// A visitor's own scroll always wins over one the page started.
for (const name of ["wheel", "touchmove"]) addEventListener(name, () => { stopTour(); touring.run++; }, {passive: true});
document.addEventListener("visibilitychange", ambience);
document.addEventListener("keydown", event => {
  if (event.key === "Escape") return stopTour();
  if (event.ctrlKey || event.metaKey || event.altKey || event.target.closest?.("input, textarea, dialog, pre")) return;
  const key = event.key.toLowerCase();
  if (key === "m") openMenu();
  if (key === "s") el("sound").click();
  if (key === "t") startTour();
  if ((key === "arrowleft" || key === "arrowright") && resting.name === "day" && screen === "start") {
    const now = Number(el("clock").value), next = Math.min(6, Math.max(1, now + (key === "arrowleft" ? -1 : 1)));
    if (next !== now) { setHour(next); tone("tick"); }
  }
});
// The closing stack turns by hand, and a loupe follows the mouse over a row of glass.
el("dawn-slot").addEventListener("pointerdown", event => {
  const slot = el("dawn-slot"), start = event.clientX, from = slot.turned ?? -.78;
  slot.setPointerCapture(event.pointerId);
  slot.onpointermove = next => { slot.turned = stage.turn(from + (next.clientX - start) / 260); };
  slot.onpointerup = slot.onpointercancel = () => { slot.onpointermove = null; };
});
for (const slot of document.querySelectorAll(".row-slot, .case-slot")) {
  slot.addEventListener("pointermove", event => { if (event.pointerType === "mouse") stage.loupe(true, event.clientX, event.clientY); });
  slot.addEventListener("pointerleave", () => stage.loupe(false));
}
// Buttons lean towards the pointer.
let leaning;
addEventListener("pointermove", event => {
  const item = event.pointerType === "mouse" && !calm.matches ? event.target.closest?.("main .primary, main .secondary") : null;
  if (leaning && leaning !== item) for (const name of ["--lean-x", "--lean-y"]) leaning.style.removeProperty(name);
  leaning = item;
  if (!item) return;
  const box = item.getBoundingClientRect();
  item.style.setProperty("--lean-x", ((event.clientX - box.left) / box.width - .5) * 9 + "px");
  item.style.setProperty("--lean-y", ((event.clientY - box.top) / box.height - .5) * 7 + "px");
}, {passive: true});
el("save-results").onclick = saveResults;
el("check-run").onclick = checkReplies;
el("check-sample").onclick = fillSample;
el("check-swap").onclick = () => { [el("check-old").value, el("check-new").value] = [el("check-new").value, el("check-old").value]; checkReplies();
  // The two papers pass each other, one in front.
  if (!calm.matches) ["check-old", "check-new"].forEach((id, index) => {
    const box = el(id).getBoundingClientRect(), other = el(index ? "check-old" : "check-new").getBoundingClientRect();
    el(id).animate([{transform: `perspective(70rem) translate3d(${other.left - box.left}px, ${other.top - box.top}px, 0)`},
      {transform: `perspective(70rem) translate3d(${(other.left - box.left) / 2}px, ${(other.top - box.top) / 2}px, ${index ? 9 : -9}rem) rotateY(${index ? 28 : -28}deg)`}, {transform: "perspective(70rem)"}], {duration: 620, easing: "cubic-bezier(.5, 0, .2, 1)"});
  });
};
for (const id of ["python", "javascript"]) el("in-" + id).onclick = () => { checking.language = id; showAdapter(); };
el("check-copy").onclick = () => copyText(el("check-code").textContent, "Copied the adapter. Test it with both replies before you use it.");
el("save-report").onclick = saveReport;
el("share-case").onclick = shareCase;
el("try-live").onclick = runForReal;
el("try-live").hidden = el("look-ahead").hidden = backup;
el("look-ahead").onclick = () => {
  Object.assign(picked, {day: "monday", reply: 0, fixed: false});
  fillSwitches();
  renderTry();
  runForReal();
  el("complaint").value = aheadComplaint;
};
el("sound").onclick = () => {
  soundOn = !soundOn;
  el("sound").setAttribute("aria-pressed", String(soundOn));
  update(el("sound-label"), soundOn ? "Sound on" : "Sound off");
  tone("good");
  ambience();
  ringLater();
};
function fillSwitches() {
  switchButtons(el("try-day"), daySwitch.map(row => [row[1], row[2]]), index => daySwitch[index][0] === picked.day, index => { picked.day = daySwitch[index][0]; });
  switchButtons(el("try-reply"), replySwitch.map(row => [row[2]]), index => index === picked.reply, index => { picked.reply = index; });
}
fillSwitches();
renderHistory();
request("/api/measured").then(value => { measured = value; const dared = /^#solve=(\d{1,2})$/.exec(location.hash);
  renderTry(); nextSuspects(dared?.[1]); renderGame(); renderScore(); follow();
  // A link to a chapter only lands in the right place once the page has its full height.
  const chapter = CHAPTERS.find(([id]) => "#" + id === (dared ? "#solve" : location.hash));
  if (chapter && screen === "start") {
    history.replaceState(null, "", location.pathname + location.search);
    scrollTo({top: el(chapter[0]).offsetTop, behavior: "instant"});
  }
}).catch(() => {
  for (const id of ["try", "solve", "guess", "results"]) el(id).hidden = true;
  follow();
});
// Without recordings there is nothing to show here.
request("/api/recorded").then(value => { fillBest(value.cases || [value.case]); follow(); }).catch(() => { el("best").hidden = true; });
const linked = /^#case=([0-9a-f]{40})$/.exec(location.hash);
if (linked && !backup) openCase(linked[1]);
// A link pasted into a page that is already open only changes the address.
addEventListener("hashchange", () => { if (/^#(case|solve)=/.test(location.hash)) location.reload(); });

/* Open the page with #speed at the end of the address to see how fast it draws. */
if (location.hash === "#speed") {
  const shown = document.body.appendChild(node("p", "Measuring", "pace"));
  let frames = 0, since = performance.now(), worst = 0, last = since;
  const count = now => {
    frames++; worst = Math.max(worst, now - last); last = now;
    if (now - since > 1000) {
      const pace = stage.pace || {};
      shown.textContent = Math.round(frames * 1000 / (now - since)) + " frames a second · slowest " + Math.round(worst) + " ms · level " + pace.level + (pace.locked ? " held" : "") + " · " + pace.chip;
      frames = worst = 0; since = now;
    }
    requestAnimationFrame(count);
  };
  requestAnimationFrame(count);
}
