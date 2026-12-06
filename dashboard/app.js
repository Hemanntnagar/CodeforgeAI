const published = document.body.dataset.mode === "published";
const state = { selected: null, tab: "instruction.md", detailRequest: 0 };

function escapeHTML(value) {
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value).replace(/[&<>"']/g, (character) => entities[character]);
}

async function getJSON(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || response.statusText);
  }
  return response.json();
}

function metricCard(label, value) {
  return `<article class="card"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></article>`;
}

function renderMetrics(status) {
  const repos = status.repositories || {};
  const bits = [
    metricCard("Tasks on disk", status.task_count ?? 0),
    metricCard("Validated", status.validated_count ?? 0),
    metricCard("Harbor spec", status.harbor_version ?? "unknown"),
  ];
  for (const [name, info] of Object.entries(repos)) {
    bits.push(metricCard(`${name} validated`, `${info.validated}/${info.total}`));
  }
  document.getElementById("metrics").innerHTML = bits.join("");
}

function gateSummary(task) {
  const gates = task.validation?.gates?.filter((gate) => !gate.name.includes("-setup-"));
  if (!gates?.length) return "—";
  const passed = gates.filter((g) => g.passed).length;
  return `${passed}/${gates.length}`;
}

function instructionURL(task) {
  return `/instructions/${encodeURIComponent(task.repository)}/${encodeURIComponent(task.slug)}/instruction.md`;
}

function renderTasks(tasks) {
  const body = document.getElementById("task-rows");
  if (!tasks.length) {
    body.innerHTML = `<tr><td colspan="6">No generated tasks yet.</td></tr>`;
    return;
  }
  body.innerHTML = tasks.map((task) => {
    const selected = state.selected && state.selected.repository === task.repository && state.selected.slug === task.slug;
    const download = published
      ? `<a href="${instructionURL(task)}" download>Download instruction</a>`
      : task.status === "validated"
      ? `<a href="/api/tasks/${escapeHTML(task.repository)}/${escapeHTML(task.slug)}/download" download="${escapeHTML(task.slug)}.zip">Download ZIP</a>`
      : "—";
    const klass = task.status === "validated" ? "pass" : task.status.includes("fail") ? "fail" : "pending";
    return `<tr data-repo="${escapeHTML(task.repository)}" data-slug="${escapeHTML(task.slug)}" aria-selected="${selected}">
      <td>${escapeHTML(task.repository)}</td>
      <td><button type="button" data-task>${escapeHTML(task.feature.title)}</button></td>
      <td>${escapeHTML(task.difficulty)}</td>
      <td class="${klass}">${escapeHTML(task.status)}</td>
      <td>${gateSummary(task)}</td>
      <td>${download}</td>
    </tr>`;
  }).join("");
  body.querySelectorAll("tr[data-repo]").forEach((row) => {
    row.querySelector("[data-task]").addEventListener("click", () => {
      const task = tasks.find((item) => item.repository === row.dataset.repo && item.slug === row.dataset.slug);
      state.selected = task;
      body.querySelectorAll("tr[aria-selected]").forEach((item) => {
        item.setAttribute("aria-selected", String(item === row));
      });
      loadDetail();
    });
  });
}

