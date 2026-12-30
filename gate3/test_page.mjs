// Browser checks use the installed Chrome or Edge and Node's built-in WebSocket.
import assert from "node:assert/strict";
import {spawn, spawnSync} from "node:child_process";
import {createServer} from "node:http";
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {setTimeout as sleep} from "node:timers/promises";
import test from "node:test";

const root = fileURLToPath(new URL(".", import.meta.url));
const samples = JSON.parse(readFileSync(join(root, "fixtures", "page-cases.json"), "utf8"));
const exe = [process.env.IWY_CHROMIUM, "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/chromium",
  "/usr/bin/google-chrome"].find(path => path && existsSync(path));
const ids = ["monday", "tuesday"];
const catalogue = {
  days: ids.map((id, index) => ({
    id, name: index === 0 ? "Monday" : "Tuesday",
    checkpoints: ["09:10", "10:00", "11:30", "13:15", "15:40", "Now"].map((time, position) => ({
      time, position: position + 1, note: ["Morning copy", "Notes edited", "Late morning copy",
        "Packing note", "Meetup note", "Poster and expense"][position]
    }))
  })),
  replies: ["unchanged", "number", "renamed", "not_recorded", "typed"].map((id, i) => ({
    id, label: ["Same as before", "The reference arrives as a number", "A field was renamed",
      "Nothing was recorded", "Type your own value"][i],
    reply: [{currency: "INR", rate: 83.2, reference: "1042"}, {currency: "INR", rate: 83.2, reference: 1042},
      {currency: "INR", price: 83.2, reference: "1042"}, null, null][i]
  })),
  examples: ["Settle-up worked before, now it crashes."]
};

const plainHeaders = {
  "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; font-src 'self'; form-action 'self'",
  "X-Content-Type-Options": "nosniff"
};

function fixtureServer() {
  const current = {sample: samples.both_together, stage: "queued", ready: true, recorded: samples.gate2};
  const assets = {"/": ["index.html", "text/html"], "/app.css": ["app.css", "text/css"],
    "/app.js": ["app.js", "application/javascript"], "/day.js": ["day.js", "application/javascript"],
    "/icon.svg": ["icon.svg", "image/svg+xml"], "/type.woff2": ["type.woff2", "font/woff2"],
    "/stage.js": ["stage.js", "application/javascript"], "/fix.js": ["fix.js", "application/javascript"], "/moments.js": ["moments.js", "application/javascript"], "/api/measured": ["measured.json", "application/json"]};
  const http = createServer(async (req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    const path = url.pathname;
    const json = (value, status = 200) => {
      res.writeHead(status, {...plainHeaders, "Content-Type": "application/json"});
      res.end(JSON.stringify(value));
    };
    if (assets[path]) {
      const [file, type] = assets[path];
      const source = type.startsWith("font/") ? readFileSync(join(root, file)) : readFileSync(join(root, file), "utf8").replace("<!-- mode -->", '<span class="mode">LOCAL TEST</span>');
      res.writeHead(200, {...plainHeaders, "Content-Type": type + "; charset=utf-8"});
      res.end(source);
      return;
    }
    if (path === "/api/health") return json({ready: current.ready, cases_left_today: current.budget ? 0 : 4});
    if (path === "/api/days") {
      if (current.waking) return json({message: "Waking"}, 503);
      return json(catalogue);
    }
    if (path === "/api/recorded") return json({case: current.recorded, label: "Recorded case", recorded: true});
    const sample = current.sample;
    const now = Date.now() / 1000;
    const base = {id: sample.id, lock_code: sample.lock_code, server_time: now, test: "settle_total"};
    if (path === "/api/cases") {
      let content = "";
      for await (const chunk of req) content += chunk;
      const input = JSON.parse(content);
      if (input.complaint.includes("invalid test detail")) {
        return json({message: 'Enter one JSON value. Put quotes around text, like "A12".', field: "typed"}, 422);
      }
      if (current.budget) return json({message: "Today's case budget is used up. You can watch a recorded case."}, 429);
      if (!current.ready) return json({message: "The case worker is unavailable. You can watch a recorded case."}, 503);
      if (current.rejected) {
        return json({...base, state: "NOT_SURE", reason: current.rejected, examples: catalogue.examples, events: [],
          message: current.rejected === "model_unavailable" ? "I could not reach the model to choose a test." : "No matching test."}, 201);
      }
      return json({...base, cancel_secret: "fixture-only-cancel", state: "CONFIRMING", confirm_by: now + 120, events: []}, 201);
    }
    if (path.endsWith("/confirm")) return json({...base, state: "QUEUED", queue_place: 2, events: []});
    if (path.endsWith("/cancel")) {
      current.stage = "cancelled";
      return json({...base, state: "REPRODUCING", events: [
        {seq: 99, type: "cancelling", message: "I am stopping the case and closing its computer."}
      ]});
    }
    if (!path.startsWith("/api/cases/")) return json({message: "Missing"}, 404);
    if (current.rejected) {
      const message = current.rejected === "model_unavailable" ? "I could not reach the model to choose a test." : "No matching test.";
      return json({...base, state: "NOT_SURE", reason: current.rejected, message,
        proof: path.endsWith("/proof") ? {message} : undefined, events: []});
    }
    if (current.stage === "lost") return json({message: "Connection lost"}, 503);
    const since = Number(url.searchParams.get("since"));
    if (current.stage === "failed" || current.stage === "expired" || current.stage === "cancelled") {
      const state = current.stage === "failed" ? "FAILED" : "CANCELLED";
      const message = {failed: "I could not verify the case.", expired: "The case expired before the test was confirmed.",
        cancelled: "The case was cancelled."}[current.stage];
      return json({...base, state, message, proof: path.endsWith("/proof") ? {message} : undefined, events: []});
    }
    if (path.endsWith("/proof")) return json(sample);
    if (current.stage === "finished") {
      return json({...sample, server_time: now, events: sample.events.filter(event => event.seq > since)});
    }
    const first = sample.events.findIndex(event => event.type === "measurement");
    const events = current.stage === "first" ? sample.events.slice(0, first + 1) : [];
    return json({...base, state: current.stage === "first" ? "REPRODUCING" : "QUEUED", queue_place: 2,
      started_at: current.stage === "first" ? now - 6 : null, events: events.filter(event => event.seq > since)});
  });
  return {http, current};
}

