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
  "Now. Settle-up crashes. Everything you made today is on this desk."];
const FIXED = "Now, with a small fix. It works, and nothing is missing. That is the agent's job.";
let measured, soundOn = false, audio;

function many(tag, texts, className) { return texts.map(text => node(tag, text, className)); }

/* The desk */
function scene() {
  el("scene").innerHTML = `<svg viewBox="540 0 900 640" preserveAspectRatio="xMaxYMax meet">
  <defs><clipPath id="pane"><rect x="604" y="96" width="250" height="306" rx="4"/></clipPath>
  <linearGradient id="glass" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".22"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>
  <path class="beam" d="M604 402 854 402 1130 640 720 640Z"/>
  <g class="window">
    <rect x="584" y="76" width="290" height="346" rx="6" fill="#B97F1C" opacity=".35" transform="translate(12 12)"/>
    <rect x="584" y="76" width="290" height="346" rx="6" fill="#FFF8E8"/>
    <g clip-path="url(#pane)"><rect class="sky" x="604" y="96" width="250" height="306"/>
      <circle class="sun" cx="729" cy="190" r="34"/>
      <path class="cloud" d="M620 178h92a17 17 0 0 0-8-32 27 27 0 0 0-50-6 21 21 0 0 0-34 38Z"/>
      <path class="far" d="M590 330q50-60 104-22 40-54 90-10 40-30 90 10v110H590Z"/>
      <path class="near" d="M590 372q70-44 140-8 60-36 140 4v60H590Z"/>
      <path class="tree" d="M806 372v-34m0-4c-20 0-25-14-20-24-8-18 8-30 20-30s28 12 20 30c5 10 0 24-20 24Z"/></g>
    <path d="M729 96v306M604 244h250" stroke="#FFF8E8" stroke-width="12"/>
    <rect x="568" y="414" width="322" height="20" rx="4" fill="#FFF8E8"/><rect x="568" y="428" width="322" height="8" rx="3" fill="#E9D3A2"/>
  </g>
  <g class="thing" data-from="2" transform="rotate(-5 948 132)"><rect x="906" y="90" width="88" height="86" fill="#C98E22" opacity=".45" transform="translate(5 6)"/><rect x="906" y="90" width="88" height="86" fill="#FFFDF4"/><path d="M906 90h88v16h-88Z" fill="#F2B7A6"/><text x="950" y="134" class="hand">Trip</text><text x="950" y="158" class="hand">notes</text></g>
  <g class="thing" data-from="4" transform="rotate(4 1050 140)"><rect x="1008" y="98" width="88" height="86" fill="#C98E22" opacity=".45" transform="translate(5 6)"/><rect x="1008" y="98" width="88" height="86" fill="#BFE6F5"/><text x="1052" y="136" class="hand">Pack</text><text x="1052" y="160" class="hand">socks</text></g>
  <g class="thing" data-from="5" transform="rotate(-3 1148 128)"><rect x="1106" y="86" width="88" height="86" fill="#C98E22" opacity=".45" transform="translate(5 6)"/><rect x="1106" y="86" width="88" height="86" fill="#FBD5CB"/><text x="1150" y="124" class="hand">Meet</text><text x="1150" y="148" class="hand">at 6</text></g>
  <g class="thing" data-from="6"><rect x="1232" y="78" width="164" height="226" fill="#C98E22" opacity=".45" transform="translate(8 9)"/><rect x="1232" y="78" width="164" height="226" fill="#0F6B57"/>
    <circle cx="1346" cy="136" r="24" fill="#FFC93C"/><path d="M1232 222q36-62 78-26 34-48 86 6v52h-164Z" fill="#7CC49A"/><path d="M1232 244q60-40 164-8v68h-164Z" fill="#F7F1DF"/>
    <path d="M1296 244c-2-34-6-50-14-66m0 0c-10-8-24-6-30 4m30-4c-2-12-14-20-26-16m26 16c4-12 18-16 28-8m-28 8c10-4 22 2 24 14" fill="none" stroke="#2B1A10" stroke-width="5" stroke-linecap="round"/>
    <text x="1314" y="272" class="poster-type">Weekend</text><text x="1314" y="292" class="poster-type">by the sea</text></g>
  <rect x="-3000" y="610" width="8000" height="26" fill="#B4703A"/><rect x="-3000" y="610" width="8000" height="7" fill="#D08C50"/><rect x="-3000" y="636" width="8000" height="124" fill="#5A2F1A"/><rect x="-3000" y="636" width="8000" height="10" fill="#43210F"/>
  <g class="computer">
    <path d="M986 520h100l12 78H974Z" fill="#D9CDB8"/><path d="M986 520h100l3 20H983Z" fill="#B9AB93"/><rect x="940" y="596" width="192" height="16" rx="6" fill="#EFE6D6"/>
    <rect x="856" y="236" width="360" height="292" rx="18" fill="#2B1A10" opacity=".28" transform="translate(12 10)"/><rect x="856" y="236" width="360" height="292" rx="18" fill="#EFE6D6"/><path d="M856 492h360v18a18 18 0 0 1-18 18H874a18 18 0 0 1-18-18Z" fill="#D9CDB8"/>
    <rect x="876" y="256" width="320" height="226" rx="8" fill="#fff"/><path d="M876 264a8 8 0 0 1 8-8h304a8 8 0 0 1 8 8v30H876Z" class="bar"/><text x="892" y="281" class="app-name">Trip Kitty</text><circle class="lamp" cx="1192" cy="510" r="5"/>
    <g class="good"><text x="896" y="330" class="app-small">Settle-up</text><text x="896" y="368" class="app-row">Asha gets</text><text x="1176" y="368" class="app-row end">41.60 INR</text><path d="M896 386h280" stroke="#E6DFD2" stroke-width="2"/><text x="896" y="418" class="app-row">Dev owes</text><text x="1176" y="418" class="app-row end">41.60 INR</text><path d="M1140 454l10 10 20-22" fill="none" stroke="#0E7A4B" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></g>
    <g class="bad"><text x="896" y="340" class="app-crash">Settle-up crashed</text><text x="896" y="372" class="app-small">Expected the reference as text.</text><text x="896" y="394" class="app-small">Received the number 1042.</text><path d="M896 424h250M896 444h196" stroke="#F3C4B9" stroke-width="10" stroke-linecap="round"/></g>
    <rect x="876" y="256" width="320" height="226" rx="8" fill="url(#glass)"/>
  </g>
  <g class="thing low" data-from="3"><path d="M1262 520h118v92h-118Z" fill="#D59A5B"/><path d="M1262 520h118l-12-16h-94Z" fill="#E9B679"/><path d="M1312 504h18v108h-18Z" fill="#FFF8E8"/><rect x="1272" y="552" width="98" height="38" rx="3" fill="#fff"/><text x="1321" y="569" class="label">library</text><text x="1321" y="584" class="label">2.14.4</text></g>
  <g class="thing low" data-from="6"><path d="M1176 640v-76l8-7 8 7 8-7 8 7 8-7 8 7 8-7 8 7v76Z" fill="#fff"/><text x="1208" y="586" class="label">Late</text><text x="1208" y="601" class="label">checkout</text><text x="1208" y="622" class="label strong">27.13</text></g>
  ${cat("translate(664 440)")}
  </svg>`;
}

