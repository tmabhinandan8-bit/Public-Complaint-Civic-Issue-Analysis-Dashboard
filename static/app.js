let appConfig = {
  supabase_url: "",
  supabase_publishable_key: "",
  supabase_auth_enabled: false,
  database_backend: "sqlite",
};
let supabaseClient = null;
let authMode = "login";
let accessToken = localStorage.getItem("access_token") || "";
let currentUser = null;
let cachedComplaints = [];
let viewMode = "cards"; // "cards" | "table"
let showHotspots = false;
let leafletMap = null;
let leafletMarkers = null;
let leafletHotspots = null;
let charts = { trends: null, categories: null, departments: null, priorities: null };

const els = {
  sidebar: document.getElementById("sidebar"),
  mobileMenuBtn: document.getElementById("mobile-menu-btn"),
  mobileCloseBtn: document.getElementById("mobile-close-btn"),
  connectionBadge: document.getElementById("connection-badge"),
  connPillSide: document.getElementById("conn-pill-side"),
  themeToggleBtn: document.getElementById("theme-toggle-btn"),
  authThemeBtn: document.getElementById("auth-theme-btn"),
  pageTitle: document.getElementById("page-title"),
  notifBtn: document.getElementById("notif-btn"),
  notifCount: document.getElementById("notif-count"),
  notifDropdown: document.getElementById("notif-dropdown"),
  notifList: document.getElementById("notif-list"),
  notifReadAll: document.getElementById("notif-read-all"),
  userName: document.getElementById("user-name"),
  userRole: document.getElementById("user-role"),
  logoutBtn: document.getElementById("logout-btn"),
  authView: document.getElementById("auth-view"),
  dashboardView: document.getElementById("dashboard-view"),
  tabLogin: document.getElementById("tab-login"),
  tabSignup: document.getElementById("tab-signup"),
  authForm: document.getElementById("auth-form"),
  fullNameGroup: document.getElementById("full-name-group"),
  fullName: document.getElementById("full-name"),
  email: document.getElementById("email"),
  password: document.getElementById("password"),
  authMessage: document.getElementById("auth-message"),
  authSubmitBtn: document.getElementById("auth-submit-btn"),
  demoCitizenBtn: document.getElementById("demo-citizen-btn"),
  demoOfficerBtn: document.getElementById("demo-officer-btn"),
  demoAdminBtn: document.getElementById("demo-admin-btn"),
  authModeHint: document.getElementById("auth-mode-hint"),
  navFeed: document.getElementById("nav-feed"),
  navMap: document.getElementById("nav-map"),
  navAnalytics: document.getElementById("nav-analytics"),
  navAdmin: document.getElementById("nav-admin"),
  sectionFeed: document.getElementById("section-feed"),
  sectionMap: document.getElementById("section-map"),
  sectionAnalytics: document.getElementById("section-analytics"),
  sectionAdmin: document.getElementById("section-admin"),
  complaintForm: document.getElementById("complaint-form"),
  dropzone: document.getElementById("dropzone"),
  dropzoneLabel: document.getElementById("dropzone-label"),
  imageInput: document.getElementById("c-image"),
  imagePreview: document.getElementById("c-image-preview"),
  geoBtn: document.getElementById("geo-btn"),
  checkDupBtn: document.getElementById("check-dup-btn"),
  dupResults: document.getElementById("dup-results"),
  complaintsList: document.getElementById("complaints-list"),
  viewCardsBtn: document.getElementById("view-cards-btn"),
  viewTableBtn: document.getElementById("view-table-btn"),
  refreshBtn: document.getElementById("refresh-btn"),
  mapPriorityFilter: document.getElementById("map-priority-filter"),
  mapHeatmapBtn: document.getElementById("map-heatmap-btn"),
  refreshMapBtn: document.getElementById("refresh-map-btn"),
  fSearch: document.getElementById("f-search"),
  fStatus: document.getElementById("f-status"),
  fCategory: document.getElementById("f-category"),
  fPriority: document.getElementById("f-priority"),
  fSort: document.getElementById("f-sort"),
  statTotal: document.getElementById("stat-total"),
  statOpen: document.getElementById("stat-open"),
  statResolved: document.getElementById("stat-resolved"),
  statRate: document.getElementById("stat-rate"),
  statAvgHours: document.getElementById("stat-avg-hours"),
  anGranularity: document.getElementById("an-granularity"),
  anCategory: document.getElementById("an-category"),
  anStart: document.getElementById("an-start"),
  anEnd: document.getElementById("an-end"),
  refreshAnalyticsBtn: document.getElementById("refresh-analytics-btn"),
  printReportBtn: document.getElementById("print-report-btn"),
  exportCsvBtn: document.getElementById("export-csv-btn"),
  anSla: document.getElementById("an-sla"),
  anRating: document.getElementById("an-rating"),
  anBreaches: document.getElementById("an-breaches"),
  anForecast: document.getElementById("an-forecast"),
  topicsList: document.getElementById("topics-list"),
  wardTableWrap: document.getElementById("ward-table-wrap"),
  breachesList: document.getElementById("breaches-list"),
  deptForm: document.getElementById("dept-form"),
  deptName: document.getElementById("dept-name"),
  deptList: document.getElementById("dept-list"),
  usersList: document.getElementById("users-list"),
  refreshUsersBtn: document.getElementById("refresh-users-btn"),
  detailModal: document.getElementById("detail-modal"),
  modalTitle: document.getElementById("modal-title"),
  modalBody: document.getElementById("modal-body"),
  modalClose: document.getElementById("modal-close"),
  cmdOpenBtn: document.getElementById("cmd-open-btn"),
  cmdModal: document.getElementById("cmd-modal"),
  cmdInput: document.getElementById("cmd-input"),
  cmdResults: document.getElementById("cmd-results"),
  lightboxModal: document.getElementById("lightbox-modal"),
  lightboxImg: document.getElementById("lightbox-img"),
  toastContainer: document.getElementById("toast-container"),
};