async function until(operation, timeout = 8000) {
  const limit = Date.now() + timeout;
  do {
    const result = await operation();
    if (result) return result;
    await sleep(60);
  } while (Date.now() < limit);
  assert.fail("Browser condition did not become true.");
}

async function browser(directory) {
  const slot = createServer();
  await new Promise(resolve => slot.listen(0, "127.0.0.1", resolve));
  const port = slot.address().port;
  await new Promise(resolve => slot.close(resolve));
  const child = spawn(exe, ["--headless=new", "--remote-debugging-port=" + port, "--no-first-run", "--disable-sync",
    "--disable-background-networking", "--disable-component-update", "--disable-default-apps", "--no-proxy-server",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
    "--window-size=1280,850", "--user-data-dir=" + directory, "about:blank"],
  {stdio: ["ignore", "ignore", "pipe"], windowsHide: true});
  let diagnostics = "";
  child.stderr.setEncoding("utf8").on("data", data => { diagnostics = (diagnostics + data).slice(-2000); });
  let ws;
  try {
    const pages = await until(async () => {
      if (child.exitCode !== null) throw new Error("Chromium exited (" + child.exitCode + "). " + diagnostics);
      try {
        return await (await fetch("http://127.0.0.1:" + port + "/json/list", {signal: AbortSignal.timeout(1000)})).json();
      } catch { return false; }
    }, 16000);
    ws = new WebSocket(pages.find(page => page.type === "page").webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, {once: true});
      ws.addEventListener("error", reject, {once: true});
    });
    let serial = 0;
    const pending = new Map();
    const requests = [];
    ws.addEventListener("message", event => {
      const reply = JSON.parse(event.data);
      if (reply.method === "Network.requestWillBeSent") requests.push(reply.params.request.url);
      const waiter = pending.get(reply.id);
      if (!waiter) return;
      pending.delete(reply.id);
      if (reply.error) waiter.reject(new Error(reply.error.message));
      else waiter.resolve(reply.result);
    });
    const send = (method, params = {}) => new Promise((resolve, reject) => {
      pending.set(++serial, {resolve, reject});
      ws.send(JSON.stringify({id: serial, method, params}));
    });
    const evaluate = async expression => {
      const response = await send("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true});
      if (response.exceptionDetails) throw new Error(response.exceptionDetails.exception?.description || expression);
      return response.result.value;
    };
    return {send, evaluate, requests, close: async () => {
      await Promise.race([send("Browser.close").catch(() => {}), sleep(500)]);
      ws.close();
      for (let i = 0; i < 15 && child.exitCode === null; i++) await sleep(100);
      if (child.exitCode === null) child.kill();
    }};
  } catch (error) {
    ws?.close();
    child.kill();
    throw error;
  }
}