function cat(place) {
  return `<g class="cat" transform="${place}"><ellipse cx="86" cy="174" rx="92" ry="9" fill="#43210F" opacity=".3"/>
    <path class="tail" d="M132 160c34 8 52-8 46-34-4-18-22-16-22-2" fill="none" stroke="#2B1A10" stroke-width="17" stroke-linecap="round"/>
    <path d="M28 172C18 112 44 78 84 78s68 34 58 94Z" fill="#2B1A10"/><path d="M62 172c-2-36 4-62 22-62s26 26 24 62Z" fill="#FFF8E8"/>
    <g class="cat-head"><path d="M36 58 34 6c0-5 5-6 9-3l22 19q19-5 40 0l22-19c4-3 9-2 9 3l-2 52c0 28-22 44-49 44S36 86 36 58Z" fill="#2B1A10"/><path d="m44 16 14 13-13 11Zm82 0-14 13 13 11Z" fill="#E8836B"/>
      <path d="M85 60c-16 0-28 12-24 24 3 9 13 13 24 13s21-4 24-13c4-12-8-24-24-24Z" fill="#FFF8E8"/>
      <g class="eyes-open"><circle cx="61" cy="53" r="13" fill="#FFC93C"/><circle cx="109" cy="53" r="13" fill="#FFC93C"/><circle class="pupil" cx="61" cy="53" r="6" fill="#2B1A10"/><circle class="pupil" cx="109" cy="53" r="6" fill="#2B1A10"/></g>
      <path class="eyes-shut" d="M50 54q11 9 22 0m26 0q11 9 22 0" fill="none" stroke="#FFC93C" stroke-width="5" stroke-linecap="round"/>
      <path d="M79 69h12l-6 7Z" fill="#E8836B"/><path class="smile" d="M75 81q5 5 10 0 5 5 10 0" fill="none" stroke="#2B1A10" stroke-width="3" stroke-linecap="round"/><ellipse class="gasp" cx="85" cy="86" rx="6" ry="7" fill="#2B1A10"/></g>
    <path d="M52 103q33 14 66 0" fill="none" stroke="#D93A22" stroke-width="9" stroke-linecap="round"/><circle cx="85" cy="113" r="7" fill="#FFC93C"/></g>`;
}

