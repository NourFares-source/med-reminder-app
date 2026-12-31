const DEFAULT_API = "http://127.0.0.1:8000";
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const state = {
  apiBase: localStorage.getItem("med_api_base") || DEFAULT_API,
  token: localStorage.getItem("med_token") || "",
  user: null,
  medications: [],
  acceptedPatients: [],
};

const el = (id) => document.getElementById(id);

function showToast(msg) {
  const toast = el("toast");
  toast.textContent = msg;
  toast.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toast.classList.add("hidden"), 3500);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set("Authorization", `Bearer ${state.token}`);
  const res = await fetch(`${state.apiBase}${path}`, { ...options, headers });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

async function fetchAuthImageUrl(relativePhotoPath) {
  if (!relativePhotoPath) return null;
  const res = await fetch(`${state.apiBase}/medications/photos/${relativePhotoPath}`, {
    headers: { Authorization: `Bearer ${state.token}` },
  });
  if (!res.ok) return null;
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

function setRoleVisibility() {
  const isPatient = state.user?.role === "patient";
  document.querySelectorAll(".patient-only").forEach((node) => {
    node.classList.toggle("hidden", !isPatient);
  });
  document.querySelectorAll(".supervisor-only").forEach((node) => {
    node.classList.toggle("hidden", isPatient);
  });
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  ["dashboard", "schedule", "supervisors", "calendar", "notifications"].forEach((name) => {
    const target = el(`tab-${name}`);
    if (target) target.classList.toggle("hidden", name !== tabName);
  });
  if (tabName === "dashboard") loadDashboard();
  if (tabName === "schedule") loadMedications();
  if (tabName === "supervisors") loadSupervisors();
  if (tabName === "calendar") loadCalendar();
  if (tabName === "notifications") loadNotifications();
}

function initDates() {
  const now = new Date();
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  el("dashboard-date").value = `${yyyy}-${mm}-${dd}`;
  el("calendar-month").value = `${yyyy}-${mm}`;
}

async function handleAuthSuccess(authData) {
  state.token = authData.access_token;
  state.user = authData.user;
  localStorage.setItem("med_token", state.token);

  el("auth-section").classList.add("hidden");
  el("app-section").classList.remove("hidden");
  el("logout-btn").classList.remove("hidden");
  el("session-info").textContent = `${state.user.full_name} (${state.user.role}) • ${state.user.timezone}`;

  setRoleVisibility();

  if (state.user.role === "supervisor") {
    await refreshSupervisorPatients();
  }
  switchTab("dashboard");
}

async function refreshSupervisorPatients() {
  const links = await apiFetch("/supervisors/requests");
  state.acceptedPatients = links.filter((l) => l.status === "accepted");
  const optionsHtml = state.acceptedPatients.length
    ? state.acceptedPatients
        .map((p) => `<option value="${p.patient_id}">${p.patient_name} (${p.patient_email})</option>`)
        .join("")
    : `<option value="">No accepted patients</option>`;
  el("supervisor-patient-select").innerHTML = optionsHtml;
  el("calendar-patient-select").innerHTML = optionsHtml;
}

async function loadDashboard() {
  const dateVal = el("dashboard-date").value;
  const statsEl = el("dashboard-stats");
  const listEl = el("dashboard-list");

  try {
    let logs = [];
    if (state.user.role === "patient") {
      const data = await apiFetch(`/dashboard/today?date=${encodeURIComponent(dateVal)}`);
      statsEl.innerHTML = `
        <div class="stat-pill">Total: <strong>${data.total}</strong></div>
        <div class="stat-pill">Consumed: <strong>${data.consumed}</strong></div>
        <div class="stat-pill">Pending: <strong>${data.pending}</strong></div>
        <div class="stat-pill">Missed: <strong>${data.missed}</strong></div>
      `;
      logs = data.logs;
    } else {
      const patientId = el("supervisor-patient-select").value;
      if (!patientId) {
        statsEl.innerHTML = "";
        listEl.innerHTML = `<p class="muted">No accepted patient selected.</p>`;
        return;
      }
      logs = await apiFetch(`/supervisors/patients/${patientId}/today?date=${encodeURIComponent(dateVal)}`);
      statsEl.innerHTML = `<div class="stat-pill">Scheduled items: <strong>${logs.length}</strong></div>`;
    }

    if (!logs.length) {
      listEl.innerHTML = `<p class="muted">No medications scheduled for this date.</p>`;
      return;
    }

    listEl.innerHTML = "";
    for (const item of logs) {
      const row = document.createElement("div");
      row.className = "med-item";
      const photoUrl = await fetchAuthImageUrl(item.photo_snapshot);
      const canConsume = state.user.role === "patient" && item.status === "pending";

      row.innerHTML = `
        <div class="row">
          ${photoUrl ? `<img class="med-thumb" src="${photoUrl}" alt="${item.medication_label_snapshot}" />` : ""}
          <div>
            <div><strong>${item.medication_label_snapshot}</strong></div>
            <div class="muted">Time: ${item.scheduled_time.slice(0, 5)} • <span class="badge ${item.status}">${item.status}</span></div>
          </div>
        </div>
        <div>
          ${canConsume ? `<button class="primary consume-btn" data-id="${item.id}" type="button">Mark Consumed</button>` : ""}
        </div>
      `;
      listEl.appendChild(row);
    }

    listEl.querySelectorAll(".consume-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch(`/logs/${btn.dataset.id}/consume`, { method: "POST" });
          showToast("Marked as consumed.");
          loadDashboard();
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  } catch (err) {
    showToast(err.message);
  }
}

function getSelectedDays() {
  return Array.from(document.querySelectorAll("#med-days-group input:checked")).map((cb) => Number(cb.value));
}

function resetMedForm() {
  el("med-edit-id").value = "";
  el("med-form-title").textContent = "Add Medication";
  el("med-label").value = "";
  el("med-time").value = "09:00";
  el("med-photo").value = "";
  document.querySelectorAll("#med-days-group input").forEach((cb) => (cb.checked = false));
  el("med-cancel-edit-btn").classList.add("hidden");
}

async function loadMedications() {
  try {
    const meds = await apiFetch("/medications");
    state.medications = meds;
    const listEl = el("med-list");
    if (!meds.length) {
      listEl.innerHTML = `<p class="muted">No active medications in your permanent schedule.</p>`;
      return;
    }

    listEl.innerHTML = "";
    for (const med of meds) {
      const daysText = (med.days_of_week || []).map((d) => DAY_NAMES[d]).join(", ");
      const photoUrl = await fetchAuthImageUrl(med.photo_path);
      const row = document.createElement("div");
      row.className = "med-item";
      row.innerHTML = `
        <div class="row">
          ${photoUrl ? `<img class="med-thumb" src="${photoUrl}" alt="${med.label}" />` : ""}
          <div>
            <div><strong>${med.label}</strong></div>
            <div class="muted">${daysText} at ${med.time_of_day.slice(0, 5)}</div>
          </div>
        </div>
        <div class="row">
          <button type="button" class="edit-med-btn" data-id="${med.id}">Edit</button>
          <button type="button" class="danger del-med-btn" data-id="${med.id}">Remove</button>
        </div>
      `;
      listEl.appendChild(row);
    }

    listEl.querySelectorAll(".edit-med-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const med = state.medications.find((m) => m.id === Number(btn.dataset.id));
        if (!med) return;
        el("med-edit-id").value = String(med.id);
        el("med-form-title").textContent = `Edit: ${med.label}`;
        el("med-label").value = med.label;
        el("med-time").value = med.time_of_day.slice(0, 5);
        document.querySelectorAll("#med-days-group input").forEach((cb) => {
          cb.checked = (med.days_of_week || []).includes(Number(cb.value));
        });
        el("med-cancel-edit-btn").classList.remove("hidden");
      });
    });

    listEl.querySelectorAll(".del-med-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiFetch(`/medications/${btn.dataset.id}`, { method: "DELETE" });
          showToast("Medication removed from future schedule.");
          loadMedications();
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  } catch (err) {
    showToast(err.message);
  }
}