function notifyToast(message, type = "info") {
  const div = document.createElement("div");
  div.className = `toast toast-${type}`;
  div.textContent = message;
  els.toastContainer.appendChild(div);
  setTimeout(() => div.remove(), 3500);
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("theme", theme);
  const label = theme === "dark" ? "Light Mode" : "Dark Mode";
  els.themeToggleBtn.textContent = label;
  els.authThemeBtn.textContent = label;
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(cur === "dark" ? "light" : "dark");
}

function showAlert(el, message, type = "error") {
  el.textContent = message;
  el.className = `alert alert-${type}`;
}

function hideAlert(el) {
  el.textContent = "";
  el.className = "alert hidden";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function slaBadgeHtml(c) {
  if (c.status === "resolved" || c.status === "closed") {
    return '<span class="badge badge-ok">Resolved</span>';
  }
  if (!c.sla_due_at) return "";
  const diffHrs = Math.round((new Date(c.sla_due_at) - Date.now()) / 36e5);
  if (diffHrs < 0) {
    return `<span class="badge badge-danger">Overdue ${Math.abs(diffHrs)}h</span>`;
  }
  return `<span class="badge badge-warn">SLA ${diffHrs}h left</span>`;
}

function openLightbox(src) {
  els.lightboxImg.src = src;
  els.lightboxModal.classList.remove("hidden");
}

function setAuthMode(mode) {
  authMode = mode;
  const isSignup = mode === "signup";
  els.tabLogin.classList.toggle("active", !isSignup);
  els.tabSignup.classList.toggle("active", isSignup);
  els.fullNameGroup.classList.toggle("hidden", !isSignup);
  els.fullName.required = isSignup;
  els.authSubmitBtn.textContent = isSignup ? "Create Account" : "Sign In";
  hideAlert(els.authMessage);
}

async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  const resp = await fetch(path, { ...options, headers });
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    throw new Error(data?.detail || `Request failed (${resp.status})`);
  }
  return data;
}

async function initConfig() {
  try {
    appConfig = await apiFetch("/api/config");
  } catch {
    els.connectionBadge.textContent = "Backend unreachable";
    els.connectionBadge.className = "badge badge-warn";
    return;
  }

  if (appConfig.supabase_auth_enabled && window.supabase) {
    supabaseClient = window.supabase.createClient(
      appConfig.supabase_url,
      appConfig.supabase_publishable_key
    );
    const { data } = await supabaseClient.auth.getSession();
    if (data?.session?.access_token) {
      accessToken = data.session.access_token;
      localStorage.setItem("access_token", accessToken);
    }
    supabaseClient.auth.onAuthStateChange((_event, session) => {
      accessToken = session?.access_token || "";
      if (accessToken) localStorage.setItem("access_token", accessToken);
      else localStorage.removeItem("access_token");
    });
    const label = `Supabase Auth • ${appConfig.database_backend}`;
    els.connectionBadge.textContent = label;
    els.connectionBadge.className = "badge badge-ok";
    els.connPillSide.textContent = label;
    els.connPillSide.className = "badge badge-ok";
    els.authModeHint.textContent = "Authentication powered by Supabase.";
  } else {
    const label = `Local Auth • ${appConfig.database_backend}`;
    els.connectionBadge.textContent = label;
    els.connectionBadge.className = "badge badge-warn";
    els.connPillSide.textContent = label;
    els.connPillSide.className = "badge badge-warn";
    els.authModeHint.textContent =
      "Set SUPABASE_URL in .env to enable Supabase Auth; using local backend auth for now.";
  }
}

const NAV_TITLES = {
  feed: "Feed & Report",
  map: "Geospatial Issue Map",
  analytics: "Data Analysis & Visualization (DAV)",
  admin: "Admin Management",
};

function switchNav(section) {
  els.sidebar.classList.remove("open");
  els.navFeed.classList.toggle("active", section === "feed");
  els.navMap.classList.toggle("active", section === "map");
  els.navAnalytics.classList.toggle("active", section === "analytics");
  els.navAdmin.classList.toggle("active", section === "admin");

  els.sectionFeed.classList.toggle("hidden", section !== "feed");
  els.sectionMap.classList.toggle("hidden", section !== "map");
  els.sectionAnalytics.classList.toggle("hidden", section !== "analytics");
  els.sectionAdmin.classList.toggle("hidden", section !== "admin");

  els.pageTitle.textContent = NAV_TITLES[section] || "CivicPulse";

  if (section === "map") renderMap();
  if (section === "analytics") loadAnalytics();
  if (section === "admin") loadAdminPanel();
}

async function loadCurrentUser() {
  if (!accessToken) {
    showAuthView();
    return;
  }
  try {
    currentUser = await apiFetch("/api/auth/me");
    els.userName.textContent = currentUser.full_name;
    els.userRole.textContent = currentUser.role;

    const isStaff = currentUser.role === "officer" || currentUser.role === "admin";
    const isAdmin = currentUser.role === "admin";
    els.navAnalytics.classList.toggle("hidden", !isStaff);
    els.navAdmin.classList.toggle("hidden", !isAdmin);

    showDashboardView();
    switchNav("feed");
    await Promise.all([loadSummary(), loadComplaints(), loadNotifications()]);
  } catch {
    accessToken = "";
    currentUser = null;
    localStorage.removeItem("access_token");
    showAuthView();
  }
}