function setHour(hour, fixed = false) {
  const desk = el("desk");
  desk.dataset.time = hour;
  desk.dataset.works = String(fixed || hour <= 2);
  desk.dataset.fixed = String(fixed);
  el("clock").value = hour;
  el("clock").setAttribute("aria-valuetext", HOURS[hour - 1]);
  for (const thing of el("scene").querySelectorAll(".thing")) thing.classList.toggle("gone", Number(thing.dataset.from) > hour);
  update(el("clock-says"), fixed ? FIXED : SAYS[hour - 1]);
  [...el("hours-shown").children].forEach((item, index) => item.classList.toggle("at", index + 1 === hour));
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
const picked = {day: "monday", reply: 1};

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
      renderTry();
    };
    return button;
  }));
}

function squares(results4, fixed) {
  const rows = [["Old app", results4[0], results4[1]], ["Today's app", results4[2], results4[3]]];
  if (fixed) rows.push(["Today + fix", "P", "P"]);
  const table = node("table");
  const head = node("tr");
  head.append(...["App", "Old reply", "New reply"].map(text => { const cell = node("th", text); cell.scope = "col"; return cell; }));
  table.append(head);
  for (const [name, ...cells] of rows) {
    const row = node("tr", undefined, name === "Today + fix" ? "fix" : "");
    const label = node("th", name);
    label.scope = "row";
    row.append(label, ...cells.map(value => {
      const [text, style] = results[value] || ["not needed", "skipped"];
      return node("td", text, style);
    }));
    table.append(row);
  }
  return table;
}

function lossText(rollback) {
  if (!rollback) return "Rolling back can't help. No earlier copy handles today's reply.";
  if (!rollback.lost.length) return "";
  const names = {"library upgrade": "the upgrade", notes: "your later notes", poster: "the poster", "new expense": "the new expense"};
  const lost = rollback.lost.map(item => names[item] || item);
  const last = lost.pop();
  return "Rolling back to " + HOURS[rollback.position - 1] + " works too, but you lose " + (lost.length ? lost.join(", ") + " and " : "") + last + ".";
}

