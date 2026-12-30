"use strict";

/* One plain label for the thing that just happened. Live cases, recordings and the four moments all use it. */
const timeOf = position => HOURS[position - 1] || "copy " + position;
const copyName = position => position === 6 ? "Today's copy" : "The " + timeOf(position) + " copy";

hooks.event = (journey, event) => {
  const say = (title, text = "") => { journey.label = {title, text}; };
  switch (event.type) {
    case "computers": {
      const local = journey.machine.at(-1)?.computer.startsWith("local-");
      if (journey.state === "PROVING") say("Testing the fix on a fresh copy of today.", "Seven checks. If one fails, the fix is thrown away.");
      else if (event.opened === 1) say(local ? "This is a fresh copy of the computer." : "This is a real computer on Fly.io.", "It was copied from yours a moment ago, and it can't reach the internet.");
      else say("Computer " + event.opened + ": " + lower(copyName(event.position)) + ".", "It's deleted as soon as its tests are done.");
      break;
    }
    case "measurement":
      if (event.lane !== "today") break;
      if (event.position === 6) say(event.result === "F" ? "Today's app is broken." : event.result === "P" ? "Today's app works." : "Today's app gave no clear answer.",
        event.result === "F" ? failures[event.signature] : "Three runs in a row, each in a fresh process.");
      else say(copyName(event.position) + (event.result === "P" ? " works with today's reply." : event.result === "F" ? " is broken too." : " gave no clear answer."), "Three runs in a row, each in a fresh process.");
      break;
    case "forecast_plan":
      say("Nothing is broken, so it looks ahead.", "It tries replies the service could send later.");
      break;
    case "forecast":
      if (event.position === 6 && event.result === "F") say("This would crash today's app.", event.label + ".");
      else if (event.result !== "?") say(copyName(event.position) + (event.result === "P" ? " would be fine." : " would crash."), event.label + ".");
      break;
    case "fragile":
      say("Warned before it broke.", "If " + lower(event.label) + ", settle-up will crash. That started with your " + timeOf(event.since) + " copy.");
      break;
    case "verdict":
      if (event.verdict !== "cannot_reproduce") say(verdicts[event.verdict]?.[0] || "Finished.", "Code decided this from the test results. The AI had no say.");
      break;
    case "recalled":
      journey.known = true;
      say("It has seen this break before.", "It takes the saved fix from Box and tests it again before trusting it.");
      break;
    case "fix_attempt":
      say(event.result === "passed" ? (journey.known && event.number === 1 ? "The remembered fix" : "Fix " + event.number) + " passed all seven checks." : "Fix " + event.number + " was rejected.",
        event.result === "passed" ? "Nothing you made today was lost." : attemptLine(event).replace(/^Fix \d+ did not work\. /, ""));
      break;
    case "remembered":
      say("It will remember this fix.", "Saved in Box. The next case like this starts with it.");
      break;
  }
};

/* A recording's own turning points, in its own times. */
function chaptersOf(saved) {
  const events = (saved.events || []).filter(event => Number.isFinite(event.at)), found = [];
  const add = (event, name) => { if (event && !found.some(item => item.name === name)) found.push({name, at: event.at - events[0].at}); };
  const first = test => events.find(test);
  add(first(event => event.type === "computers"), "Opens a computer");
  const today = first(event => event.type === "measurement" && event.position === 6 && event.lane === "today");
  add(today, today?.result === "F" ? "Sees it break" : "Today works");
  add(first(event => event.state === "SCANNING"), "Opens older copies");
  add(first(event => event.type === "forecast" && event.result === "F"), "Finds a reply that would crash");
  add(first(event => event.type === "verdict" && event.verdict !== "cannot_reproduce"), "Finds the cause");
  add(first(event => event.type === "fragile"), "Finds your change");
  add(first(event => event.type === "recalled"), "Remembers a fix");
  for (const event of events) if (event.type === "fix_attempt") add(event, event.result === "passed" ? "Fix " + event.number + " passes" : "Fix " + event.number + " rejected");
  add(first(event => event.type === "remembered"), "Saves the fix");
  return found.sort((a, b) => a.at - b.at);
}