function showAuthView() {
  els.authView.classList.remove("hidden");
  els.dashboardView.classList.add("hidden");
}

function showDashboardView() {
  els.authView.classList.add("hidden");
  els.dashboardView.classList.remove("hidden");
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  hideAlert(els.authMessage);

  const email = els.email.value.trim();
  const password = els.password.value;
  const fullName = els.fullName.value.trim();

  els.authSubmitBtn.disabled = true;
  try {
    if (supabaseClient) {
      if (authMode === "signup") {
        const { data, error } = await supabaseClient.auth.signUp({
          email,
          password,
          options: { data: { full_name: fullName } },
        });
        if (error) throw error;
        if (!data.session) {
          showAlert(
            els.authMessage,
            "Account created! Check your email to confirm, then sign in.",
            "success"
          );
          setAuthMode("login");
          return;
        }
        accessToken = data.session.access_token;
      } else {
        const { data, error } = await supabaseClient.auth.signInWithPassword({ email, password });
        if (error) throw error;
        accessToken = data.session.access_token;
      }
      localStorage.setItem("access_token", accessToken);
      await loadCurrentUser();
    } else {
      if (authMode === "signup") {
        await apiFetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ full_name: fullName, email, password }),
        });
      }
      const tokenResp = await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      accessToken = tokenResp.access_token;
      localStorage.setItem("access_token", accessToken);
      await loadCurrentUser();
    }
    notifyToast(`Welcome back, ${currentUser?.full_name || "User"}!`, "success");
  } catch (err) {
    showAlert(els.authMessage, err.message || "Authentication failed");
  } finally {
    els.authSubmitBtn.disabled = false;
  }
}

async function handleLogout() {
  if (supabaseClient) await supabaseClient.auth.signOut();
  accessToken = "";
  currentUser = null;
  localStorage.removeItem("access_token");
  showAuthView();
}

async function loadSummary() {
  try {
    const s = await apiFetch("/api/public/summary");
    els.statTotal.textContent = s.total_complaints ?? 0;
    els.statOpen.textContent = s.open_complaints ?? 0;
    els.statResolved.textContent = s.resolved_complaints ?? 0;
    els.statRate.textContent = s.resolution_rate_pct != null ? `${s.resolution_rate_pct}%` : "—";
    els.statAvgHours.textContent = s.avg_resolution_hours != null ? s.avg_resolution_hours : "—";
  } catch {
    // ignore
  }
}