function renderTry() {
  if (!measured) return;
  const [choice, typed] = replySwitch[picked.reply];
  const found = measured.cases.find(item => item.day === picked.day && item.choice === choice && item.typed === typed);
  el("try-squares").replaceChildren();
  if (!found) {
    update(el("try-verdict"), "We haven't measured this pair.");
    update(el("try-why"), "Run it for real to find out.");
    update(el("try-rollback"), "");
    return;
  }
  const table = squares(found.squares, found.fixed);
  el("try-squares").append(table);
  update(el("try-verdict"), verdicts[found.verdict][0]);
  update(el("try-why"), whys[found.verdict]);
  const broken = !["cannot_reproduce", "not_sure"].includes(found.verdict);
  update(el("try-rollback"), broken ? lossText(found.rollback) + (found.fixed ? " The fix loses nothing." : "") : "");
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
const game = {round: 0, you: [], ai: []};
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
  if (game.round >= rounds.length) {
    const mine = game.you.filter(Boolean).length, theirs = game.ai.filter(Boolean).length;
    const line = node("h3", "You got " + mine + " of 5. The AI got " + theirs + ".", "big-answer");
    line.tabIndex = -1;
    const again = node("button", "Play again", "secondary");
    again.type = "button";
    again.onclick = () => { Object.assign(game, {round: 0, you: [], ai: []}); renderGame(true); };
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
      reveal.replaceChildren(squares(item.squares, item.fixed), words);
      tone(right ? "good" : "bad");
    };
    answers.append(button);
  }
  box.replaceChildren(title, clues(item), answers, reveal);
  if (focus) title.focus({preventScroll: true});
}

/* Results */
function renderScore() {
  const rows = [["agent", "This agent", "right", "not sure", "wrong"], ["rollback", "Rolling back to the last copy that worked", "works again", "no such copy", "still broken"],
    ["history", "Testing old copies with only today's reply", "right", "can't tell", "wrong"], ["ai", "AI reading the changes", "right", "not sure", "wrong"]];
  el("score").replaceChildren(...rows.map(([key, name, ...words]) => {
    const counts = measured.methods[key];
    const row = node("div", undefined, "score-row");
    const marks = node("div", undefined, "marks");
    marks.setAttribute("aria-hidden", "true");
    counts.forEach((count, kind) => { for (let i = 0; i < count; i++) marks.append(node("i", undefined, ["yes", "unsure", "no"][kind])); });
    const text = counts.map((count, kind) => count ? count + " " + words[kind] : "").filter(Boolean).join(", ");
    row.append(node("h3", name), marks, node("p", text));
    return row;
  }));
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
  const notes = {open: [[330, 0]], good: [[523, 0], [659, .1], [784, .2]], bad: [[262, 0], [208, .14]], tick: [[880, 0]]}[kind];
  for (const [pitch, wait] of notes) {
    const wave = audio.createOscillator(), level = audio.createGain(), at = audio.currentTime + wait;
    wave.type = "triangle";
    wave.frequency.value = pitch;
    level.gain.setValueAtTime(.0001, at);
    level.gain.exponentialRampToValueAtTime(kind === "tick" ? .05 : .16, at + .01);
    level.gain.exponentialRampToValueAtTime(.0001, at + (kind === "tick" ? .06 : .3));
    wave.connect(level).connect(audio.destination);
    wave.start(at);
    wave.stop(at + .35);
  }
}

hooks.journey = (journey, finished) => {
  renderStages(journey, finished);
  renderPredict(journey, finished);
  if (journey.heard !== journey.opened) { if (journey.heard !== undefined && !finished) tone("open"); journey.heard = journey.opened; }
};
hooks.answer = (journey, verdict, repaired) => {
  renderRollback(journey, verdict, repaired);
  const guess = el("your-guess");
  guess.hidden = !journey.guess || !Object.hasOwn(whys, verdict);
  update(guess, guess.hidden ? "" : "You guessed “" + NAMES[journey.guess].toLowerCase() + "”. " + (journey.guess === verdict ? "You were right." : "Not this time."));
  el("share-case").hidden = backup || !/^[0-9a-f]{40}$/.test((mode === "recorded" ? replay?.saved : journey.status)?.id || "") ||
    mode === "recorded" && replay.from !== "start" || mode === "recorded" && !replay.shareable;
  el("answer-cat").dataset.works = String(repaired || verdict === "cannot_reproduce");
  if (mode === "live") remember(journey, verdict);
  if (!journey.rang) { journey.rang = true; tone(repaired || verdict === "cannot_reproduce" ? "good" : "bad"); }
};

scene();
el("answer-cat").innerHTML = `<svg viewBox="0 -4 200 190">${cat("translate(4 0)")}</svg>`;
el("hours").replaceChildren(...HOURS.map((_, index) => Object.assign(node("option"), {value: index + 1})));
el("hours-shown").replaceChildren(...many("span", HOURS));
setHour(6);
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