hooks.recording = replay => {
  const holder = el("chapter-marks");
  replay.chapters = chaptersOf(replay.saved);
  holder.hidden = !replay.chapters.length;
  holder.replaceChildren(...replay.chapters.map(chapter => {
    const item = node("li"), button = node("button", chapter.name);
    button.type = "button";
    button.append(node("small", shortTime(chapter.at - (replay.started ? replay.started - replay.base : 0))));
    button.onclick = () => seekTo(chapter.at);
    item.append(button);
    return item;
  }));
};
hooks.seek = replay => {
  const at = replay.chapters?.findLastIndex(chapter => chapter.at <= replay.elapsed + .001);
  [...el("chapter-marks").children].forEach((item, index) => {
    const now = index === at;
    if (item.classList.contains("now") === now && item.classList.contains("past") === index < at) return;
    item.classList.toggle("now", now);
    item.classList.toggle("past", index < at);
    if (now) item.firstChild.setAttribute("aria-current", "step"); else item.firstChild.removeAttribute("aria-current");
  });
};

/* Paint any case, live or recorded, on the six sheets of glass. */
function lanesOf(journey) {
  const lane = name => HOURS.map((_, index) => laneResult(journey, name, index + 1) || null);
  const own = lane("own"), today = lane("today"), fixed = journey.fixed.length === 2 && journey.fixed.every(result => result === "P");
  return {fixed, own: fixed ? patched(own) : own, today: fixed ? patched(today) : today,
    shown: today.map((result, index) => fixed && index === 5 ? "P" : result || own[index] || "-")};
}

/* The four best moments. Each one is a real part of a recorded case, played on the page. */
const BEST = [
  {word: "Finds it", why: "Your change, their change, or both. It runs the copies to find out.",
    fits: saved => saved.events.some(event => event.type === "verdict" && event.verdict === "both_together"),
    from: event => event.state === "REPRODUCING", to: event => event.type === "verdict"},
  {word: "Fixes it", why: "A fix must pass seven checks. One that fails is thrown away.",
    fits: saved => saved.events.some(event => event.type === "fix_attempt" && event.result === "rejected") && saved.events.some(event => event.type === "fixed_grid"),
    from: event => event.state === "FIXING", to: event => event.type === "fixed_grid"},
  {word: "Warns you", why: "Nothing is broken yet. It finds the reply that would crash your app.",
    fits: saved => saved.events.some(event => event.type === "fragile"),
    from: event => event.state === "LOOKING", to: event => event.type === "fragile"},
  {word: "Remembers", why: "The same break comes back. It starts with the fix that worked.",
    fits: saved => saved.events.some(event => event.type === "recalled") && saved.events.some(event => event.type === "fixed_grid"),
    from: event => event.state === "FIXING", to: event => event.type === "fixed_grid"}
];
const showing = {ready: false, at: -1, chosen: false, seen: false, timer: 0, journey: null};

function fillBest(recordings) {
  const timed = recordings.filter(saved => (saved.events || []).some(event => Number.isFinite(event.at)));
  for (const moment of BEST) {
    moment.saved = timed.find(moment.fits) || (moment.word === "Fixes it" ? timed.find(saved => saved.events.some(event => event.type === "fixed_grid")) : undefined);
    if (!moment.saved) continue;
    const events = moment.events = moment.saved.events.filter(event => Number.isFinite(event.at));
    moment.first = events.findIndex(moment.from);
    moment.end = events.findIndex((event, index) => index > moment.first && moment.to(event));
    if (moment.first < 0 || moment.end < 0) moment.saved = undefined;
  }
  const shown = BEST.filter(moment => moment.saved);
  el("best").hidden = !shown.length;
  showing.ready = shown.length > 0;
  el("best-words").replaceChildren(...BEST.map((moment, index) => {
    const button = node("button", undefined, "best-word");
    button.type = "button";
    button.hidden = !moment.saved;
    button.append(node("b", moment.word), node("span", moment.why));
    button.setAttribute("aria-pressed", "false");
    button.onclick = () => { showing.chosen = true; playBest(index); };
    return button;
  }));
}