function getFilteredComplaints() {
  const q = els.fSearch.value.trim().toLowerCase();
  const st = els.fStatus.value;
  const cat = els.fCategory.value;
  const pri = els.fPriority.value;
  const sortBy = els.fSort.value;

  const list = cachedComplaints.filter((c) => {
    if (st && c.status !== st) return false;
    if (cat && c.category !== cat) return false;
    if (pri && c.priority !== pri) return false;
    if (q) {
      const hay = `${c.title} ${c.description} ${c.address} ${c.ward || ""} ${c.complaint_code}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (sortBy === "upvotes") list.sort((a, b) => (b.upvote_count || 0) - (a.upvote_count || 0));
  else if (sortBy === "urgency") list.sort((a, b) => (b.urgency_score || 0) - (a.urgency_score || 0));
  else list.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));

  return list;
}

function renderComplaints() {
  const filtered = getFilteredComplaints();
  if (!filtered.length) {
    els.complaintsList.innerHTML = '<p class="empty-state">No complaints match your filters.</p>';
    return;
  }

  if (viewMode === "table") {
    els.complaintsList.innerHTML = `
      <div class="data-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Code</th><th>Title</th><th>Category</th><th>Priority</th><th>Status</th><th>SLA</th><th>Upvotes</th><th></th>
            </tr>
          </thead>
          <tbody>
            ${filtered
              .map(
                (c) => `
              <tr>
                <td><strong>${escapeHtml(c.complaint_code)}</strong></td>
                <td>${escapeHtml(c.title)}</td>
                <td>${escapeHtml(c.category)}</td>
                <td>${escapeHtml(c.priority)}</td>
                <td>${escapeHtml(c.status.replace(/_/g, " "))}</td>
                <td>${slaBadgeHtml(c)}</td>
                <td>${c.upvote_count}</td>
                <td><button class="btn btn-ghost btn-sm detail-btn" data-id="${c.id}" type="button">Open</button></td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  } else {
    els.complaintsList.innerHTML = filtered
      .map(
        (c) => `
        <article class="complaint-item pri-${escapeHtml(c.priority)}">
          <div class="complaint-top">
            <h4 class="complaint-title">${escapeHtml(c.title)}</h4>
            <div class="pill-group">
              ${slaBadgeHtml(c)}
              <span class="pill">${escapeHtml(c.status.replace(/_/g, " "))}</span>
            </div>
          </div>
          <div class="complaint-meta">
            ${escapeHtml(c.complaint_code)} • ${escapeHtml(c.address)}${c.ward ? ` (${escapeHtml(c.ward)})` : ""}
          </div>
          ${c.image_path ? `<img class="card-thumb" src="${escapeHtml(c.image_path)}" alt="${escapeHtml(c.title)}" loading="lazy" />` : ""}
          <p class="complaint-desc">${escapeHtml(c.description)}</p>
          <div class="complaint-footer">
            <div class="pill-group">
              <span class="pill">${escapeHtml(c.category)}</span>
              <span class="pill">${escapeHtml(c.priority)}</span>
              <span class="pill">Urgency ${Math.round(c.urgency_score ?? 0)}</span>
            </div>
            <div class="pill-group">
              <button class="btn btn-ghost btn-sm detail-btn" data-id="${c.id}" type="button">Details</button>
              <button class="btn btn-ghost btn-sm upvote-btn" data-id="${c.id}" type="button">▲ ${c.upvote_count}</button>
            </div>
          </div>
        </article>
      `
      )
      .join("");
  }

  document.querySelectorAll(".upvote-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiFetch(`/api/complaints/${btn.dataset.id}/upvote`, { method: "POST" });
        await loadComplaints();
        notifyToast("Upvote recorded!", "success");
      } catch (err) {
        notifyToast(err.message, "error");
      }
    });
  });

  document.querySelectorAll(".detail-btn").forEach((btn) => {
    btn.addEventListener("click", () => openDetailModal(Number(btn.dataset.id)));
  });

  document.querySelectorAll(".card-thumb").forEach((img) => {
    img.addEventListener("click", () => openLightbox(img.src));
  });
}

async function loadComplaints() {
  try {
    cachedComplaints = await apiFetch("/api/public/complaints?limit=100");
    renderComplaints();
  } catch (err) {
    els.complaintsList.innerHTML = `<p class="empty-state">${escapeHtml(err.message)}</p>`;
  }
}

function renderMap() {
  if (!window.L) return;
  const priFilter = els.mapPriorityFilter.value;
  const points = cachedComplaints.filter(
    (c) => c.latitude != null && c.longitude != null && (!priFilter || c.priority === priFilter)
  );
  const center = points.length ? [points[0].latitude, points[0].longitude] : [28.6139, 77.209];

  if (!leafletMap) {
    leafletMap = L.map("issue-map").setView(center, 13);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(leafletMap);
    leafletMarkers = L.layerGroup().addTo(leafletMap);
    leafletHotspots = L.layerGroup().addTo(leafletMap);
  } else {
    setTimeout(() => leafletMap.invalidateSize(), 100);
  }

  leafletMarkers.clearLayers();
  leafletHotspots.clearLayers();
  const colorMap = { critical: "#dc2626", high: "#ea580c", medium: "#2563eb", low: "#16a34a" };

  points.forEach((c) => {
    const color = colorMap[c.priority] || "#2563eb";
    if (showHotspots) {
      L.circle([c.latitude, c.longitude], {
        radius: 150 + (c.urgency_score || 30) * 3,
        color,
        fillColor: color,
        fillOpacity: 0.18,
        weight: 1,
      }).addTo(leafletHotspots);
    }

    const marker = L.circleMarker([c.latitude, c.longitude], {
      radius: 9,
      color: "#fff",
      weight: 2,
      fillColor: color,
      fillOpacity: 0.92,
    }).addTo(leafletMarkers);

    marker.bindPopup(
      `<strong>${escapeHtml(c.title)}</strong><br>${escapeHtml(c.complaint_code)} • ${escapeHtml(c.status)}<br><button onclick="window.openDetailFromMap(${c.id})" style="margin-top:6px;cursor:pointer;">Open Details</button>`
    );
  });

  if (points.length) {
    leafletMap.fitBounds(
      L.latLngBounds(points.map((p) => [p.latitude, p.longitude])),
      { padding: [30, 30] }
    );
  }
}
window.openDetailFromMap = (id) => openDetailModal(id);

function fillMyLocation() {
  if (!navigator.geolocation) {
    notifyToast("Geolocation is not supported by your browser.", "error");
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      document.getElementById("c-lat").value = pos.coords.latitude.toFixed(6);
      document.getElementById("c-lng").value = pos.coords.longitude.toFixed(6);
      notifyToast("Location filled!", "success");
    },
    () => notifyToast("Could not retrieve your location.", "error")
  );
}

async function checkNearbyDuplicates() {
  hideAlert(els.dupResults);
  const lat = document.getElementById("c-lat").value;
  const lng = document.getElementById("c-lng").value;
  if (!lat || !lng) {
    showAlert(els.dupResults, "Enter Latitude and Longitude to check nearby duplicates.", "warn");
    return;
  }
  const cat = document.getElementById("c-category").value;
  const qs = new URLSearchParams({ latitude: lat, longitude: lng, radius_km: "1.0" });
  if (cat) qs.set("category", cat);
  try {
    const matches = await apiFetch(`/api/complaints/nearby-duplicates?${qs.toString()}`);
    if (!matches.length) {
      showAlert(els.dupResults, "No nearby duplicate complaints found.", "success");
    } else {
      showAlert(
        els.dupResults,
        `Found ${matches.length} nearby issue(s): ${matches.map((m) => m.title).join("; ")}`,
        "warn"
      );
    }
  } catch (err) {
    showAlert(els.dupResults, err.message);
  }
}

function setSelectedPhoto(file) {
  if (!file) {
    els.imagePreview.classList.add("hidden");
    els.dropzoneLabel.classList.remove("hidden");
    return;
  }
  const reader = new FileReader();
  reader.onload = (ev) => {
    els.imagePreview.src = ev.target.result;
    els.imagePreview.classList.remove("hidden");
    els.dropzoneLabel.classList.add("hidden");
  };
  reader.readAsDataURL(file);
}

async function handleComplaintSubmit(e) {
  e.preventDefault();
  const formData = new FormData();
  formData.append("title", document.getElementById("c-title").value.trim());
  formData.append("description", document.getElementById("c-description").value.trim());
  formData.append("address", document.getElementById("c-address").value.trim());
  formData.append("priority", document.getElementById("c-priority").value);

  const category = document.getElementById("c-category").value;
  if (category) formData.append("category", category);

  const ward = document.getElementById("c-ward").value.trim();
  if (ward) formData.append("ward", ward);

  const lat = document.getElementById("c-lat").value;
  if (lat) formData.append("latitude", lat);

  const lng = document.getElementById("c-lng").value;
  if (lng) formData.append("longitude", lng);

  if (els.imageInput.files[0]) {
    formData.append("image", els.imageInput.files[0]);
  }

  try {
    await apiFetch("/api/complaints", { method: "POST", body: formData });
    els.complaintForm.reset();
    setSelectedPhoto(null);
    hideAlert(els.dupResults);
    notifyToast("Complaint submitted successfully!", "success");
    await Promise.all([loadSummary(), loadComplaints(), loadNotifications()]);
  } catch (err) {
    notifyToast(err.message || "Could not submit complaint", "error");
  }
}

async function openDetailModal(complaintId) {
  const c = cachedComplaints.find((x) => x.id === complaintId);
  if (!c) return;
  els.modalTitle.textContent = `${c.complaint_code} — ${c.title}`;
  els.modalBody.innerHTML = "<div class='skeleton-card'></div>";
  els.detailModal.classList.remove("hidden");

  const isStaff = currentUser && (currentUser.role === "officer" || currentUser.role === "admin");
  const isAdmin = currentUser && currentUser.role === "admin";
  const isCitizen = currentUser && currentUser.role === "citizen";
  const isResolved = c.status === "resolved" || c.status === "closed";

  const [history, depts, users] = await Promise.all([
    apiFetch(`/api/complaints/${c.id}/history`).catch(() => []),
    isAdmin ? apiFetch("/api/departments").catch(() => []) : Promise.resolve([]),
    isAdmin ? apiFetch("/api/admin/users").catch(() => []) : Promise.resolve([]),
  ]);

  const officers = users.filter((u) => u.role === "officer" || u.role === "admin");

  els.modalBody.innerHTML = `
    <div class="pill-group">
      ${slaBadgeHtml(c)}
      <span class="pill">${escapeHtml(c.status.replace(/_/g, " "))}</span>
      <span class="pill">${escapeHtml(c.category)}</span>
      <span class="pill">${escapeHtml(c.priority)}</span>
      <span class="pill">Upvotes: ${c.upvote_count}</span>
    </div>
    <p>${escapeHtml(c.description)}</p>
    <p class="complaint-meta"><strong>Location:</strong> ${escapeHtml(c.address)}${c.ward ? ` (${escapeHtml(c.ward)})` : ""}</p>
    ${c.image_path ? `<img class="preview-img modal-zoom" src="${escapeHtml(c.image_path)}" alt="Complaint photo" />` : ""}
    ${c.resolution_image_path ? `<div><strong>Resolution Proof:</strong><br><img class="preview-img modal-zoom" src="${escapeHtml(c.resolution_image_path)}" alt="Resolution proof" /></div>` : ""}

    <div>
      <h3>Status Timeline</h3>
      <div class="stack">
        ${history.length ? history.map((h) => `
          <div class="timeline-item">
            <strong>${escapeHtml(h.status.replace(/_/g, " "))}</strong> — ${escapeHtml(h.remarks || "Updated")}
            <div class="complaint-meta">${new Date(h.created_at).toLocaleString()}</div>
          </div>
        `).join("") : '<p class="empty-state">No timeline entries.</p>'}
      </div>
    </div>

    ${isCitizen && isResolved ? `
      <form id="modal-feedback-form" class="stack">
        <h3>Rate Resolution</h3>
        <div class="field-row">
          <select id="fb-rating">
            <option value="5">5 — Excellent</option>
            <option value="4">4 — Good</option>
            <option value="3">3 — Average</option>
            <option value="2">2 — Poor</option>
            <option value="1">1 — Very Poor</option>
          </select>
          <input id="fb-text" type="text" placeholder="Optional feedback…" />
          <button class="btn btn-primary btn-sm" type="submit">Submit Rating</button>
        </div>
      </form>
    ` : ""}

    ${isStaff ? `
      <form id="modal-status-form" class="stack">
        <h3>Update Status (Staff)</h3>
        <div class="field-row">
          <select id="st-next">
            <option value="under_verification">Under Verification</option>
            <option value="approved">Approved</option>
            <option value="assigned">Assigned</option>
            <option value="in_progress">In Progress</option>
            <option value="resolved">Resolved</option>
            <option value="closed">Closed</option>
            <option value="rejected">Rejected</option>
          </select>
          <input id="st-remarks" type="text" placeholder="Remarks…" />
          <button class="btn btn-primary btn-sm" type="submit">Update</button>
        </div>
      </form>

      <form id="modal-proof-form" class="stack">
        <h3>Upload Resolution Proof (Staff)</h3>
        <div class="field-row">
          <input id="pr-image" type="file" accept="image/png,image/jpeg,image/webp" required />
          <input id="pr-remarks" type="text" placeholder="Resolution notes…" />
          <button class="btn btn-primary btn-sm" type="submit">Upload Proof</button>
        </div>
      </form>
    ` : ""}

    ${isAdmin ? `
      <form id="modal-assign-form" class="stack">
        <h3>Assign Officer &amp; Department (Admin)</h3>
        <div class="field-row">
          <select id="as-officer-id" required>
            ${officers.map((o) => `<option value="${o.id}">${escapeHtml(o.full_name)} (${escapeHtml(o.role)})</option>`).join("")}
          </select>
          <select id="as-dept-id" required>
            ${depts.map((d) => `<option value="${d.id}">${escapeHtml(d.name)}</option>`).join("")}
          </select>
          <button class="btn btn-ghost btn-sm" type="submit">Assign</button>
        </div>
      </form>
    ` : ""}
  `;

  els.modalBody.querySelectorAll(".modal-zoom").forEach((img) => {
    img.addEventListener("click", () => openLightbox(img.src));
  });

  document.getElementById("modal-feedback-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch(`/api/complaints/${c.id}/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          rating: Number(document.getElementById("fb-rating").value),
          feedback: document.getElementById("fb-text").value.trim() || null,
        }),
      });
      notifyToast("Feedback submitted!", "success");
      await loadComplaints();
      openDetailModal(c.id);
    } catch (err) {
      notifyToast(err.message, "error");
    }
  });

  document.getElementById("modal-status-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch(`/api/complaints/${c.id}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: document.getElementById("st-next").value,
          remarks: document.getElementById("st-remarks").value.trim() || null,
        }),
      });
      notifyToast("Status updated!", "success");
      await Promise.all([loadSummary(), loadComplaints()]);
      openDetailModal(c.id);
    } catch (err) {
      notifyToast(err.message, "error");
    }
  });

  document.getElementById("modal-proof-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = document.getElementById("pr-image").files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("image", file);
    const rem = document.getElementById("pr-remarks").value.trim();
    if (rem) fd.append("remarks", rem);
    try {
      await apiFetch(`/api/complaints/${c.id}/resolve-proof`, { method: "POST", body: fd });
      notifyToast("Resolution proof uploaded!", "success");
      await Promise.all([loadSummary(), loadComplaints()]);
      openDetailModal(c.id);
    } catch (err) {
      notifyToast(err.message, "error");
    }
  });

  document.getElementById("modal-assign-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch(`/api/complaints/${c.id}/assign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          officer_id: Number(document.getElementById("as-officer-id").value),
          department_id: Number(document.getElementById("as-dept-id").value),
        }),
      });
      notifyToast("Complaint assigned!", "success");
      await loadComplaints();
      openDetailModal(c.id);
    } catch (err) {
      notifyToast(err.message, "error");
    }
  });
}