test("the same page displays real saved case evidence and handles interrupted visits", {skip: !exe, timeout: 170000}, async t => {
  const evidence = join(root, "..", ".gate3-evidence");
  mkdirSync(evidence, {recursive: true});
  const directory = mkdtempSync(join(evidence, "iwy-page-"));
  const {http, current} = fixtureServer();
  await new Promise(resolve => http.listen(0, "127.0.0.1", resolve));
  let tab;
  try {
    tab = await browser(directory);
    const url = "http://127.0.0.1:" + http.address().port;
    const read = id => tab.evaluate("document.getElementById(" + JSON.stringify(id) + ")?.textContent");
    const seen = id => tab.evaluate("!!document.getElementById(" + JSON.stringify(id) + ")?.getClientRects().length");
    const click = id => tab.evaluate("document.getElementById(" + JSON.stringify(id) + ").click()");
    async function reset() {
      current.stage = "queued";
      current.ready = true;
      current.budget = false;
      current.rejected = null;
      const navigation = await tab.send("Page.navigate", {url});
      assert.equal(navigation.errorText, undefined, "Loopback navigation failed.");
      await until(() => tab.evaluate("!!document.querySelector('#begin:not(:disabled)')"));
      const origin = await tab.evaluate("sessionStorage.clear(); performance.timeOrigin");
      await tab.send("Page.reload");
      await until(() => tab.evaluate("performance.timeOrigin !== " + origin +
        " && !!document.querySelector('#begin:not(:disabled)') && !document.getElementById('start').hidden"));
    }
    async function start(sample = samples.both_together) {
      current.sample = sample;
      await reset();
      await click("begin");
      await tab.evaluate("document.querySelector(" + JSON.stringify('[name=day][value="' + sample.reveal.day + '"]') +
        ").click(); document.querySelector(" + JSON.stringify('[name=choice][value="' + sample.reveal.choice + '"]') + ").click()");
      await click("submit");
      await until(() => seen("confirmation"));
      assert.match(await read("lock"), /…/);
      await click("confirm");
      await until(async () => /You're number 2/.test(await read("doing")));
    }
    function finish() { current.stage = "finished"; }

    await t.test("measurements arrive individually and resume after a lost connection and refresh", async () => {
      await start();
      assert.equal(await read("a"), "—");
      assert.equal(await read("e"), "");
      current.stage = "first";
      await until(() => seen("today-6"));
      await until(async () => (await read("own-6")) === "✕ broken");
      assert.equal(await read("today-6"), "");
      current.stage = "lost";
      await until(async () => /Connection lost/.test(await read("page-status")));
      current.stage = "first";
      await tab.send("Page.reload");
      await until(async () => (await read("own-6")) === "✕ broken");
      assert.equal(await read("e"), "");
      finish();
      await until(async () => (await read("e")) === "✓ works" && await seen("answer"));
      await until(async () => /matches/.test(await read("lock-check")));
      assert.match(await read("frame-3"), /became fragile/);
      assert.match(await read("frame-6"), /failed/);
      assert.equal(await read("own-1"), "not needed");
      await until(async () => /Asha gets 41.60 INR/.test(await read("after")));
      await click("show-proof");
      assert.match(await read("proof-body"), /Measured runs.*Seven checks/s);
      await tab.evaluate("el('proof-drawer').close()");
      if (process.env.IWY_PAGE_SCREENSHOT) {
        await tab.evaluate("window.scrollTo(0,0)");
        const shot = await tab.send("Page.captureScreenshot");
        writeFileSync(process.env.IWY_PAGE_SCREENSHOT, Buffer.from(shot.data, "base64"));
      }
    });

    for (const [type, title] of Object.entries({both_together: "It took both.", your_change: "It was your change.",
      outside_change: "The outside service changed.", either_one: "Either change breaks it.",
      cannot_reproduce: "It works today.", not_sure: "Not sure yet."})) {
      await t.test(title, async () => {
        await start(samples[type]);
        finish();
        await until(async () => await read("verdict") === title);
        if (type === "outside_change") {
          await until(() => seen("reply-difference"));
          assert.ok(await tab.evaluate("el('old-reply').querySelector('mark') !== null"));
        }
        if (type === "your_change") {
          await until(() => seen("repair"));
          assert.match(await read("notes"), /Fix 1 did not work/);
          assert.match(await read("frame-3"), /broke here/);
        }
        if (type === "not_sure") await until(async () => /not recorded/.test(await read("no-fix")));
      });
    }

    await t.test("a working app gets an early warning, and the computer's own steps are shown", async () => {
      await start(samples.fragile);
      finish();
      await until(async () => await read("verdict") === "It works. For now.");
      assert.match(await read("verdict-detail"), /If the reference becomes a number, it breaks\. That started with your 11:30 copy, when the library went from 1\.10\.27 to 2\.14\.4/);
      assert.equal(await read("lane-today"), "If the reference becomes a number");
      assert.match(await read("frame-3"), /became fragile/);
      assert.equal(await read("today-3"), "✕ broken");
      assert.equal(await read("new-side"), "Possible reply");
      assert.equal(await read("f"), "✓ works");
      await until(() => seen("repair"));
      assert.equal(await seen("rollback"), false);
      assert.match(await read("notes"), /saved this fix in Box/);
      assert.equal(await seen("machine-peek"), false);
      assert.match(await read("machine-log"), /fork local-patient at 11:30 as local-probe-\d.*run 1 {2}broken {2}[\d.]+ s {2}reference:string_type/s);
      assert.match(await tab.evaluate("reportText(live)"), /Looking ahead.*The reference becomes a number: broken today, works in the oldest copy/s);
      await start(samples.remembered);
      finish();
      await until(async () => await read("verdict") === "It took both.");
      assert.match(await read("notes"), /seen this break before, on \d+ \w+\. The fix from case [0-9a-f]{8} is still in Box/);
    });

    await t.test("the day, the measured answers and the game work before any case runs", async () => {
      await reset();
      const move = hour => tab.evaluate("el('clock').value = " + hour + "; el('clock').dispatchEvent(new Event('input'))");
      const works = () => tab.evaluate("el('desk').dataset.works");
      assert.equal(await works(), "false");
      await move(5);
      assert.match(await read("clock-says"), /Still broken/);
      assert.equal(await works(), "false");
      await move(2);
      assert.match(await read("clock-says"), /works at last/);
      assert.equal(await works(), "true");
      await click("keep-today");
      assert.match(await read("clock-says"), /nothing is missing/);
      assert.equal(await works(), "true");
      await until(async () => await read("try-verdict") === "It took both.");
      assert.match(await read("try-rollback"), /10:00 works too, but you lose/);
      assert.match(await read("try-copies"), /Now.*works.*broken/s);
      await click("try-fix");
      assert.doesNotMatch(await tab.evaluate("el('try-copies').lastElementChild.textContent"), /broken/);
      assert.match(await read("try-verdict"), /Both replies get through/);
      await tab.evaluate("el('try-day').children[1].click()");
      assert.equal(await read("try-verdict"), "It was your change.");
      for (let i = 0; i < 5; i++) await tab.evaluate("document.querySelector('#game .answer').click(); document.querySelector('#game .primary').click()");
      assert.match(await read("game"), /You got 1 of 5\. The AI got 1\./);
      assert.equal(await tab.evaluate("document.querySelectorAll('#score .yes').length"), 30);
      await tab.evaluate("el('case-pick').value = 7; el('case-pick').dispatchEvent(new Event('input'))");
      assert.match(await read("case-story"), /The AI said “either one alone”/);
      await click("try-live");
      assert.ok(await seen("setup"));
      assert.equal(await tab.evaluate("document.querySelector('[name=day]:checked').value + document.querySelector('[name=choice]:checked').value"), "tuesdaynumber");
    });

    await t.test("the suspects, the flight, the menu, the keys, the tour and the picture work", async () => {
      await reset();
      await until(() => tab.evaluate("!!solving.item"));
      const count = await tab.evaluate("newCase(); solving.left.length + 1");
      for (let i = 0; i < count; i++) {
        const right = await tab.evaluate(`(() => {
          for (const at of [0, 1, 2]) if (standing().length > 1) el("tests").children[at].click();
          const left = [...document.querySelectorAll("#suspects button:enabled")];
          left[0].click();
          const truth = solving.item.verdict, named = left[0].textContent;
          document.querySelector("#solve-says .primary").click();
          return left.length === 1 && named === NAMES[truth];
        })()`);
        assert.equal(right, true);
      }
      assert.match(await read("solve-tally"), new RegExp("^" + count + " of " + count + " proven"));
      // The glass has to line up with the words on it, also beside a scrollbar.
      // A slow computer draws fewer pixels, but the picture still covers the whole page.
      assert.ok(await tab.evaluate("!stage.ready || Math.abs(el('stage').clientWidth - document.documentElement.clientWidth) < 1"));
      assert.ok(await tab.evaluate("!stage.ready || (share => share > .45 && share < 1.01)(el('stage').width / devicePixelRatio / document.documentElement.clientWidth)"));
      await tab.evaluate("scrollTo({top: flyTo(0.3), behavior: 'instant'})");
      await until(async () => await read("fly-hour") === "13:15");
      assert.equal(await tab.evaluate("document.querySelectorAll('#fly-list .lost').length"), 3);
      await tab.evaluate("scrollTo({top: 0, behavior: 'instant'}); follow()");
      const key = name => tab.evaluate("document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '" + name + "', bubbles: true}))");
      await key("ArrowLeft");
      assert.match(await read("clock-says"), /^15:40/);
      await key("m");
      assert.equal(await tab.evaluate("el('menu').open && el('chapters').children.length"), 10);
      await tab.evaluate("el('chapters').children[5].click()");
      assert.equal(await tab.evaluate("el('menu').open"), false);
      await until(async () => await read("where") === "Results");
      // The title goes all the way back to the top, however far down the page is.
      await tab.evaluate("touring.run++; scrollTo({top: document.documentElement.scrollHeight, behavior: 'instant'})");
      assert.ok(await tab.evaluate("scrollY > innerHeight * 3"));
      await tab.evaluate("el('home').click()");
      await until(async () => await tab.evaluate("scrollY === 0 && !el('home').classList.contains('back')"));
      // Every name in the bar opens its own part, and the bar never covers its heading.
      for (const [index, id] of ["try", "how", "results", "check"].entries()) {
        if (!await tab.evaluate("el('rail').offsetWidth > 0")) break;
        await tab.evaluate("el('rail').querySelectorAll('a')[" + (index + 1) + "].click()");
        await until(async () => await tab.evaluate("el('rail').querySelector('[aria-current]')?.dataset.id === '" + id + "' && Math.abs(el('" + id + "').getBoundingClientRect().top) < 2"));
        assert.ok(await tab.evaluate("el('" + id + "').querySelector('h2').getBoundingClientRect().top >= document.querySelector('.bar').getBoundingClientRect().bottom"));
      }
      assert.ok(await tab.evaluate("['home', 'sound', 'menu-open'].every(id => (box => box.left >= 0 && box.right <= innerWidth && box.height >= 44)(el(id).getBoundingClientRect()))"));
      await key("t");
      assert.ok(await seen("tour"));
      await key("Escape");
      assert.equal(await seen("tour"), false);
      // Pointing at a second on the tour's button starts the tour from that part.
      await key("m");
      assert.match(await tab.evaluate(`(() => {
        const button = document.querySelector("#menu [data-tour]"), box = button.querySelector(".ticks").getBoundingClientRect();
        button.dispatchEvent(new PointerEvent("pointermove", {pointerType: "mouse", clientX: box.left + box.width * .8, clientY: box.top + 9}));
        const says = button.querySelector("small").textContent;
        button.click();
        return says + " / " + el("tour-says").textContent;
      })()`), /^0:\d\d The results \/ Reading the changes/);
      await key("Escape");
      assert.equal(await seen("tour"), false);
      assert.equal(await tab.evaluate("document.querySelectorAll('input[type=range]').length === document.querySelectorAll('.string path[d]').length"), true);
      await click("check-run");
      assert.match(await read("check-says"), /isn't a JSON object or list yet/);
      await click("check-sample");
      assert.equal(await read("check-says"), "3 changes could break your app.");
      assert.match(await read("check-list"), /customer\.name is gone\. customer\.full_name has the same value/);
      const adapted = await tab.evaluate(`JSON.stringify([0, 1].map(at => {
        const lines = writeAdapter(checking.found, "javascript");
        return [lines, SAMPLE[at]];
      }))`);
      for (const [code, reply] of JSON.parse(adapted)) {
        const fixed = Function(code + "; return adapt;")()(reply);
        assert.deepEqual([fixed.order, fixed.customer.name, fixed.items[0].price], [1042, "Asha", 41.6]);
      }
      const python = spawnSync(process.env.IWY_PYTHON || "python", ["-c", "import json,sys\ncode,replies=json.load(sys.stdin)\nscope={}\nexec(code,scope)\nprint(json.dumps([scope['adapt'](r) for r in replies]))"],
        {input: await tab.evaluate("JSON.stringify([writeAdapter(checking.found, 'python'), SAMPLE])"), encoding: "utf8"});
      assert.equal(python.status, 0, python.stderr);
      for (const fixed of JSON.parse(python.stdout)) assert.deepEqual([fixed.order, fixed.customer.name, fixed.items[0].price], [1042, "Asha", 41.6]);
      const shape = (old, now) => tab.evaluate("compareReplies(" + JSON.stringify(old) + ", " + JSON.stringify(now) + ").map(item => item.kind + (item.risk ? '!' : '')).join()");
      assert.equal(await shape({a: 1}, {a: 2}), "value");
      assert.equal(await shape({a: 1, b: null}, {a: null, c: 3}), "gone!,new,type!");
      assert.equal(await shape([{a: 1}], []), "note");
      await tab.evaluate("HTMLAnchorElement.prototype.click = function () { window.saved = this.download; }; document.querySelector('[data-picture=try]').click()");
      await until(async () => await tab.evaluate("window.saved") === "it-worked-yesterday.png");
      await click("save-results");
      assert.equal(await tab.evaluate("window.saved"), "it-worked-yesterday-results.csv");
      await tab.evaluate("nextSuspects(7)");
      assert.equal(await tab.evaluate("solving.item.id"), await tab.evaluate("measured.cases[6].id"));
    });

    await t.test("a guess, the rollback cost, the report and the slider follow the case", async () => {
      await start();
      current.stage = "first";
      await until(() => seen("predict"));
      await tab.evaluate("document.querySelectorAll('#predict .answer')[2].click()");
      finish();
      await until(() => seen("rollback"));
      assert.match(await read("your-guess"), /You were right/);
      assert.match(await read("rollback"), /Roll back to 10:00.*The library upgrade.*The poster/s);
      const report = await tab.evaluate("reportText(live)");
      assert.match(report, /\| Today's app \| works \| broken \|/);
      assert.match(report, /\| 09:10 \| not needed \| not needed \|/);
      current.recorded = samples.both_together;
      await tab.evaluate("document.querySelector('#answer-recorded').click()");
      await until(() => seen("seek"));
      const move = share => tab.evaluate("el('seek').value = " + share + "; el('seek').dispatchEvent(new Event('input'))");
      await move(1000);
      assert.ok(await seen("answer"));
      await move(0);
      assert.equal(await seen("answer"), false);
      assert.equal(await read("a"), "—");
      current.recorded = samples.gate2;
    });

    await t.test("expired, failed, and cancelled cases offer a next step", async () => {
      for (const [stage, label] of [["expired", "The case expired."], ["failed", "The case stopped."],
        ["cancelled", "The case was cancelled."]]) {
        await start();
        if (stage === "cancelled") {
          await click("cancel-live");
          await until(async () => /Closing the computer/.test(await read("doing")));
        } else current.stage = stage;
        await until(async () => await read("verdict") === label && await seen("again"));
      }
    });

    await t.test("typed validation, budget, readiness, waking, and both test-selection errors", async () => {
      await reset();
      current.waking = true;
      await tab.send("Page.reload");
      await until(async () => /waking/.test(await read("page-status")));
      current.waking = false;
      await until(() => tab.evaluate("!el('begin').disabled"));
      await click("begin");
      assert.deepEqual(await tab.evaluate(`(() => { const pick = id => document.querySelector('[name=choice][value=' + id + ']').click(); pick('unchanged'); el('complaint').value = aheadComplaint; const kept = el('complaint').value === aheadComplaint; pick('number'); const reset = el('complaint').value === catalogue.examples[0]; el('complaint').value = 'My own words'; pick('renamed'); return [kept, reset, el('complaint').value]; })()`), [true, true, 'My own words']);
      await tab.evaluate("document.querySelector('[name=choice][value=typed]').click(); el('typed').value = 'bad'; el('complaint').value = 'invalid test detail';");
      await click("submit");
      await until(async () => /Put quotes/.test(await read("typed-error")));
      await tab.evaluate("document.querySelector('[name=choice][value=number]').click(); el('complaint').value = 'Settle-up stopped';");
      current.budget = true;
      await click("submit");
      await until(async () => /budget/.test(await read("page-status")));
      current.budget = false;
      current.ready = false;
      await click("submit");
      await until(async () => /unavailable/.test(await read("page-status")));
      current.ready = true;
      current.rejected = "model_unavailable";
      await click("submit");
      await until(async () => /couldn't be reached/.test(await read("verdict")));
      await click("again");
      current.rejected = "complaint_unmatched";
      await click("submit");
      await until(async () => /didn't match/.test(await read("verdict")));
      assert.match(await read("verdict-detail"), /Try:/);
    });

    await t.test("Gate 2 finish and timed Gate 3 replay remain explicitly recorded", async () => {
      await reset();
      const watch = () => tab.evaluate("document.querySelector('#start [data-recorded]').click()");
      await watch();
      await until(() => seen("answer"));
      assert.match(await read("recorded-controls"), /Recorded real run.*99/s);
      assert.equal(await seen("film-area"), true);
      assert.match(await read("today-6"), /broken/);
      assert.equal(await seen("notebook"), false);
      assert.equal(await seen("pause"), false);
      await click("back-live");
      current.recorded = samples.both_together;
      await watch();
      await until(() => seen("speed-eight"));
      // Each named moment jumps to its own place in the recording and says what happened there.
      await click("pause");
      await tab.evaluate("[...el('chapter-marks').querySelectorAll('button')].find(item => /Finds the cause/.test(item.textContent)).click()");
      assert.match(await read("callout"), /It took both\..*The AI had no say/s);
      assert.match(await tab.evaluate("document.querySelector('#chapter-marks .now').textContent"), /Finds the cause/);
      await click("pause");
      await click("speed-eight");
      await until(() => seen("answer"), 16000);
      assert.match(await read("recorded-controls"), /Recorded real run/);
      assert.equal(await read("e"), "✓ works");
      // The four moments near the top play real parts of the saved cases.
      await tab.evaluate("fillBest([replay.saved]); el('back-live').click(); follow()");
      assert.equal(await seen("best"), true);
      assert.deepEqual(await tab.evaluate("[...el('best-words').children].filter(item => !item.hidden).map(item => item.firstChild.textContent)"), ["Finds it", "Fixes it"]);
      await tab.evaluate("scrollTo({top: el('best').offsetTop, behavior: 'instant'}); follow(); el('best-words').children[0].click()");
      await until(async () => await read("best-title") === "It took both.", 15000);
      await click("best-open");
      assert.equal(await tab.evaluate("screen + mode"), "investigaterecorded");
    });

    await t.test("360px does not scroll the page sideways and shows every copy without scrolling", async () => {
      await click("back-live");
      await tab.send("Emulation.setDeviceMetricsOverride", {width: 360, height: 800, deviceScaleFactor: 1, mobile: true});
      await start();
      await until(() => seen("film-scroll"));
      assert.ok(await tab.evaluate("document.documentElement.scrollWidth <= innerWidth"));
      assert.equal(await tab.evaluate(`(() => { const jump = newJourney({day: 'monday'}); ['FREEZING', 'PROVING', 'CLOSED'].forEach((state, seq) => consume(jump, {type: 'state', seq: seq + 1, state, message: ''})); return jump.stage; })()`), 5);
      assert.ok(await tab.evaluate("[...el('film').querySelectorAll('th, td')].every(cell => { const box = cell.getBoundingClientRect(); return box.width > 40 && box.left >= 0 && box.right <= innerWidth; })"));
      assert.equal(await tab.evaluate("el('film-scroll').tabIndex"), 0);
      await tab.evaluate("el('film-scroll').focus()");
      await tab.send("Input.dispatchKeyEvent", {type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9});
      await tab.send("Input.dispatchKeyEvent", {type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9});
      assert.ok(await tab.evaluate("document.activeElement !== el('film-scroll')"));
    });
  } finally {
    await tab?.close();
    http.closeAllConnections();
    http.close();
    await sleep(1000);
    try { rmSync(directory, {recursive: true, force: true, maxRetries: 5, retryDelay: 300}); }
    catch (error) { if (error.code !== "EBUSY" && error.code !== "EPERM") throw error; }
  }
});

const interpreter = [process.env.IWY_PYTHON, join(root, "..", ".venv-gate2", "Scripts", "python.exe"),
  join(root, "..", ".venv-gate2", "bin", "python")].find(path => path && existsSync(path));

test("static backup replays and opens proof at both widths from its own subfolder",
  {skip: !exe || !interpreter, timeout: 80000}, async () => {
    const evidence = join(root, "..", ".gate3-evidence");
    mkdirSync(evidence, {recursive: true});
    const directory = mkdtempSync(join(evidence, "iwy-static-"));
    const publish = join(directory, "publish");
    // Re-envelope real local measurements only for the browser's isolated export fixture.
    const paths = ["both_together", "your_change"].map(name => {
      const path = join(directory, name + ".json");
      writeFileSync(path, JSON.stringify({...samples[name], source: "Gate 3 live"}));
      return path;
    });
    const build = spawnSync(interpreter, ["-m", "gate3.static", "--out", publish,
      ...paths.flatMap(path => ["--recording", path]), "--live-url", "https://example.com/live/"],
    {cwd: join(root, ".."), encoding: "utf8", windowsHide: true});
    assert.equal(build.status, 0, build.stderr);
    const assets = {"/project/": ["index.html", "text/html"], "/project/app.css": ["app.css", "text/css"],
      "/project/app.js": ["app.js", "application/javascript"], "/project/icon.svg": ["icon.svg", "image/svg+xml"],
      "/project/day.js": ["day.js", "application/javascript"], "/project/type.woff2": ["type.woff2", "font/woff2"],
      "/project/stage.js": ["stage.js", "application/javascript"], "/project/fix.js": ["fix.js", "application/javascript"], "/project/moments.js": ["moments.js", "application/javascript"], "/project/api/measured.json": ["api/measured.json", "application/json"],
      "/project/api/days.json": ["api/days.json", "application/json"],
      "/project/api/recorded.json": ["api/recorded.json", "application/json"]};
    const http = createServer((request, response) => {
      const match = assets[request.url];
      if (!match) {
        response.writeHead(404);
        response.end();
        return;
      }
      response.writeHead(200, {"Content-Type": match[1] + "; charset=utf-8"});
      response.end(readFileSync(join(publish, match[0])));
    });
    await new Promise(resolve => http.listen(0, "127.0.0.1", resolve));
    let tab;
    try {
      const url = "http://127.0.0.1:" + http.address().port + "/project/";
      const profile = join(directory, "browser");
      mkdirSync(profile);
      tab = await browser(profile);
      await tab.send("Network.enable");
      for (const width of [1280, 360]) {
        await tab.send("Emulation.setDeviceMetricsOverride", {width, height: 850, deviceScaleFactor: 1, mobile: width === 360});
        const navigation = await tab.send("Page.navigate", {url});
        assert.equal(navigation.errorText, undefined);
        await until(() => tab.evaluate("!!document.querySelector('html[data-mode=recorded] #begin:not(:disabled)')"));
        assert.ok(await tab.evaluate("!el('begin').getClientRects().length && document.body.innerText.includes('Recorded real run')"));
        assert.ok(await tab.evaluate("document.querySelector('a[href=\"https://example.com/live/\"]').textContent === 'Try the live version'"));
        await tab.evaluate("document.querySelector('#start [data-recorded]').click()");
        await until(() => tab.evaluate("el('recording-picker').open"));
        assert.match(await tab.evaluate("el('recording-options').textContent"), /Monday · It took both\..*Tuesday · It was your change\./s);
        await tab.evaluate("el('recording-options').querySelector('button').click(); el('speed-eight').click()");
        await until(() => tab.evaluate("!el('answer').hidden && el('fixed-row').classList.contains('verified')"), 18000);
        assert.ok(await tab.evaluate("document.documentElement.scrollWidth <= innerWidth"));
        await tab.evaluate("el('show-proof').click()");
        assert.ok(await tab.evaluate("el('proof-drawer').open && el('proof-body').textContent.includes('Seven checks')"));
      }
      assert.ok(tab.requests.length > 0 && tab.requests.every(request => request.startsWith(url)), tab.requests.join("\n"));
    } finally {
      await tab?.close();
      http.closeAllConnections();
      http.close();
      await sleep(800);
      try { rmSync(directory, {recursive: true, force: true, maxRetries: 5, retryDelay: 300}); }
      catch (error) { if (error.code !== "EBUSY" && error.code !== "EPERM") throw error; }
    }
  });