/* Works without the glass too, where the picture of the six copies is hidden. */
function bestInView() {
  const box = el("best").getBoundingClientRect();
  return screen === "start" && !document.hidden && box.height > 0 && box.top < innerHeight * .7 && box.bottom > innerHeight * .3;
}

function playBest(index) {
  const moment = BEST[index];
  if (!moment?.saved) return;
  clearTimeout(showing.timer);
  const {events, first, end, saved} = moment, base = events[0].at, length = events[end].at - events[first].at;
  const journey = newJourney({day: saved.reveal?.day || "monday", complaint: saved.complaint});
  for (const event of events.slice(0, first)) consume(journey, event);
  journey.label = null;
  // Long parts play faster than they happened. The page says by how much.
  const speed = Math.max(1, Math.round(length / 9));
  Object.assign(showing, {at: index, journey, next: first, elapsed: 0, wall: performance.now(), over: false, speed, length, start: events[first].at, base});
  stage.lanes([], []);
  [...el("best-words").children].forEach((button, at) => button.setAttribute("aria-pressed", String(at === index)));
  if (calm.matches) showing.elapsed = length;
  tickBest();
}

function tickBest() {
  clearTimeout(showing.timer);
  const moment = BEST[showing.at], journey = showing.journey;
  if (!moment || showing.over) return;
  const now = performance.now(), away = !bestInView();
  if (!away) showing.elapsed += Math.min(.4, (now - showing.wall) / 1000) * showing.speed;
  showing.wall = now;
  while (showing.next <= moment.end && moment.events[showing.next].at - showing.start <= showing.elapsed + .001) consume(journey, moment.events[showing.next++]);
  showing.over = showing.next > moment.end;
  drawBest();
  if (!showing.over) showing.timer = setTimeout(tickBest, 100);
  else if (!showing.chosen && !calm.matches) {
    const next = BEST.findIndex((item, at) => at > showing.at && item.saved);
    if (next > 0) showing.timer = setTimeout(function wait() { bestInView() ? playBest(next) : showing.timer = setTimeout(wait, 600); }, 3600);
  }
}

function drawBest() {
  const {journey, at, over, length, speed} = showing, moment = BEST[at];
  if (!journey) return;
  const button = el("best-words").children[at], {own, today, fixed, shown} = lanesOf(journey);
  button.style.setProperty("--part", over ? 1 : Math.min(1, showing.elapsed / Math.max(.1, length)).toFixed(3));
  showing.shown = shown;
  if (resting.name === "best") {
    stage.lanes(own, today);
    stage.fix(fixed);
    stage.open(over ? 0 : journey.active);
  }
  const key = JSON.stringify([own, today]);
  if (showing.key !== key) { showing.key = key; copies(el("best-copies"), [own, today], false); }
  update(el("best-title"), journey.label?.title || "");
  update(el("best-text"), journey.label?.text || "");
  const step = journey.machine.at(-1);
  update(el("best-line"), step ? "$ " + step.command : "");
  const day = catalogue.days.find(item => item.id === moment.saved.reveal?.day)?.name || "Recorded";
  update(el("best-clock"), "Recorded on Fly.io · " + day + " case · " + shortTime(showing.start - (moment.saved.started_at || showing.base) + (over ? length : showing.elapsed)) + (speed > 1 ? " · played " + speed + "× faster" : ""));
}

el("best-open").onclick = () => {
  const moment = BEST[Math.max(0, showing.at)];
  if (!moment.saved) return;
  startRecording(moment.saved, "start");
  seekTo(moment.events[moment.first].at - moment.events[0].at);
  scrollTo(0, 0);
};