async function loadNotifications() {
  try {
    const items = await apiFetch("/api/notifications?limit=15");
    const unread = items.filter((n) => !n.is_read).length;
    els.notifCount.textContent = unread;
    els.notifCount.classList.toggle("hidden", unread === 0);

    if (!items.length) {
      els.notifList.innerHTML = '<p class="empty-state">No notifications.</p>';
      return;
    }
    els.notifList.innerHTML = items
      .map(
        (n) => `
      <div class="notif-item ${n.is_read ? "" : "unread"}">
        <strong>${escapeHtml(n.title)}</strong>
        <div>${escapeHtml(n.message)}</div>
        ${!n.is_read ? `<button class="btn btn-ghost btn-sm mark-read-btn" data-id="${n.id}" type="button" style="margin-top:4px;">Mark read</button>` : ""}
      </div>
    `
      )
      .join("");

    document.querySelectorAll(".mark-read-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiFetch(`/api/notifications/${btn.dataset.id}/read`, { method: "PATCH" });
        await loadNotifications();
      });
    });
  } catch {
    // ignore
  }
}

function buildAnalyticsQuery() {
  const qs = new URLSearchParams();
  if (els.anCategory.value) qs.set("category", els.anCategory.value);
  if (els.anStart.value) qs.set("start_date", `${els.anStart.value}T00:00:00Z`);
  if (els.anEnd.value) qs.set("end_date", `${els.anEnd.value}T23:59:59Z`);
  return qs.toString();
}

