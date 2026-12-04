const state = { selected: null, tab: "instruction.md" };

async function getJSON(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  return response.json();
}

function metricCard(label, value) {
  return `<article class="card"><span>${label}</span><strong>${value}</strong></article>`;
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
  const gates = task.validation && task.validation.gates;
  if (!gates) return "—";
  const passed = gates.filter((g) => g.passed).length;
  return `${passed}/${gates.length}`;
}

function renderTasks(tasks) {
  const body = document.getElementById("task-rows");
  if (!tasks.length) {
    body.innerHTML = `<tr><td colspan="6">No generated tasks yet.</td></tr>`;
    return;
  }
  body.innerHTML = tasks.map((task) => {
    const selected = state.selected && state.selected.repository === task.repository && state.selected.slug === task.slug;
    const zip = task.status === "validated"
      ? `<a href="/api/tasks/${task.repository}/${task.slug}/download">Download zip</a>`
      : "—";
    const klass = task.status === "validated" ? "pass" : task.status.includes("fail") ? "fail" : "pending";
    return `<tr data-repo="${task.repository}" data-slug="${task.slug}" aria-selected="${selected}">
      <td>${task.repository}</td>
      <td>${task.feature.title}</td>
      <td>${task.difficulty}</td>
      <td class="${klass}">${task.status}</td>
      <td>${gateSummary(task)}</td>
      <td>${zip}</td>
    </tr>`;
  }).join("");
  body.querySelectorAll("tr[data-repo]").forEach((row) => {
    row.addEventListener("click", () => {
      const task = tasks.find((item) => item.repository === row.dataset.repo && item.slug === row.dataset.slug);
      state.selected = task;
      renderTasks(tasks);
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
  const file = await getJSON(`/api/tasks/${state.selected.repository}/${state.selected.slug}/files/${state.tab}`).catch((err) => ({ content: err.message }));
  document.getElementById("file-view").textContent = file.content || "";
  const gate = document.getElementById("gate-select").value;
  const log = await getJSON(`/api/logs/${state.selected.repository}/${state.selected.slug}/${gate}`).catch((err) => ({ content: err.message }));
  document.getElementById("log-view").textContent = log.content || "";
}

function renderEvents(events) {
  const list = document.getElementById("events");
  list.innerHTML = events.slice().reverse().slice(0, 40).map((event) => {
    const time = new Date(event.ts * 1000).toLocaleTimeString();
    return `<li><strong>${event.stage}</strong> · ${event.message} <time>${time}</time></li>`;
  }).join("") || "<li>No pipeline events yet.</li>";
}

async function refresh() {
  try {
    const status = await getJSON("/api/status");
    document.getElementById("health").textContent = status.run && status.run.running
      ? `Running ${status.run.repository}`
      : "Backend connected";
    document.getElementById("health").className = "health ok";
    renderMetrics(status);
    renderTasks(status.tasks || []);
    if (status.run && status.run.error) {
      document.getElementById("run-status").textContent = status.run.error;
    }
  } catch (err) {
    document.getElementById("health").textContent = "Backend unavailable";
    document.getElementById("health").className = "health bad";
  }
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
      item.setAttribute("aria-selected", String(item === button));
    });
    loadDetail();
  });
});

document.getElementById("gate-select").addEventListener("change", loadDetail);

refresh();
setInterval(refresh, 4000);