async function loadDetail() {
  const detail = document.getElementById("detail");
  const empty = document.getElementById("detail-empty");
  if (!state.selected) {
    detail.hidden = true;
    empty.hidden = false;
    return;
  }
  empty.hidden = true;
  detail.hidden = false;
  document.getElementById("detail-title").textContent = state.selected.feature.title;
  const gateResults = document.getElementById("gate-results");
  const validation = state.selected.validation;
  const results = (validation.gates || []).filter((gate) => !gate.name.includes("-setup-"))
    .map((gate) => {
      const outcome = `${gate.name}: ${gate.passed ? "passed" : "failed"}`;
      return published ? outcome : `${outcome} (expected ${gate.expected}, observed ${gate.observed})`;
    });
  for (const [name, gate] of Object.entries(validation.harbor || {})) {
    results.push(`${name}: ${gate.passed ? "passed" : "failed"}${gate.reward == null ? "" : ` (reward ${gate.reward})`}`);
  }
  gateResults.replaceChildren(...results.map((result) => {
    const item = document.createElement("li");
    item.textContent = result;
    return item;
  }));
  const request = ++state.detailRequest;
  if (published) {
    const content = await fetch(instructionURL(state.selected)).then((response) => {
      if (!response.ok) throw new Error("Instruction unavailable.");
      return response.text();
    }).catch((error) => error.message);
    if (request === state.detailRequest) {
      document.getElementById("file-view").textContent = content;
    }
    return;
  }
  const file = await getJSON(`/api/tasks/${state.selected.repository}/${state.selected.slug}/files/${state.tab}`).catch((err) => ({ content: err.message }));
  if (request !== state.detailRequest) return;
  document.getElementById("file-view").textContent = file.content || "";
  const gate = document.getElementById("gate-select").value;
  const log = await getJSON(`/api/logs/${state.selected.repository}/${state.selected.slug}/${gate}`).catch((err) => ({ content: err.message }));
  if (request !== state.detailRequest) return;
  const view = document.getElementById("log-view");
  if (view.textContent !== (log.content || "")) view.textContent = log.content || "";
}

function renderEvents(events) {
  const list = document.getElementById("events");
  list.innerHTML = events.slice().reverse().slice(0, 40).map((event) => {
    const time = new Date(event.ts * 1000).toLocaleTimeString();
    return `<li><strong>${escapeHTML(event.stage)}</strong> · ${escapeHTML(event.message)} <time>${time}</time></li>`;
  }).join("") || "<li>No pipeline events yet.</li>";
}

async function refresh() {
  try {
    const status = await getJSON(published ? "/status.json" : "/api/status");
    document.getElementById("health").textContent = published ? "Published results" : status.run && status.run.running
      ? `Running ${status.run.repository}`
      : "Backend connected";
    document.getElementById("health").className = "health ok";
    renderMetrics(status);
    const tasks = status.tasks || [];
    const signature = JSON.stringify(tasks);
    if (signature !== state.taskSignature) {
      renderTasks(tasks);
      state.taskSignature = signature;
    }
    if (published) return;
    const run = status.run || {};
    document.querySelector("#run-form button").disabled = Boolean(run.running);
    document.getElementById("run-status").textContent = run.error ||
      (run.running ? `Running ${run.repository}…` : run.result ? "Validation target reached." : "");
    if (state.selected) {
      state.selected = tasks.find((task) => task.repository === state.selected.repository
        && task.slug === state.selected.slug) || null;
      loadDetail();
    }
  } catch (err) {
    document.getElementById("health").textContent = published ? "Results unavailable" : "Backend unavailable";
    document.getElementById("health").className = "health bad";
  }
  if (published) return;
  try {
    renderEvents(await getJSON("/api/events"));
  } catch {
    /* ignore */
  }
}

document.getElementById("run-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(event.target);
  document.getElementById("run-status").textContent = "Starting…";
  try {
    const result = await getJSON("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        repository: data.get("repository"),
        limit: Number(data.get("limit")),
      }),
    });
    document.getElementById("run-status").textContent = `Started ${result.repository}`;
  } catch (err) {
    document.getElementById("run-status").textContent = err.message;
  }
});

document.querySelectorAll(".tabs button").forEach((button) => {
  button.addEventListener("click", () => {
    state.tab = button.dataset.tab;
    document.querySelectorAll(".tabs button").forEach((item) => {
      item.setAttribute("aria-pressed", String(item === button));
    });
    loadDetail();
  });
});

document.getElementById("gate-select").addEventListener("change", loadDetail);

if (published) {
  document.getElementById("run-section").hidden = true;
  document.getElementById("events-section").hidden = true;
  document.getElementById("logs-section").hidden = true;
  document.getElementById("detail-empty").textContent = "Select a task to view its instruction and validation results.";
  document.querySelector(".tabs").hidden = true;
} else {
  setInterval(refresh, 4000);
}
refresh();