async function loadAnalytics() {
  const gran = els.anGranularity.value || "day";
  const filterQs = buildAnalyticsQuery();
  const qSuffix = filterQs ? `?${filterQs}` : "";
  const trendQs = `granularity=${gran}${filterQs ? `&${filterQs}` : ""}`;

  try {
    const [overview, trends, depts, breaches, topics, forecast, geo] = await Promise.all([
      apiFetch(`/api/analytics/overview${qSuffix}`),
      apiFetch(`/api/analytics/trends?${trendQs}`),
      apiFetch("/api/analytics/departments"),
      apiFetch("/api/analytics/sla-breaches"),
      apiFetch("/api/analytics/topics?top_n=12"),
      apiFetch("/api/analytics/forecast?lookback_days=30&horizon_days=7"),
      apiFetch(`/api/analytics/geospatial${qSuffix}`),
    ]);

    els.anSla.textContent = `${overview.sla_compliance_pct ?? 0}%`;
    els.anRating.textContent = overview.avg_rating != null ? `${overview.avg_rating} ★` : "—";
    els.anBreaches.textContent = breaches.length;
    els.anForecast.textContent = forecast.expected_total_next_horizon ?? "—";

    const byCat = overview.by_category || {};
    const byPri = overview.by_priority || {};

    renderChart("trends", document.getElementById("chart-trends"), "line", {
      labels: trends.map((t) => t.period),
      datasets: [
        { label: "Submitted", data: trends.map((t) => t.submitted), borderColor: "#2563eb", tension: 0.25 },
        { label: "Resolved", data: trends.map((t) => t.resolved), borderColor: "#059669", tension: 0.25 },
      ],
    });

    renderChart("categories", document.getElementById("chart-categories"), "doughnut", {
      labels: Object.keys(byCat),
      datasets: [
        {
          data: Object.values(byCat),
          backgroundColor: ["#2563eb", "#059669", "#d97706", "#dc2626", "#7c3aed", "#0891b2", "#6b7280"],
        },
      ],
    });

    renderChart("departments", document.getElementById("chart-departments"), "bar", {
      labels: depts.map((d) => d.department_name),
      datasets: [
        { label: "Total", data: depts.map((d) => d.total_assigned), backgroundColor: "#93c5fd" },
        { label: "Resolved", data: depts.map((d) => d.resolved), backgroundColor: "#2563eb" },
      ],
    });

    renderChart("priorities", document.getElementById("chart-priorities"), "bar", {
      labels: Object.keys(byPri),
      datasets: [
        {
          label: "Complaints",
          data: Object.values(byPri),
          backgroundColor: ["#dc2626", "#ea580c", "#2563eb", "#16a34a"],
        },
      ],
    });

    els.topicsList.innerHTML = topics.length
      ? topics.map((t) => `<span class="pill">${escapeHtml(t.keyword)} (${t.count})</span>`).join("")
      : '<span class="empty-state">No topic keywords yet.</span>';

    const wards = geo.ward_hotspots || [];
    els.wardTableWrap.innerHTML = wards.length
      ? `
        <table class="data-table">
          <thead><tr><th>Ward</th><th>Total</th><th>Open</th><th>Avg Urgency</th></tr></thead>
          <tbody>
            ${wards.map((w) => `<tr><td><strong>${escapeHtml(w.ward)}</strong></td><td>${w.total}</td><td>${w.open}</td><td>${w.avg_urgency}</td></tr>`).join("")}
          </tbody>
        </table>
      `
      : '<p class="empty-state">No ward hotspot data.</p>';

    els.breachesList.innerHTML = breaches.length
      ? breaches
          .slice(0, 6)
          .map(
            (b) => `
          <div class="complaint-item pri-${escapeHtml(b.priority)}">
            <strong>${escapeHtml(b.complaint_code)}</strong> — ${escapeHtml(b.title)}
            <div class="complaint-meta">Overdue by ${b.hours_overdue} hrs • Priority: ${escapeHtml(b.priority)}</div>
          </div>
        `
          )
          .join("")
      : '<p class="empty-state">No open SLA breaches.</p>';
  } catch (err) {
    notifyToast(err.message, "error");
  }
}

