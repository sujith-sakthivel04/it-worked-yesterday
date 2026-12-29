"use strict";
const byId = name => document.getElementById(name);
const words = {P: "✓ Works", F: "✕ Broken", "?": "? Unknown"};
const end = new Set(["CLOSED", "FAILED", "CANCELLED", "NOT_SURE", "CANNOT_REPRODUCE"]);
let id, cancelSecret, cursor = 0, timer, generation = 0;

async function request(path, data) {
  const response = await fetch(path, data === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
  });
  const value = await response.json();
  if (!response.ok) throw new Error(value.message || "The request could not be completed.");
  return value;
}

function cells(ids, values) {
  ids.forEach((name, index) => {
    const cell = byId(name);
    cell.textContent = words[values[index]] || "—";
    cell.classList.toggle("verified", (name === "e" || name === "f") && values[index] === "P");
  });
}

function redraw(value) {
  byId("lock").textContent = "Choice lock: " + value.lock_code;
  byId("confirm").disabled = value.state !== "CONFIRMING";
  byId("cancel").disabled = !cancelSecret || end.has(value.state);
  byId("submit").disabled = !end.has(value.state);
  for (const event of value.events || []) {
    if (event.seq <= cursor) continue;
    cursor = event.seq;
    if (event.type === "grid") cells(["a", "b", "c", "d"], event.cells);
    if (event.type === "fixed_grid") cells(["e", "f"], event.cells);
    const line = document.createElement("li");
    line.textContent = event.message || (event.type === "measurement"
      ? "Checkpoint " + event.position + ", " + event.lane + ": " + words[event.result] + " (" + event.seconds + "s)"
      : JSON.stringify(event));
    byId("events").append(line);
  }
  byId("status").textContent = value.message || value.events.at(-1)?.message || value.state;
  if (value.reveal) byId("lock").textContent += " · Revealed: " + JSON.stringify(value.reveal);
}

function showError(error) { byId("status").textContent = error.message; }
const casePath = () => "/api/cases/" + id;

async function poll(current) {
  try {
    const value = await request(casePath() + "?since=" + cursor);
    if (current !== generation) return;
    redraw(value);
    if (end.has(value.state)) {
      const record = await request(casePath() + "/proof");
      if (current === generation) byId("proof").textContent = JSON.stringify(record.proof, null, 2);
      return;
    }
  } catch (error) { showError(error); }
  if (current === generation) timer = setTimeout(() => poll(current), 1000);
}

byId("choice").onchange = () => { byId("typed").disabled = byId("choice").value !== "typed"; };
byId("case-form").onsubmit = async event => {
  event.preventDefault();
  clearTimeout(timer);
  generation++;
  byId("submit").disabled = true;
  byId("events").replaceChildren();
  byId("proof").textContent = "";
  cells(["a", "b", "c", "d", "e", "f"], []);
  cursor = 0;
  try {
    const choice = byId("choice").value;
    const data = {day: byId("day").value, choice, complaint: byId("complaint").value};
    if (choice === "typed") data.typed = byId("typed").value;
    const value = await request("/api/cases", data);
    id = value.id;
    cancelSecret = value.cancel_secret;
    redraw(value);
    if (value.examples) byId("status").textContent += " Examples: " + value.examples.join(" ");
    if (!end.has(value.state)) poll(generation);
  } catch (error) { showError(error); byId("submit").disabled = false; }
};
byId("confirm").onclick = async () => {
  try { redraw(await request(casePath() + "/confirm", {test: "settle_total"})); } catch (error) { showError(error); }
};
byId("cancel").onclick = async () => {
  try { redraw(await request(casePath() + "/cancel", {secret: cancelSecret})); } catch (error) { showError(error); }
};
byId("recorded").onclick = async () => {
  try {
    const value = await request("/api/recorded");
    byId("status").textContent = value.label;
    byId("proof").textContent = JSON.stringify(value.case, null, 2);
    const proof = value.case.proof || value.case;
    cells(["a", "b", "c", "d"], proof.cells || []);
    cells(["e", "f"], proof.fixed_cells || []);
  } catch (error) { showError(error); }
};
