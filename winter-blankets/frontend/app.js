const $ = (selector) => document.querySelector(selector);

// Deliveries accepted on this phone (id + secret token), so the volunteer can finish them later.
function loadMine() {
  try { return JSON.parse(localStorage.getItem("mine")) || []; } catch { return []; }
}
let mine = loadMine();
function saveMine() {
  try { localStorage.setItem("mine", JSON.stringify(mine)); } catch { /* private window */ }
}

// Everything users type is escaped before it goes into the page.
const esc = (value) => String(value).replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, { method = "GET", body, headers = {} } = {}) {
  const response = await fetch(window.API_BASE + path, {
    method,
    headers: body ? { "content-type": "application/json", ...headers } : headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error || data.message || "Something went wrong");
    error.status = response.status;
    throw error;
  }
  return data;
}

function say(text, isError = false) {
  const box = $("#message");
  box.textContent = text;
  box.className = isError ? "error" : "";
  box.hidden = !text;
  if (text) box.scrollIntoView({ block: "nearest" });
}

const weather = (low) => (low === null ? "night temperature unavailable" : `night low ${low}°C`);

async function showRequests() {
  const rows = (await api("/requests")).filter((r) => r.open > 0);
  $("#open-requests").innerHTML = rows.map((r) => `
    <div class="card">
      <p><b>${esc(r.shelter)}</b>, ${esc(r.city)}</p>
      <p>Needs ${r.open} × ${esc(r.item)}</p>
      <p class="muted">${weather(r.night_low)} · urgency ${r.urgency}</p>
    </div>`).join("") || "<p>No open requests.</p>";
}

async function showVolunteer() {
  const cards = [];
  for (const saved of [...mine]) {
    try {
      const d = await api(`/deliveries/${saved.id}`, { headers: { "x-delivery-token": saved.token } });
      cards.push(`
        <div class="card">
          <p><b>${d.quantity} × ${esc(d.item)}</b> · ${esc(d.status)}</p>
          <p>Pick up: ${esc(d.donor)}, ${esc(d.pickup)}</p>
          <p>Drop: ${esc(d.shelter)}, ${esc(d.drop)}</p>
          ${d.status === "accepted" ? `
            <button data-finish="complete" data-id="${esc(d.id)}">Mark delivered</button>
            <button class="quiet" data-finish="cancel" data-id="${esc(d.id)}">Cancel</button>` : ""}
        </div>`);
    } catch (error) {
      if (error.status !== 404) throw error;
      mine = mine.filter((m) => m.id !== saved.id); // server no longer has it
      saveMine();
    }
  }
  $("#my-deliveries").innerHTML = cards.join("") || "<p>Nothing accepted yet.</p>";

  const matches = await api("/matches");
  $("#matches").innerHTML = matches.map((m) => `
    <div class="card">
      <p><b>${m.quantity} × ${esc(m.item)}</b> in ${esc(m.city)}</p>
      <p>${esc(m.donor)} → ${esc(m.shelter)}</p>
      <p class="muted">${weather(m.night_low)} · urgency ${m.urgency}</p>
      <button data-accept="${esc(JSON.stringify(m))}">Accept delivery</button>
    </div>`).join("") || "<p>No matching donations yet.</p>";
}

function table(title, rows, line) {
  return `<h2>${title} (${rows.length})</h2>` +
    (rows.map((r) => `<div class="card">${line(r)}</div>`).join("") || "<p>None yet.</p>");
}

async function showAdmin() {
  const key = $("#admin-key").value;
  if (!key) return;
  const data = await api("/admin", { headers: { "x-admin-key": key } });
  const stat = (label, value) => `<div class="card"><b>${value}</b>${label}</div>`;
  const t = data.totals;
  $("#dashboard").innerHTML = `
    <div class="stats">
      ${stat("items donated", t.donated)}${stat("items requested", t.requested)}
      ${stat("items delivered", t.delivered)}${stat("still unclaimed need", t.unclaimed_need)}
    </div>` +
    table("Requests", data.requests, (r) => `
      <p><b>${esc(r.shelter)}</b>, ${esc(r.city)}: ${r.quantity} × ${esc(r.item)}</p>
      <p class="muted">${r.delivered} delivered, ${r.open} unclaimed · ${esc(r.phone)}</p>`) +
    table("Donations", data.donations, (d) => `
      <p><b>${esc(d.donor)}</b>, ${esc(d.city)}: ${d.quantity} × ${esc(d.item)}</p>
      <p class="muted">${d.available} unclaimed · ${esc(d.phone)}</p>`) +
    table("Deliveries", data.deliveries, (d) => `
      <p><b>${esc(d.volunteer)}</b>: ${d.quantity} × ${esc(d.item)}, ${esc(d.status)}</p>
      <p class="muted">${esc(d.donor)} → ${esc(d.shelter)}</p>`);
}

const refresh = { shelter: showRequests, volunteer: showVolunteer, admin: showAdmin };
let tab = "donor";

async function open(name) {
  tab = name;
  say("");
  document.querySelectorAll(".workflow-main > section").forEach((s) => { s.hidden = s.id !== name; });
  document.querySelectorAll(".role-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  await refresh[name]?.();
}

const fail = (error) => say(error.message, true);

document.querySelector(".role-tabs").addEventListener("click", (event) => {
  if (event.target.dataset.tab) open(event.target.dataset.tab).catch(fail);
});

$("#year").textContent = new Date().getFullYear();

$("#newsletter-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const status = $("#newsletter-status");
  status.textContent = "Thanks for your interest! Newsletter signup is not connected yet.";
  status.hidden = false;
  event.target.reset();
});

for (const [form, path, done] of [
  ["#donation-form", "/donations", "Donation registered. Thank you!"],
  ["#request-form", "/requests", "Request sent."],
]) {
  $(form).addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.target.querySelector("button");
    button.disabled = true;
    try {
      await api(path, { method: "POST", body: Object.fromEntries(new FormData(event.target)) });
      event.target.reset();
      await refresh[tab]?.();
      say(done);
    } catch (error) {
      fail(error);
    } finally {
      button.disabled = false;
    }
  });
}

$("#admin-form").addEventListener("submit", (event) => {
  event.preventDefault();
  say("");
  showAdmin().catch((error) => { $("#dashboard").innerHTML = ""; fail(error); });
});

$("#volunteer").addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  button.disabled = true;
  let message = "";
  let isError = false;
  try {
    if (button.dataset.accept) {
      const volunteer = $("#volunteer-name").value.trim();
      if (!volunteer) throw new Error("Enter your name first.");
      const match = JSON.parse(button.dataset.accept);
      const delivery = await api("/deliveries", { method: "POST", body: { ...match, volunteer } });
      mine.unshift({ id: delivery.id, token: delivery.token });
      message = "Accepted. Pickup and drop details are under My deliveries.";
    } else {
      const saved = mine.find((m) => m.id === button.dataset.id);
      await api(`/deliveries/${saved.id}/${button.dataset.finish}`,
        { method: "POST", headers: { "x-delivery-token": saved.token } });
      message = button.dataset.finish === "complete" ? "Marked as delivered." : "Delivery cancelled.";
    }
    saveMine();
  } catch (error) {
    message = error.message;
    isError = true;
  }
  await showVolunteer().catch(fail);
  button.disabled = false;
  say(message, isError);
});

api("/items").then((items) => {
  const options = items.map((i) => `<option value="${esc(i)}">${esc(i)}</option>`).join("");
  document.querySelectorAll("select.items").forEach((s) => { s.innerHTML = options; });
}).catch(() => say("Cannot reach the server. Check config.js.", true));