function renderChart(key, canvas, type, data) {
  if (!window.Chart || !canvas) return;
  if (charts[key]) charts[key].destroy();
  charts[key] = new window.Chart(canvas, {
    type,
    data,
    options: { responsive: true, plugins: { legend: { position: "bottom" } } },
  });
}

async function exportCsv() {
  try {
    const qs = buildAnalyticsQuery();
    const resp = await fetch(`/api/analytics/export${qs ? `?${qs}` : ""}`, {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!resp.ok) throw new Error("Export failed");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "civic_complaints_export.csv";
    a.click();
    URL.revokeObjectURL(url);
    notifyToast("CSV exported!", "success");
  } catch (err) {
    notifyToast(err.message, "error");
  }
}

async function loadAdminPanel() {
  try {
    const [depts, users] = await Promise.all([
      apiFetch("/api/departments"),
      apiFetch("/api/admin/users"),
    ]);

    els.deptList.innerHTML = depts.length
      ? depts.map((d) => `<div class="complaint-item"><strong>#${d.id}</strong> — ${escapeHtml(d.name)}</div>`).join("")
      : '<p class="empty-state">No departments yet.</p>';

    els.usersList.innerHTML = users
      .map(
        (u) => `
      <div class="complaint-item">
        <div class="complaint-top">
          <div>
            <strong>${escapeHtml(u.full_name)}</strong> (#${u.id})
            <div class="complaint-meta">${escapeHtml(u.email)}</div>
          </div>
          <select class="role-select" data-id="${u.id}" style="width: auto;">
            <option value="citizen" ${u.role === "citizen" ? "selected" : ""}>citizen</option>
            <option value="officer" ${u.role === "officer" ? "selected" : ""}>officer</option>
            <option value="admin" ${u.role === "admin" ? "selected" : ""}>admin</option>
          </select>
        </div>
      </div>
    `
      )
      .join("");

    document.querySelectorAll(".role-select").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await apiFetch(`/api/admin/users/${sel.dataset.id}/role?role=${sel.value}`, {
            method: "POST",
          });
          notifyToast("User role updated!", "success");
        } catch (err) {
          notifyToast(err.message, "error");
          loadAdminPanel();
        }
      });
    });
  } catch (err) {
    notifyToast(err.message, "error");
  }
}

function openCmdPalette() {
  els.cmdModal.classList.remove("hidden");
  els.cmdInput.value = "";
  renderCmdResults("");
  setTimeout(() => els.cmdInput.focus(), 50);
}

function renderCmdResults(query) {
  const q = query.trim().toLowerCase();
  const actions = [
    { label: "Go to Feed & Report", run: () => switchNav("feed") },
    { label: "Go to Geospatial Map", run: () => switchNav("map") },
    { label: "Toggle Dark / Light Theme", run: toggleTheme },
    { label: "Refresh Complaints", run: () => Promise.all([loadSummary(), loadComplaints()]) },
  ];
  if (currentUser && (currentUser.role === "officer" || currentUser.role === "admin")) {
    actions.push({ label: "Go to Analytics (DAV)", run: () => switchNav("analytics") });
  }
  if (currentUser && currentUser.role === "admin") {
    actions.push({ label: "Go to Admin Panel", run: () => switchNav("admin") });
  }

  const matchedActions = actions.filter((a) => !q || a.label.toLowerCase().includes(q));
  const matchedComplaints = cachedComplaints
    .filter((c) => !q || `${c.complaint_code} ${c.title} ${c.address}`.toLowerCase().includes(q))
    .slice(0, 5);

  els.cmdResults.innerHTML = [
    ...matchedActions.map(
      (a, idx) => `<button class="btn btn-ghost btn-sm cmd-action" data-idx="${idx}" type="button" style="text-align:left;">⚡ ${escapeHtml(a.label)}</button>`
    ),
    ...matchedComplaints.map(
      (c) => `<button class="btn btn-ghost btn-sm cmd-comp" data-id="${c.id}" type="button" style="text-align:left;">📌 ${escapeHtml(c.complaint_code)} — ${escapeHtml(c.title)}</button>`
    ),
  ].join("") || '<p class="empty-state">No matches.</p>';

  els.cmdResults.querySelectorAll(".cmd-action").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.cmdModal.classList.add("hidden");
      matchedActions[Number(btn.dataset.idx)].run();
    });
  });
  els.cmdResults.querySelectorAll(".cmd-comp").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.cmdModal.classList.add("hidden");
      openDetailModal(Number(btn.dataset.id));
    });
  });
}