async function loadSupervisors() {
  try {
    if (state.user.role === "patient") {
      const [available, subscribed] = await Promise.all([
        apiFetch("/supervisors/available"),
        apiFetch("/supervisors/subscribed"),
      ]);

      el("available-supervisors-list").innerHTML = available.length
        ? available
            .map(
              (s) => `
              <div class="med-item">
                <div><strong>${s.full_name}</strong><div class="muted">${s.email}</div></div>
                <button class="primary req-sup-btn" data-id="${s.id}" type="button">Request</button>
              </div>`
            )
            .join("")
        : `<p class="muted">No supervisors registered yet.</p>`;

      el("subscribed-supervisors-list").innerHTML = subscribed.length
        ? subscribed
            .map(
              (link) => `
              <div class="med-item">
                <div>
                  <strong>Supervisor #${link.supervisor_id}</strong>
                  <div><span class="badge ${link.status}">${link.status}</span></div>
                </div>
                <button class="danger rem-sup-btn" data-id="${link.supervisor_id}" type="button">Remove</button>
              </div>`
            )
            .join("")
        : `<p class="muted">No active or pending supervisors.</p>`;

      document.querySelectorAll(".req-sup-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await apiFetch(`/supervisors/${btn.dataset.id}/request`, { method: "POST" });
            showToast("Supervisor request sent.");
            loadSupervisors();
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      document.querySelectorAll(".rem-sup-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await apiFetch(`/supervisors/${btn.dataset.id}`, { method: "DELETE" });
            showToast("Supervisor removed and report access revoked.");
            loadSupervisors();
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    } else {
      const requests = await apiFetch("/supervisors/requests");
      el("supervisor-requests-list").innerHTML = requests.length
        ? requests
            .map(
              (r) => `
              <div class="med-item">
                <div>
                  <strong>${r.patient_name}</strong> <span class="badge ${r.status}">${r.status}</span>
                  <div class="muted">${r.patient_email} • ${r.patient_timezone}</div>
                </div>
                <div class="row">
                  ${r.status === "pending" ? `<button class="primary acc-req-btn" data-id="${r.link_id}" type="button">Accept</button>` : ""}
                  <button class="danger dec-req-btn" data-id="${r.link_id}" type="button">Decline</button>
                </div>
              </div>`
            )
            .join("")
        : `<p class="muted">No patient requests.</p>`;

      document.querySelectorAll(".acc-req-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await apiFetch(`/supervisors/requests/${btn.dataset.id}/accept`, { method: "POST" });
            showToast("Request accepted.");
            await refreshSupervisorPatients();
            loadSupervisors();
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      document.querySelectorAll(".dec-req-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await apiFetch(`/supervisors/requests/${btn.dataset.id}/decline`, { method: "POST" });
            showToast("Request declined.");
            await refreshSupervisorPatients();
            loadSupervisors();
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    }
  } catch (err) {
    showToast(err.message);
  }
}

async function loadCalendar() {
  const monthVal = el("calendar-month").value;
  let query = `/reports/calendar?month=${encodeURIComponent(monthVal)}`;
  if (state.user.role === "supervisor") {
    const patientId = el("calendar-patient-select").value;
    if (!patientId) {
      el("calendar-grid").innerHTML = `<p class="muted">No accepted patient selected.</p>`;
      return;
    }
    query += `&patient_id=${encodeURIComponent(patientId)}`;
  }

  try {
    const data = await apiFetch(query);
    if (!data.days.length) {
      el("calendar-grid").innerHTML = `<p class="muted">No logs or reports for ${monthVal}.</p>`;
      return;
    }

    el("calendar-grid").innerHTML = data.days
      .map((d) => {
        const itemsHtml = (d.summary.items || [])
          .map((i) => `<li>${i.scheduled_time} ${i.label} — <strong>${i.status}</strong></li>`)
          .join("");
        return `
          <div class="card" style="margin: 0;">
            <div class="row" style="justify-content: space-between;">
              <strong>${d.date}</strong>
              <span class="badge ${d.has_report ? "accepted" : "pending"}">${d.has_report ? "Report" : "Live"}</span>
            </div>
            <div class="muted">Consumed: ${d.summary.consumed ?? 0} | Missed: ${d.summary.missed ?? 0}</div>
            <ul style="padding-left: 18px; margin: 8px 0 0;">${itemsHtml}</ul>
          </div>
        `;
      })
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

async function loadNotifications() {
  try {
    const notifs = await apiFetch("/notifications");
    const listEl = el("notifications-list");
    if (!notifs.length) {
      listEl.innerHTML = `<p class="muted">No notifications.</p>`;
      return;
    }
    listEl.innerHTML = notifs
      .map(
        (n) => `
        <div class="med-item">
          <div>
            <strong>${n.type}</strong> ${n.read_at ? `<span class="muted">(read)</span>` : `<span class="badge pending">unread</span>`}
            <div>${n.message}</div>
          </div>
          ${!n.read_at ? `<button class="read-notif-btn" data-id="${n.id}" type="button">Mark Read</button>` : ""}
        </div>`
      )
      .join("");

    listEl.querySelectorAll(".read-notif-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/notifications/${btn.dataset.id}/read`, { method: "POST" });
        loadNotifications();
      });
    });
  } catch (err) {
    showToast(err.message);
  }
}

// Event bindings
el("api-base-input").value = state.apiBase;
el("save-api-btn").addEventListener("click", () => {
  state.apiBase = el("api-base-input").value.trim().replace(/\/+$/, "") || DEFAULT_API;
  localStorage.setItem("med_api_base", state.apiBase);
  showToast(`API set to ${state.apiBase}`);
});

el("logout-btn").addEventListener("click", () => {
  localStorage.removeItem("med_token");
  state.token = "";
  state.user = null;
  el("app-section").classList.add("hidden");
  el("auth-section").classList.remove("hidden");
  el("logout-btn").classList.add("hidden");
  el("session-info").textContent = "Not signed in";
});

el("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const data = await apiFetch("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: el("login-email").value.trim(),
        password: el("login-password").value,
      }),
    });
    await handleAuthSuccess(data);
  } catch (err) {
    showToast(err.message);
  }
});

el("signup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const data = await apiFetch("/auth/signup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        full_name: el("signup-name").value.trim(),
        email: el("signup-email").value.trim(),
        password: el("signup-password").value,
        role: el("signup-role").value,
        timezone: el("signup-tz").value.trim() || "UTC",
      }),
    });
    await handleAuthSuccess(data);
  } catch (err) {
    showToast(err.message);
  }
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

el("refresh-dashboard-btn").addEventListener("click", loadDashboard);
el("supervisor-patient-select").addEventListener("change", loadDashboard);
el("generate-report-btn").addEventListener("click", async () => {
  try {
    const dateVal = el("dashboard-date").value;
    await apiFetch(`/reports/generate?date=${encodeURIComponent(dateVal)}&send_emails=true`, { method: "POST" });
    showToast("Daily report generated.");
    loadDashboard();
  } catch (err) {
    showToast(err.message);
  }
});

el("med-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const days = getSelectedDays();
  if (!days.length) {
    showToast("Select at least one day of the week.");
    return;
  }
  const formData = new FormData();
  formData.append("label", el("med-label").value.trim());
  formData.append("days_of_week", JSON.stringify(days));
  formData.append("time_of_day", el("med-time").value);
  const photoFile = el("med-photo").files[0];
  if (photoFile) formData.append("photo", photoFile);

  const editId = el("med-edit-id").value;
  try {
    if (editId) {
      await apiFetch(`/medications/${editId}`, { method: "PATCH", body: formData });
      showToast("Medication updated.");
    } else {
      await apiFetch("/medications", { method: "POST", body: formData });
      showToast("Medication added.");
    }
    resetMedForm();
    loadMedications();
  } catch (err) {
    showToast(err.message);
  }
});

el("med-cancel-edit-btn").addEventListener("click", resetMedForm);
el("load-calendar-btn").addEventListener("click", loadCalendar);
el("calendar-patient-select").addEventListener("change", loadCalendar);
el("refresh-notifications-btn").addEventListener("click", loadNotifications);

initDates();
if (state.token) {
  apiFetch("/auth/me")
    .then((user) => handleAuthSuccess({ access_token: state.token, user }))
    .catch(() => {
      localStorage.removeItem("med_token");
      state.token = "";
    });
}