// Event Listeners
els.mobileMenuBtn.addEventListener("click", () => els.sidebar.classList.add("open"));
els.mobileCloseBtn.addEventListener("click", () => els.sidebar.classList.remove("open"));
els.themeToggleBtn.addEventListener("click", toggleTheme);
els.authThemeBtn.addEventListener("click", toggleTheme);
els.tabLogin.addEventListener("click", () => setAuthMode("login"));
els.tabSignup.addEventListener("click", () => setAuthMode("signup"));
els.authForm.addEventListener("submit", handleAuthSubmit);
els.logoutBtn.addEventListener("click", handleLogout);

els.demoCitizenBtn.addEventListener("click", () => {
  setAuthMode("login");
  els.email.value = "citizen@civicpulse.org";
  els.password.value = "Password123!";
});
els.demoOfficerBtn.addEventListener("click", () => {
  setAuthMode("login");
  els.email.value = "officer@civicpulse.org";
  els.password.value = "Password123!";
});
els.demoAdminBtn.addEventListener("click", () => {
  setAuthMode("login");
  els.email.value = "admin@civicpulse.org";
  els.password.value = "Password123!";
});

els.navFeed.addEventListener("click", () => switchNav("feed"));
els.navMap.addEventListener("click", () => switchNav("map"));
els.navAnalytics.addEventListener("click", () => switchNav("analytics"));
els.navAdmin.addEventListener("click", () => switchNav("admin"));

els.viewCardsBtn.addEventListener("click", () => {
  viewMode = "cards";
  els.viewCardsBtn.className = "btn btn-primary btn-sm";
  els.viewTableBtn.className = "btn btn-ghost btn-sm";
  renderComplaints();
});
els.viewTableBtn.addEventListener("click", () => {
  viewMode = "table";
  els.viewTableBtn.className = "btn btn-primary btn-sm";
  els.viewCardsBtn.className = "btn btn-ghost btn-sm";
  renderComplaints();
});

els.dropzone.addEventListener("click", () => els.imageInput.click());
els.dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.dropzone.classList.add("dragover");
});
els.dropzone.addEventListener("dragleave", () => els.dropzone.classList.remove("dragover"));
els.dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.dropzone.classList.remove("dragover");
  if (e.dataTransfer.files[0]) {
    els.imageInput.files = e.dataTransfer.files;
    setSelectedPhoto(e.dataTransfer.files[0]);
  }
});
els.imageInput.addEventListener("change", () => setSelectedPhoto(els.imageInput.files[0]));

els.complaintForm.addEventListener("submit", handleComplaintSubmit);
els.geoBtn.addEventListener("click", fillMyLocation);
els.checkDupBtn.addEventListener("click", checkNearbyDuplicates);
els.refreshBtn.addEventListener("click", () => Promise.all([loadSummary(), loadComplaints()]));
[els.fSearch, els.fStatus, els.fCategory, els.fPriority, els.fSort].forEach((el) =>
  el.addEventListener("input", renderComplaints)
);

els.mapPriorityFilter.addEventListener("change", renderMap);
els.mapHeatmapBtn.addEventListener("click", () => {
  showHotspots = !showHotspots;
  els.mapHeatmapBtn.textContent = `Hotspots: ${showHotspots ? "On" : "Off"}`;
  renderMap();
});
els.refreshMapBtn.addEventListener("click", renderMap);

els.notifBtn.addEventListener("click", () => els.notifDropdown.classList.toggle("hidden"));
els.notifReadAll.addEventListener("click", async () => {
  await apiFetch("/api/notifications/read-all", { method: "POST" });
  await loadNotifications();
});

els.anGranularity.addEventListener("change", loadAnalytics);
els.refreshAnalyticsBtn.addEventListener("click", loadAnalytics);
els.printReportBtn.addEventListener("click", () => window.print());
els.exportCsvBtn.addEventListener("click", exportCsv);

els.deptForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await apiFetch("/api/departments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: els.deptName.value.trim() }),
    });
    els.deptName.value = "";
    notifyToast("Department created!", "success");
    loadAdminPanel();
  } catch (err) {
    notifyToast(err.message, "error");
  }
});
els.refreshUsersBtn.addEventListener("click", loadAdminPanel);

els.modalClose.addEventListener("click", () => els.detailModal.classList.add("hidden"));
els.detailModal.addEventListener("click", (e) => {
  if (e.target === els.detailModal) els.detailModal.classList.add("hidden");
});

els.cmdOpenBtn.addEventListener("click", openCmdPalette);
els.cmdInput.addEventListener("input", () => renderCmdResults(els.cmdInput.value));
els.cmdModal.addEventListener("click", (e) => {
  if (e.target === els.cmdModal) els.cmdModal.classList.add("hidden");
});
els.lightboxModal.addEventListener("click", () => els.lightboxModal.classList.add("hidden"));

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (!els.dashboardView.classList.contains("hidden")) openCmdPalette();
  } else if (e.key === "Escape") {
    els.detailModal.classList.add("hidden");
    els.cmdModal.classList.add("hidden");
    els.lightboxModal.classList.add("hidden");
  }
});

(async function bootstrap() {
  applyTheme(localStorage.getItem("theme") || "light");
  await initConfig();
  await loadCurrentUser();
})();
