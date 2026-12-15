"use strict";

/* ============================================================
   RoomSense — frontend application
   Vanilla JS, hash routing, same-origin JSON API.
   ============================================================ */

const $ = (selector, scope = document) => scope.querySelector(selector);
const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));

const state = {
  meta: null,
  goals: [],
  catalog: [],
  recent: null,
  history: null,
  progress: null,
  currentScan: null,
  routeToken: 0,
  historyFilter: "all",
  detectorWarmupStarted: false,
  scan: {
    file: null,
    previewUrl: null,
    goal: "general",
    busy: false,
    stream: null,
    statusTimer: null,
    lastError: "",
  },
};

const FALLBACK_GOALS = [
  {
    id: "walkway",
    label: "Easier to move around",
    short_label: "Walkway",
    description: "Look for possible obstacles in the routes through the room.",
    icon: "route",
  },
  {
    id: "organise",
    label: "More organised",
    short_label: "Organise",
    description: "Group everyday items and reduce visual clutter.",
    icon: "basket",
  },
  {
    id: "study",
    label: "A better study space",
    short_label: "Study",
    description: "Make a work surface calmer and easier to use.",
    icon: "book",
  },
  {
    id: "space",
    label: "Use space better",
    short_label: "Space",
    description: "Rethink furniture placement and storage.",
    icon: "layout",
  },
  {
    id: "general",
    label: "A general refresh",
    short_label: "Refresh",
    description: "A balanced look at the whole room.",
    icon: "sparkles",
  },
];

const TITLES = {
  home: "RoomSense — AI room intelligence & improvement assistant",
  scan: "Scan a room · RoomSense",
  scanning: "Reading the room · RoomSense",
  results: "Room report · RoomSense",
  history: "Scan history · RoomSense",
  progress: "Progress · RoomSense",
  privacy: "Privacy · RoomSense",
};

const SCAN_MESSAGES = [
  "Preparing your photo and removing location metadata…",
  "Detecting supported furniture and objects…",
  "Reviewing placement, visual density and light…",
  "Turning the findings into a short, practical plan…",
];

/* ---------- Small utilities ---------- */

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => {
    switch (character) {
      case "&":
        return "&amp;";
      case "<":
        return "&lt;";
      case ">":
        return "&gt;";
      case '"':
        return "&quot;";
      default:
        return "&#39;";
    }
  });
}

function icon(name, className = "icon") {
  const safeName = String(name || "object").replace(/[^a-z0-9-]/gi, "");
  return `<svg class="${className}" aria-hidden="true" focusable="false"><use href="#i-${safeName}"></use></svg>`;
}

const dateFormatter = new Intl.DateTimeFormat(undefined, {
  day: "numeric",
  month: "short",
  year: "numeric",
});
const timeFormatter = new Intl.DateTimeFormat(undefined, {
  hour: "numeric",
  minute: "2-digit",
});
const relativeFormatter = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

function parseDate(value) {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatDate(value, includeTime = false) {
  const parsed = parseDate(value);
  if (!parsed) return "Unknown date";
  return includeTime
    ? `${dateFormatter.format(parsed)} · ${timeFormatter.format(parsed)}`
    : dateFormatter.format(parsed);
}

function relativeDate(value) {
  const parsed = parseDate(value);
  if (!parsed) return "";
  const seconds = Math.round((parsed.getTime() - Date.now()) / 1000);
  const magnitude = Math.abs(seconds);
  if (magnitude < 60) return "just now";
  const units = [
    [31536000, "year"],
    [2592000, "month"],
    [86400, "day"],
    [3600, "hour"],
    [60, "minute"],
  ];
  for (const [size, unit] of units) {
    if (magnitude >= size) {
      return relativeFormatter.format(Math.round(seconds / size), unit);
    }
  }
  return "just now";
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function pluralise(count, singular, plural) {
  return `${count} ${count === 1 ? singular : plural || `${singular}s`}`;
}

function goalById(id) {
  return state.goals.find((goal) => goal.id === id) || FALLBACK_GOALS.find((goal) => goal.id === id) || null;
}

function categoryMeta(id) {
  const categories = (state.meta && state.meta.recommendation_categories) || [];
  return categories.find((category) => category.id === id) || { id, label: "Suggestion", icon: "sparkles" };
}

function catalogItem(class_name) {
  return state.catalog.find((item) => item.class_name === class_name) || null;
}

function invalidateScanData() {
  state.recent = null;
  state.history = null;
  state.progress = null;
}

/* ---------- API ---------- */

async function api(path, options = {}) {
  const { method = "GET", body } = options;
  const init = { method, headers: { Accept: "application/json" } };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, init);
  } catch (_error) {
    throw new Error(
      "Could not reach the RoomSense server. Check that it is still running and try again."
    );
  }

  let payload = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch (_error) {
      payload = null;
    }
  }

  if (!response.ok) {
    const message =
      payload && payload.error
        ? payload.error
        : `The request failed (${response.status}). Please try again.`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

/* ---------- Feedback: toasts & confirmations ---------- */

function showToast(message, tone = "info") {
  const region = $("#toast-region");
  if (!region) return;
  while (region.children.length >= 3) {
    region.firstElementChild.remove();
  }
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.dataset.tone = tone;
  toast.innerHTML = icon(tone === "error" ? "alert" : "check");
  const copy = document.createElement("span");
  copy.textContent = message;
  toast.append(copy);
  region.append(toast);
  setTimeout(() => {
    if (!toast.isConnected) return;
    toast.classList.add("is-leaving");
    setTimeout(() => toast.remove(), 220);
  }, tone === "error" ? 7000 : 4200);
}

function askConfirmation({ title, message, confirmLabel = "Confirm", danger = false }) {
  const dialog = $("#confirm-dialog");
  if (!dialog || typeof dialog.showModal !== "function") {
    return Promise.resolve(window.confirm(message));
  }
  if (dialog.open) return Promise.resolve(false);

  $("#confirm-title").textContent = title;
  $("#confirm-message").textContent = message;
  const submit = $("#confirm-submit");
  submit.textContent = confirmLabel;
  submit.className = danger ? "btn btn-danger" : "btn btn-primary";
  dialog.returnValue = "";
  document.body.classList.add("is-dialog-open");

  return new Promise((resolve) => {
    const onClose = () => {
      dialog.removeEventListener("close", onClose);
      document.body.classList.remove("is-dialog-open");
      resolve(dialog.returnValue === "confirm");
    };
    dialog.addEventListener("close", onClose);
    dialog.showModal();
  });
}

function setFormError(element, message) {
  if (!element) return;
  element.textContent = message || "";
  element.hidden = !message;
}

/* ---------- Routing ---------- */

function parseRoute() {
  const raw = (window.location.hash || "#/home").replace(/^#\/?/, "");
  const [pathPart, queryPart] = raw.split("?");
  const segments = pathPart.split("/").filter(Boolean);
  let name = segments[0] || "home";
  if (name === "capture") name = "scan";
  return {
    name,
    segments: segments.slice(1),
    query: new URLSearchParams(queryPart || ""),
  };
}

const KNOWN_ROUTES = new Set([
  "home",
  "scan",
  "scanning",
  "results",
  "history",
  "progress",
  "privacy",
]);

function activeNavFor(view) {
  if (view === "scan" || view === "scanning") return "capture";
  if (view === "results") return "history";
  return view;
}

function showView(view) {
  $$(".view").forEach((section) => {
    section.hidden = section.dataset.view !== view;
  });
}

function setActiveNav(view) {
  const active = activeNavFor(view);
  $$("[data-nav]").forEach((link) => {
    if (link.dataset.nav === active) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
}

async function handleRoute() {
  const route = parseRoute();
  if (!KNOWN_ROUTES.has(route.name)) {
    window.location.replace("#/home");
    return;
  }

  const token = ++state.routeToken;
  document.title = TITLES[route.name] || TITLES.home;

  if (route.name !== "scan" && route.name !== "scanning") {
    stopCamera();
  }

  if (route.name === "scanning" && !state.scan.busy) {
    window.location.replace("#/scan");
    return;
  }

  showView(route.name);
  setActiveNav(route.name);
  window.scrollTo(0, 0);

  if (route.name === "home") {
    renderHome();
  } else if (route.name === "scan") {
    renderCapture(route);
  } else if (route.name === "scanning") {
    renderScanning();
  } else if (route.name === "results") {
    await renderResults(route.segments[0] || "", token);
  } else if (route.name === "history") {
    await renderHistory(token);
  } else if (route.name === "progress") {
    await renderProgress(token);
  } else if (route.name === "privacy") {
    renderPrivacy();
  }
}

/* ---------- Goal cards & options ---------- */

function renderGoalChoices() {
  const homeGoals = $("#home-goals");
  if (homeGoals) {
    homeGoals.innerHTML = state.goals
      .map(
        (goal) => `
        <a class="goal-card" href="#/scan?goal=${encodeURIComponent(goal.id)}">
          <span class="goal-card-top">
            <span class="goal-icon">${icon(goal.icon)}</span>
            ${icon("arrow-right", "icon goal-arrow")}
          </span>
          <h3>${escapeHtml(goal.label)}</h3>
          <p>${escapeHtml(goal.description)}</p>
          <span class="goal-card-cta">Scan with this goal</span>
        </a>`
      )
      .join("");
  }

  const options = $("#goal-options");
  if (options) {
    options.innerHTML = state.goals
      .map(
        (goal) => `
        <label class="goal-option">
          <input type="radio" name="room-goal" value="${escapeHtml(goal.id)}" ${
          goal.id === state.scan.goal ? "checked" : ""
        }>
          <span class="goal-option-inner">
            <span class="goal-option-icon">${icon(goal.icon)}</span>
            <span class="goal-option-copy">
              <strong>${escapeHtml(goal.label)}</strong>
              <small>${escapeHtml(goal.description)}</small>
            </span>
            <span class="goal-check">${icon("check")}</span>
          </span>
        </label>`
      )
      .join("");
  }
}

/* ---------- Home ---------- */

function renderHome() {
  const recentRoot = $("#home-recent");
  if (!recentRoot) return;

  if (state.recent) {
    renderRecentScans(state.recent);
  } else {
    recentRoot.innerHTML = `
      <div class="scan-card skeleton-card" aria-hidden="true"></div>
      <div class="scan-card skeleton-card" aria-hidden="true"></div>`;
    loadRecentScans();
  }
}

async function loadRecentScans() {
  try {
    const payload = await api("/api/scans?limit=4");
    const scans = (payload && payload.scans) || [];
    state.recent = scans;
    if (parseRoute().name === "home") renderRecentScans(scans);
  } catch (error) {
    const root = $("#home-recent");
    if (root && parseRoute().name === "home") {
      root.innerHTML = `
        <div class="empty-state scan-empty">
          <div class="empty-state-icon">${icon("alert")}</div>
          <h2>Could not load your rooms</h2>
          <p>${escapeHtml(error.message)}</p>
        </div>`;
    }
  }
}

function renderRecentScans(scans) {
  const root = $("#home-recent");
  if (!root) return;
  if (!scans.length) {
    root.innerHTML = `
      <div class="empty-state scan-empty">
        <div class="empty-state-icon">${icon("camera")}</div>
        <h2>Your first scan starts here</h2>
        <p>One wide photo is enough to get a short, explainable plan for your room.</p>
        <a class="btn btn-primary" href="#/scan">Scan your room ${icon("arrow-right")}</a>
      </div>`;
    return;
  }
  root.innerHTML = scans.map(scanSummaryCard).join("");
}

function scanSummaryCard(scan, { showDelete = false } = {}) {
  const progress = clamp(Number(scan.progress_percent) || 0, 0, 100);
  const total = Number(scan.recommendation_count) || 0;
  const completed = Number(scan.completed_count) || 0;
  return `
    <a class="scan-card" href="#/results/${encodeURIComponent(scan.id)}">
      <div class="scan-card-media">
        <img src="${escapeHtml(scan.image.thumbnail_url)}" alt="Room photo for ${escapeHtml(
    scan.room_name
  )}" loading="lazy" decoding="async">
        <span class="score-chip">${Number(scan.score) || 0}<small>/100</small></span>
      </div>
      <div class="scan-card-body">
        <span class="scan-goal">${icon(scan.goal_icon)} ${escapeHtml(scan.goal_short_label)}</span>
        <h3>${escapeHtml(scan.room_name)}</h3>
        <p class="scan-meta">${escapeHtml(relativeDate(scan.created_at))} · ${pluralise(
    total,
    "suggestion"
  )}</p>
        <div class="mini-progress-row">
          <div class="mini-progress" aria-hidden="true"><i style="width:${progress}%"></i></div>
          <span>${completed}/${total} done</span>
        </div>
      </div>
    </a>`;
}

function renderPrivacy() {
  const note = $("#retention-note");
  if (!note || !state.meta) return;
  const days = Number(state.meta.retention_days) || 0;
  note.textContent =
    days > 0
      ? `Scans older than ${days} days are removed automatically when the server starts.`
      : "No automatic retention is enabled by default. Scans stay until you delete them.";
}
/* ============================================================
   Capture & camera
   ============================================================ */

function renderCapture(route) {
  const requested = route.query.get("goal");
  if (requested && goalById(requested)) {
    state.scan.goal = requested;
  }
  $$('#goal-options input[name="room-goal"]').forEach((input) => {
    input.checked = input.value === state.scan.goal;
  });

  syncCaptureUI();
  if (state.scan.lastError) {
    setFormError($("#capture-error"), state.scan.lastError);
    state.scan.lastError = "";
  }

  if (state.meta && state.meta.detector) {
    updateDetectorStatus(state.meta.detector);
  }
  warmupDetector();
}

function syncCaptureUI() {
  const idle = $("#stage-idle");
  if (!idle) return;
  const live = $("#camera-live");
  const preview = $("#photo-preview-wrap");
  const cameraOn = Boolean(state.scan.stream);
  const hasPhoto = Boolean(state.scan.file && state.scan.previewUrl);

  idle.hidden = cameraOn || hasPhoto;
  if (live) live.hidden = !cameraOn;
  if (preview) preview.hidden = cameraOn || !hasPhoto;

  if (hasPhoto) {
    const image = $("#photo-preview");
    if (image && image.getAttribute("src") !== state.scan.previewUrl) {
      image.src = state.scan.previewUrl;
    }
  }

  const consent = $("#consent-checkbox");
  const analyze = $("#analyze-button");
  if (analyze) {
    analyze.disabled = !hasPhoto || !consent || !consent.checked || state.scan.busy;
  }

  const fallback = $("#phone-fallback");
  if (fallback) {
    const cameraSupported = Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    fallback.hidden = cameraSupported && window.isSecureContext !== false;
  }
}

function showCameraError(message) {
  const element = $("#camera-error");
  if (!element) return;
  element.textContent = message;
  element.hidden = false;
  const fallback = $("#phone-fallback");
  if (fallback) fallback.hidden = false;
}

function hideCameraError() {
  const element = $("#camera-error");
  if (element) {
    element.hidden = true;
    element.textContent = "";
  }
}

async function startCamera() {
  hideCameraError();
  setFormError($("#capture-error"), "");

  const fallback = $("#phone-fallback");
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showCameraError(
      "Live camera view is not available in this browser. Upload a photo or open the phone camera instead."
    );
    if (fallback) fallback.hidden = false;
    return;
  }
  if (window.isSecureContext === false) {
    showCameraError(
      "Live camera access needs HTTPS or localhost. You can still open the phone camera or upload a photo."
    );
    if (fallback) fallback.hidden = false;
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: { ideal: "environment" },
        width: { ideal: 1600 },
        height: { ideal: 1200 },
      },
    });
    state.scan.stream = stream;
    const video = $("#camera-video");
    if (video) {
      video.srcObject = stream;
      try {
        await video.play();
      } catch (_error) {
        /* Autoplay is muted and inline; some browsers still defer it. */
      }
    }
    syncCaptureUI();
  } catch (error) {
    state.scan.stream = null;
    const name = error && error.name;
    let message = "The camera could not be started. Check browser permissions and try again.";
    if (name === "NotAllowedError" || name === "SecurityError") {
      message =
        "Camera permission was denied. Allow camera access in the browser settings, open the phone camera, or upload a photo.";
    } else if (name === "NotFoundError") {
      message = "No camera was found on this device. Upload a photo instead.";
    } else if (name === "NotReadableError") {
      message = "Another app is using the camera. Close it, then try again or upload a photo.";
    }
    showCameraError(message);
    syncCaptureUI();
  }
}

function stopCamera() {
  if (state.scan.stream) {
    state.scan.stream.getTracks().forEach((track) => {
      try {
        track.stop();
      } catch (_error) {
        /* Ignore tracks that have already ended. */
      }
    });
    state.scan.stream = null;
  }
  const video = $("#camera-video");
  if (video && video.srcObject) {
    video.srcObject = null;
  }
}

function captureFrame() {
  const video = $("#camera-video");
  if (!video || !video.videoWidth || !video.videoHeight) {
    showCameraError("The camera is still starting. Give it a moment and tap the shutter again.");
    return;
  }
  const canvas = document.createElement("canvas");
  const longest = Math.max(video.videoWidth, video.videoHeight);
  const scale = Math.min(1, 1600 / longest);
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  const context = canvas.getContext("2d");
  if (!context) {
    showCameraError("This browser could not save the camera image. Upload a photo instead.");
    return;
  }
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  canvas.toBlob(
    (blob) => {
      if (!blob) {
        showCameraError("The photo could not be saved. Please try again or upload a photo.");
        return;
      }
      const file = new File([blob], `roomsense-room-${Date.now()}.jpg`, {
        type: "image/jpeg",
      });
      stopCamera();
      setPhoto(file);
    },
    "image/jpeg",
    0.9
  );
}

function setPhoto(file) {
  if (!file) return;
  const allowed = new Set(["image/jpeg", "image/png", "image/webp"]);
  if (!allowed.has((file.type || "").toLowerCase())) {
    setFormError($("#capture-error"), "Choose a JPEG, PNG or WebP photo.");
    return;
  }
  const maxBytes = Number(state.meta && state.meta.max_upload_bytes) || 12 * 1024 * 1024;
  if (file.size > maxBytes) {
    const limit = Math.round(maxBytes / (1024 * 1024));
    setFormError($("#capture-error"), `That photo is larger than the ${limit} MB limit. Try a smaller image.`);
    return;
  }

  stopCamera();
  if (state.scan.previewUrl) {
    URL.revokeObjectURL(state.scan.previewUrl);
  }
  state.scan.file = file;
  state.scan.previewUrl = URL.createObjectURL(file);
  state.scan.lastError = "";
  setFormError($("#capture-error"), "");
  hideCameraError();
  syncCaptureUI();
}

function clearPhoto() {
  stopCamera();
  if (state.scan.previewUrl) {
    URL.revokeObjectURL(state.scan.previewUrl);
  }
  state.scan.file = null;
  state.scan.previewUrl = null;
  const photoInput = $("#photo-input");
  const phoneInput = $("#phone-camera-input");
  if (photoInput) photoInput.value = "";
  if (phoneInput) phoneInput.value = "";
  hideCameraError();
  setFormError($("#capture-error"), "");
  syncCaptureUI();
}

function resetCapture() {
  clearPhoto();
  const consent = $("#consent-checkbox");
  if (consent) consent.checked = false;
  const roomName = $("#room-name");
  if (roomName) roomName.value = "";
  state.scan.busy = false;
  state.scan.lastError = "";
  setFormError($("#capture-error"), "");
}

function startScanningTicker() {
  stopScanningTicker();
  let index = 0;
  setScanningStatus(SCAN_MESSAGES[index]);
  state.scan.statusTimer = window.setInterval(() => {
    index = (index + 1) % SCAN_MESSAGES.length;
    setScanningStatus(SCAN_MESSAGES[index]);
  }, 2600);
}

function stopScanningTicker() {
  if (state.scan.statusTimer) {
    window.clearInterval(state.scan.statusTimer);
    state.scan.statusTimer = null;
  }
}

function setScanningStatus(message) {
  const element = $("#scanning-status");
  if (element) element.textContent = message;
}

function renderScanning() {
  const image = $("#scanning-image");
  const placeholder = $("#scanning-placeholder");
  if (image && state.scan.previewUrl) {
    image.src = state.scan.previewUrl;
    image.hidden = false;
    if (placeholder) placeholder.hidden = true;
  } else if (image) {
    image.hidden = true;
    if (placeholder) placeholder.hidden = false;
  }
  if (!state.scan.statusTimer) {
    startScanningTicker();
  }
}

async function submitScan() {
  if (state.scan.busy) return;
  const file = state.scan.file;
  const consent = $("#consent-checkbox");
  const selected = $('input[name="room-goal"]:checked');
  const goal = selected ? selected.value : state.scan.goal;

  if (!file) {
    setFormError($("#capture-error"), "Add a room photo before analysing.");
    return;
  }
  if (!consent || !consent.checked) {
    setFormError(
      $("#capture-error"),
      "Please confirm that you have permission to analyse this room photo."
    );
    consent && consent.focus();
    return;
  }
  if (!goalById(goal)) {
    setFormError($("#capture-error"), "Choose what you would like to improve.");
    return;
  }

  state.scan.goal = goal;
  state.scan.busy = true;
  state.scan.lastError = "";
  setFormError($("#capture-error"), "");
  hideCameraError();
  stopCamera();
  syncCaptureUI();

  const form = new FormData();
  form.append("image", file, file.name || "room.jpg");
  form.append("goal", goal);
  form.append("room_name", ($("#room-name") && $("#room-name").value.trim()) || "My room");
  form.append("consent", "true");

  const scanningImage = $("#scanning-image");
  const scanningPlaceholder = $("#scanning-placeholder");
  if (scanningImage && state.scan.previewUrl) {
    scanningImage.src = state.scan.previewUrl;
    scanningImage.hidden = false;
    if (scanningPlaceholder) scanningPlaceholder.hidden = true;
  }
  startScanningTicker();
  window.location.hash = "#/scanning";

  try {
    const payload = await api("/api/scans", { method: "POST", body: form });
    const scan = payload && payload.scan;
    if (!scan) throw new Error("The server did not return a room report. Please try again.");
    state.scan.busy = false;
    stopScanningTicker();
    state.currentScan = scan;
    invalidateScanData();
    resetCapture();
    window.location.hash = `#/results/${encodeURIComponent(scan.id)}`;
    showToast("Scan complete — your room report is ready.");
  } catch (error) {
    state.scan.busy = false;
    stopScanningTicker();
    state.scan.lastError = error.message;
    window.location.hash = "#/scan";
    showToast(error.message, "error");
  }
}

function updateDetectorStatus(status) {
  const container = $("#detector-status");
  const text = $("#detector-status-text");
  if (!container || !text || !status) return;
  const stateName = status.state || "idle";
  container.dataset.state =
    stateName === "ready" ? "ready" : stateName === "error" ? "error" : "idle";
  if (stateName === "ready") {
    text.textContent = `${status.backend} ready`;
  } else if (stateName === "error") {
    text.textContent = "Model unavailable — general suggestions still work.";
  } else if (stateName === "loading") {
    text.textContent = "Loading the vision model…";
  } else {
    text.textContent = "Loads on the first scan";
  }
}

async function warmupDetector() {
  if (state.detectorWarmupStarted) return;
  const detector = state.meta && state.meta.detector;
  if (!detector || detector.state === "ready") {
    state.detectorWarmupStarted = true;
    return;
  }
  state.detectorWarmupStarted = true;
  try {
    const payload = await api("/api/detector/warmup", { method: "POST" });
    if (payload && payload.detector) {
      if (state.meta) state.meta.detector = payload.detector;
      updateDetectorStatus(payload.detector);
    }
  } catch (_error) {
    state.detectorWarmupStarted = false;
  }
}

function bindCaptureHandlers() {
  const openCamera = $("#open-camera");
  const stop = $("#stop-camera");
  const capture = $("#capture-photo");
  const choose = $("#choose-photo");
  const photoInput = $("#photo-input");
  const phoneInput = $("#phone-camera-input");
  const phoneButton = $("#phone-camera-button");
  const retake = $("#retake-photo");
  const analyze = $("#analyze-button");
  const consent = $("#consent-checkbox");
  const goalOptions = $("#goal-options");

  if (openCamera) openCamera.addEventListener("click", startCamera);
  if (stop) {
    stop.addEventListener("click", () => {
      stopCamera();
      syncCaptureUI();
    });
  }
  if (capture) capture.addEventListener("click", captureFrame);
  if (choose && photoInput) {
    choose.addEventListener("click", () => photoInput.click());
    photoInput.addEventListener("change", () => {
      const file = photoInput.files && photoInput.files[0];
      if (file) setPhoto(file);
    });
  }
  if (phoneButton && phoneInput) {
    phoneButton.addEventListener("click", () => phoneInput.click());
    phoneInput.addEventListener("change", () => {
      const file = phoneInput.files && phoneInput.files[0];
      if (file) setPhoto(file);
    });
  }
  if (retake) {
    retake.addEventListener("click", () => {
      clearPhoto();
    });
  }
  if (consent) {
    consent.addEventListener("change", () => {
      if (consent.checked) setFormError($("#capture-error"), "");
      syncCaptureUI();
    });
  }
  if (goalOptions) {
    goalOptions.addEventListener("change", (event) => {
      if (event.target && event.target.name === "room-goal") {
        state.scan.goal = event.target.value;
      }
    });
  }
  if (analyze) analyze.addEventListener("click", submitScan);

  window.addEventListener("beforeunload", stopCamera);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && state.scan.stream) {
      stopCamera();
      syncCaptureUI();
    }
  });
}
/* ============================================================
   Results
   ============================================================ */

const EFFORT_LABELS = {
  quick: "Under 15 min",
  medium: "An afternoon",
  long: "A weekend project",
};

const TONE_ICONS = {
  attention: "alert",
  info: "info",
  positive: "check",
};

function scoreRingColor(score) {
  if (score >= 75) return "var(--forest)";
  if (score >= 55) return "var(--gold)";
  return "var(--coral)";
}

function valueTone(value) {
  if (value >= 75) return "good";
  if (value >= 55) return "mid";
  return "attention";
}

function distanceLabel(level, kind) {
  if (kind === "clutter") {
    return level === "high" ? "chip-coral" : level === "moderate" ? "chip-gold" : "";
  }
  if (kind === "walkway") {
    return level === "high" ? "chip-coral" : level === "moderate" ? "chip-gold" : "";
  }
  if (kind === "light") {
    return level === "dim" ? "chip-coral" : level === "low" ? "chip-gold" : "";
  }
  if (kind === "photo") {
    return level === "soft" ? "chip-gold" : "";
  }
  return "";
}

function resultsError(message) {
  return `
    <div class="empty-state">
      <div class="empty-state-icon">${icon("alert")}</div>
      <h2>That report isn't available</h2>
      <p>${escapeHtml(message)}</p>
      <a class="btn btn-primary" href="#/history">Back to history ${icon("arrow-right")}</a>
    </div>`;
}

async function renderResults(scanId, token) {
  const root = $("#results-root");
  if (!root) return;
  if (!scanId) {
    root.innerHTML = resultsError("No scan was selected.");
    return;
  }

  if (state.currentScan && state.currentScan.id === scanId) {
    renderScanReport(state.currentScan);
    return;
  }

  root.innerHTML = `
    <div class="results-loading" aria-label="Loading the room report">
      <div class="skeleton-line"></div>
      <div class="skeleton-line" style="max-width:220px"></div>
      <div class="skeleton-card"></div>
    </div>`;

  try {
    const payload = await api(`/api/scans/${encodeURIComponent(scanId)}`);
    if (token !== state.routeToken) return;
    state.currentScan = payload.scan;
    renderScanReport(payload.scan);
  } catch (error) {
    if (token !== state.routeToken) return;
    root.innerHTML = resultsError(error.message);
    showToast(error.message, "error");
  }
}

function renderScanReport(scan) {
  const root = $("#results-root");
  if (!root) return;

  const analysis = scan.analysis || {};
  const components = Array.isArray(analysis.components) ? analysis.components : [];
  const findings = Array.isArray(analysis.findings) ? analysis.findings : [];
  const warnings = Array.isArray(analysis.warnings) ? analysis.warnings : [];
  const detections = Array.isArray(scan.detections) ? scan.detections : [];
  const recommendations = Array.isArray(scan.recommendations) ? scan.recommendations : [];
  const progress = scan.progress || { total: recommendations.length, completed: 0, percent: 0 };
  const score = clamp(Math.round(Number(scan.score) || 0), 0, 100);
  const reviewed = scan.status === "completed";
  const boxedDetections = detections.filter(
    (detection) => detection.has_box && Number(detection.width) > 0.001 && Number(detection.height) > 0.001
  );
  const boxesOff = state.boxesVisible === false;
  const statusChip = reviewed
    ? `<span class="chip">${icon("check")} Reviewed</span>`
    : `<span class="chip chip-gold">${icon("eye")} Pending review</span>`;

  const severityChips = [
    analysis.clutter && analysis.clutter.label
      ? `<span class="chip ${distanceLabel(analysis.clutter.level, "clutter")}">${escapeHtml(analysis.clutter.label)}</span>`
      : "",
    analysis.walkway && analysis.walkway.label
      ? `<span class="chip ${distanceLabel(analysis.walkway.risk, "walkway")}">${escapeHtml(analysis.walkway.label)}</span>`
      : "",
    analysis.light && analysis.light.label
      ? `<span class="chip ${distanceLabel(analysis.light.level, "light")}">${escapeHtml(analysis.light.label)}</span>`
      : "",
    analysis.photo && analysis.photo.label
      ? `<span class="chip ${distanceLabel(analysis.photo.sharpness, "photo")}">${escapeHtml(analysis.photo.label)}</span>`
      : "",
  ]
    .filter(Boolean)
    .join("");

  const detectionOptions = state.catalog.length
    ? `<option value="">Choose an object…</option>${state.catalog
        .map(
          (item) =>
            `<option value="${escapeHtml(item.class_name)}">${escapeHtml(item.label)} · ${escapeHtml(
              item.category
            )}</option>`
        )
        .join("")}`
    : `<option value="">Object list unavailable</option>`;

  root.innerHTML = `
    <div class="report-head">
      <div class="report-headline">
        <a class="back-link" href="#/history">${icon("arrow-left")} Back to history</a>
        <h1>${escapeHtml(scan.room_name)}</h1>
        <div class="report-meta">
          <span class="goal-pill">${icon(scan.goal_icon)} ${escapeHtml(scan.goal_label)}</span>
          <time datetime="${escapeHtml(scan.created_at)}">${escapeHtml(
    formatDate(scan.created_at, true)
  )}</time>
          ${statusChip}
        </div>
      </div>
      <div class="report-actions">
        ${
          reviewed
            ? ""
            : `<button class="btn btn-secondary btn-small" type="button" id="mark-reviewed">${icon(
                "check"
              )} Mark reviewed</button>`
        }
        <a class="btn btn-primary btn-small" href="#/scan?goal=${encodeURIComponent(scan.goal)}">${icon(
    "camera"
  )} Rescan</a>
      </div>
    </div>

    <div class="report-grid">
      <section class="card photo-card" aria-labelledby="photo-heading">
        <div class="photo-toolbar">
          <strong id="photo-heading">What the scan found</strong>
          <div class="photo-toolbar-actions">
            <span class="chip chip-neutral">${pluralise(detections.length, "object")}</span>
            ${
              boxedDetections.length
                ? `<label class="toggle"><input type="checkbox" id="toggle-boxes" ${
                    boxesOff ? "" : "checked"
                  }><span class="toggle-track"></span> Boxes</label>`
                : ""
            }
          </div>
        </div>
        <div class="annotated-photo ${boxesOff ? "boxes-off" : ""}" id="annotated-photo">
          <img src="${escapeHtml(scan.image.url)}" alt="Room photo analysed for ${
    scan.room_name ? escapeHtml(scan.room_name) : "this report"
  }">
          ${boxedDetections.map(detectionBoxMarkup).join("")}
        </div>
        <div class="photo-footnote">
          <span>Boxes are approximate, not measurements.</span>
          <span>${Number(scan.image.width) || 0} × ${Number(scan.image.height) || 0}px</span>
        </div>
      </section>

      <div class="report-side">
        <section class="card score-card" aria-labelledby="score-heading">
          <div class="score-top">
            <div class="score-ring" style="--value:${score};--ring-color:${scoreRingColor(score)}" role="img" aria-label="RoomSense score ${score} out of 100">
              <div class="score-number">${score}<small>/100</small></div>
            </div>
            <div class="score-copy">
              <span>RoomSense score</span>
              <strong id="score-heading">${escapeHtml(analysis.score_label || "Room report")}</strong>
              <span>${pluralise(progress.completed, "action")} completed</span>
            </div>
          </div>
          <p class="score-summary">${escapeHtml(scan.summary)}</p>
          <div class="score-mini-stats">${severityChips}</div>
          ${
            warnings.length
              ? `<div class="warning-stack">${warnings
                  .map((warning) => `<p class="warning-note">${escapeHtml(warning)}</p>`)
                  .join("")}</div>`
              : ""
          }
        </section>

        <section class="card signals-card" aria-labelledby="signals-heading">
          <h2 id="signals-heading">Room signals</h2>
          ${components
            .map((component) => {
              const value = clamp(Math.round(Number(component.value) || 0), 0, 100);
              return `
                <div class="signal-row" data-tone="${valueTone(value)}">
                  <div class="signal-head">
                    <strong>${escapeHtml(component.label)}</strong>
                    <span>${value}</span>
                  </div>
                  <div class="signal-bar" aria-hidden="true"><i style="width:${value}%"></i></div>
                  <p class="signal-hint">${escapeHtml(component.hint || "")}</p>
                </div>`;
            })
            .join("")}
        </section>
      </div>
    </div>

    ${
      findings.length
        ? `<div class="findings-grid">${findings
            .map((finding) => {
              const tone = ["attention", "info", "positive"].includes(finding.tone)
                ? finding.tone
                : "info";
              return `
                <article class="finding-card" data-tone="${tone}">
                  <span class="finding-icon">${icon(TONE_ICONS[tone])}</span>
                  <div>
                    <h3>${escapeHtml(finding.title)}</h3>
                    <p>${escapeHtml(finding.text)}</p>
                  </div>
                </article>`;
            })
            .join("")}</div>`
        : ""
    }

    <section class="reco-section" aria-labelledby="reco-heading">
      <div class="section-heading-inline">
        <div>
          <p class="eyebrow">Your plan</p>
          <h2 id="reco-heading">${pluralise(recommendations.length, "thing")} worth doing</h2>
        </div>
        <span class="chip">${icon("check")} ${progress.completed} of ${progress.total} done</span>
      </div>
      <div class="reco-list">
        ${recommendations.map(recommendationCard).join("")}
      </div>
    </section>

    <div class="details-grid">
      <section class="card detection-card" aria-labelledby="detections-heading">
        <div class="card-heading">
          <h2 id="detections-heading">Detected objects</h2>
          <span>${pluralise(detections.length, "item")}</span>
        </div>
        <p class="card-sub">Correct the list so the plan reflects the real room. Removing an item re-runs the rules immediately.</p>
        <ul class="detection-list">
          ${
            detections.length
              ? detections.map(detectionRow).join("")
              : `<li class="detection-empty">No supported objects were listed for this scan. Add something the model missed below.</li>`
          }
        </ul>
      </section>

      <section class="card add-card" aria-labelledby="add-heading">
        <h2 id="add-heading">Missing something?</h2>
        <p class="card-sub">RoomSense recognises a curated set of everyday COCO objects. Add a missed item and the suggestions update.</p>
        <form class="add-object-form" id="add-object-form">
          <select class="select-input" id="object-select" aria-label="Object type to add">
            ${detectionOptions}
          </select>
          <button class="btn btn-secondary btn-small" type="submit">${icon("plus")} Add</button>
        </form>
        <div class="how-card">
          <h3>Why correct a scan?</h3>
          <ol>
            <li>A single photo misses objects behind furniture or outside the frame.</li>
            <li>The model only knows COCO classes — a lamp is not a supported label.</li>
            <li>Your corrections change the score and the plan, so the report stays useful.</li>
          </ol>
        </div>
      </section>
    </div>

    <div class="report-footer">
      <p>${escapeHtml(scan.disclaimer || analysis.disclaimer || "")}</p>
      <div class="report-footer-actions">
        <button class="danger-link" type="button" data-delete-scan="${escapeHtml(scan.id)}">Delete this scan</button>
      </div>
    </div>`;

  attachResultHandlers(scan);
}

function detectionBoxMarkup(detection) {
  const x = clamp(Number(detection.x) || 0, 0, 1);
  const y = clamp(Number(detection.y) || 0, 0, 1);
  const width = clamp(Number(detection.width) || 0, 0, 1 - x);
  const height = clamp(Number(detection.height) || 0, 0, 1 - y);
  if (width <= 0.001 || height <= 0.001) return "";
  const confidence =
    detection.source === "user" ? "added" : `${Math.round((Number(detection.confidence) || 0) * 100)}%`;
  const labelInside = y < 0.06;
  return `
    <div class="detection-box ${detection.added_by_user ? "is-user" : ""} ${
    labelInside ? "label-inside" : ""
  }" style="left:${(x * 100).toFixed(2)}%;top:${(y * 100).toFixed(2)}%;width:${(
    width * 100
  ).toFixed(2)}%;height:${(height * 100).toFixed(2)}%" aria-hidden="true">
      <span class="box-label">${escapeHtml(detection.label)} <small>${confidence}</small></span>
    </div>`;
}

function detectionRow(detection) {
  const confidence = detection.added_by_user
    ? "Added by you"
    : `${Math.round((Number(detection.confidence) || 0) * 100)}% confident`;
  const category = detection.category ? `${escapeHtml(detection.category)} · ` : "";
  return `
    <li class="detection-row">
      <span class="detection-row-icon">${icon(detection.icon || "object")}</span>
      <span class="detection-row-copy">
        <strong>${escapeHtml(detection.label)}</strong>
        <small>${category}${confidence}</small>
      </span>
      <span class="source-tag ${detection.added_by_user ? "user" : ""}">${
    detection.added_by_user ? "You" : "AI"
  }</span>
      <button class="icon-btn" type="button" data-remove-detection="${Number(detection.id)}"
        aria-label="Remove ${escapeHtml(detection.label)} from this report" title="Remove">
        ${icon("x")}
      </button>
    </li>`;
}

function recommendationCard(recommendation, index) {
  const completed = recommendation.status === "completed";
  const skipped = recommendation.status === "skipped";
  const priority = ["high", "medium", "low"].includes(recommendation.priority)
    ? recommendation.priority
    : "medium";
  const effort = EFFORT_LABELS[recommendation.effort] || "At your pace";
  const objects = Array.isArray(recommendation.objects) ? recommendation.objects : [];
  const doneActions = completed
    ? `<button class="reco-complete is-done" type="button" data-complete-reco="${recommendation.id}">${icon(
        "check"
      )} Completed</button>
       <button class="reco-skip" type="button" data-skip-reco="${recommendation.id}" data-status="open">Undo</button>`
    : skipped
    ? `<button class="reco-complete" type="button" data-complete-reco="${recommendation.id}">${icon(
        "check"
      )} Mark done</button>
       <button class="reco-skip" type="button" data-skip-reco="${recommendation.id}" data-status="open">Bring back</button>`
    : `<button class="reco-complete" type="button" data-complete-reco="${recommendation.id}">${icon(
        "check"
      )} Mark done</button>
       <button class="reco-skip" type="button" data-skip-reco="${recommendation.id}" data-status="skipped">Not for me</button>`;

  return `
    <article class="reco-card ${completed ? "is-done" : ""}" data-reco-id="${recommendation.id}">
      <div class="reco-index" aria-hidden="true">${String(index + 1).padStart(2, "0")}</div>
      <div class="reco-main">
        <div class="reco-flags">
          <span class="reco-category">${icon(recommendation.category_icon)} ${escapeHtml(
    recommendation.category_label
  )}</span>
          <span class="pill pill-${priority}">${escapeHtml(recommendation.priority_label)}</span>
          ${
            completed
              ? `<span class="chip">${icon("check")} Done</span>`
              : skipped
              ? `<span class="chip chip-neutral">Skipped</span>`
              : ""
          }
        </div>
        <h3 class="reco-title">${escapeHtml(recommendation.title)}</h3>
        <p class="reco-desc">${escapeHtml(recommendation.description)}</p>
        <p class="reco-why">${icon("info")}<span><strong>Why this?</strong> ${escapeHtml(
    recommendation.why
  )}</span></p>
        <div class="reco-meta">
          <span class="chip chip-neutral">${icon("clock")} ${escapeHtml(effort)}</span>
          ${
            objects.length
              ? `<span class="chip chip-neutral">${icon("eye")} ${escapeHtml(
                  objects.slice(0, 4).join(", ")
                )}</span>`
              : ""
          }
        </div>
      </div>
      <div class="reco-actions">${doneActions}</div>
    </article>`;
}

function attachResultHandlers(scan) {
  const root = $("#results-root");
  if (!root) return;

  $$("[data-complete-reco]", root).forEach((button) => {
    button.addEventListener("click", () => {
      const recoId = Number(button.dataset.completeReco);
      const recommendation = scan.recommendations.find((item) => item.id === recoId);
      const nextStatus = recommendation && recommendation.status === "completed" ? "open" : "completed";
      updateRecommendation(scan, recoId, nextStatus);
    });
  });

  $$("[data-skip-reco]", root).forEach((button) => {
    button.addEventListener("click", () => {
      updateRecommendation(scan, Number(button.dataset.skipReco), button.dataset.status || "skipped");
    });
  });

  $$("[data-remove-detection]", root).forEach((button) => {
    button.addEventListener("click", () => {
      removeDetection(scan, Number(button.dataset.removeDetection));
    });
  });

  const addForm = $("#add-object-form");
  if (addForm) {
    addForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const select = $("#object-select");
      const className = select ? select.value : "";
      if (!className) {
        showToast("Choose an object type to add.", "error");
        return;
      }
      addDetection(scan, className);
    });
  }

  const toggle = $("#toggle-boxes");
  if (toggle) {
    toggle.addEventListener("change", () => {
      state.boxesVisible = toggle.checked;
      const annotated = $("#annotated-photo");
      if (annotated) annotated.classList.toggle("boxes-off", !toggle.checked);
    });
  }

  const reviewed = $("#mark-reviewed");
  if (reviewed) {
    reviewed.addEventListener("click", () => markScanReviewed(scan));
  }

  const deleteButton = $("[data-delete-scan]", root);
  if (deleteButton) {
    deleteButton.addEventListener("click", () => {
      deleteScanById(scan.id, { roomName: scan.room_name, navigate: true });
    });
  }
}

async function updateRecommendation(scan, recommendationId, status) {
  try {
    const payload = await api(`/api/recommendations/${recommendationId}`, {
      method: "PATCH",
      body: { status },
    });
    if (payload && payload.recommendation) {
      const recommendation = scan.recommendations.find((item) => item.id === recommendationId);
      if (recommendation) Object.assign(recommendation, payload.recommendation);
    }
    if (payload && payload.progress) scan.progress = payload.progress;
    if (payload && payload.scan_status) scan.status = payload.scan_status;
    state.currentScan = scan;
    invalidateScanData();
    renderScanReport(scan);
    if (status === "completed") showToast("Marked done — progress updated.");
    else if (status === "skipped") showToast("Suggestion skipped. You can bring it back any time.");
    else showToast("Suggestion reopened.");
    requestAnimationFrame(() => {
      const button = document.querySelector(`[data-complete-reco="${recommendationId}"]`);
      if (button) button.focus({ preventScroll: true });
    });
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function markScanReviewed(scan) {
  try {
    const payload = await api(`/api/scans/${encodeURIComponent(scan.id)}/confirm`, {
      method: "POST",
    });
    if (payload && payload.scan) {
      state.currentScan = payload.scan;
      invalidateScanData();
      renderScanReport(payload.scan);
      showToast("Report marked as reviewed.");
    }
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function removeDetection(scan, detectionId) {
  try {
    const payload = await api(
      `/api/scans/${encodeURIComponent(scan.id)}/detections/${detectionId}`,
      { method: "DELETE" }
    );
    if (payload && payload.scan) {
      state.currentScan = payload.scan;
      invalidateScanData();
      renderScanReport(payload.scan);
      showToast("Object removed — the report and suggestions were updated.");
    }
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function addDetection(scan, className) {
  try {
    const payload = await api(`/api/scans/${encodeURIComponent(scan.id)}/detections`, {
      method: "POST",
      body: { class_name: className },
    });
    if (payload && payload.scan) {
      state.currentScan = payload.scan;
      invalidateScanData();
      renderScanReport(payload.scan);
      showToast("Object added — the report and suggestions were updated.");
    }
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function deleteScanById(scanId, { roomName = "this scan", navigate = false } = {}) {
  const confirmed = await askConfirmation({
    title: "Delete this scan?",
    message: `The room photo, detected objects and suggestions for “${roomName}” will be permanently removed from this RoomSense server.`,
    confirmLabel: "Delete scan",
    danger: true,
  });
  if (!confirmed) return false;

  try {
    await api(`/api/scans/${encodeURIComponent(scanId)}`, { method: "DELETE" });
    invalidateScanData();
    state.currentScan = null;
    showToast("Scan deleted, including its stored photos.");
    if (navigate) {
      window.location.hash = "#/history";
    } else if (parseRoute().name === "history") {
      renderHistory(state.routeToken);
    } else if (parseRoute().name === "progress") {
      renderProgress(state.routeToken);
    }
    return true;
  } catch (error) {
    showToast(error.message, "error");
    return false;
  }
}
/* ============================================================
   History
   ============================================================ */

async function renderHistory(token) {
  const root = $("#history-root");
  if (!root) return;

  if (state.history) {
    renderHistoryFilters();
    renderHistoryList();
    return;
  }

  const count = $("#history-count");
  if (count) count.textContent = "";
  root.innerHTML = Array.from(
    { length: 3 },
    () => `<div class="skeleton-card" style="min-height:150px" aria-hidden="true"></div>`
  ).join("");

  try {
    const payload = await api("/api/scans?limit=100");
    if (token !== state.routeToken) return;
    state.history = (payload && payload.scans) || [];
    renderHistoryFilters();
    renderHistoryList();
  } catch (error) {
    if (token !== state.routeToken) return;
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">${icon("alert")}</div>
        <h2>History could not load</h2>
        <p>${escapeHtml(error.message)}</p>
      </div>`;
  }
}

function renderHistoryFilters() {
  const container = $("#history-filters");
  if (!container) return;
  const scans = state.history || [];
  const counts = new Map();
  scans.forEach((scan) => {
    counts.set(scan.goal, (counts.get(scan.goal) || 0) + 1);
  });
  if (state.historyFilter !== "all" && !counts.has(state.historyFilter)) {
    state.historyFilter = "all";
  }

  const entries = [{ id: "all", label: "All rooms", icon: "history", count: scans.length }];
  state.goals.forEach((goal) => {
    if (counts.has(goal.id)) {
      entries.push({
        id: goal.id,
        label: goal.short_label,
        icon: goal.icon,
        count: counts.get(goal.id),
      });
    }
  });

  container.innerHTML = entries
    .map(
      (entry) => `
      <button class="filter-chip" type="button" data-filter="${escapeHtml(entry.id)}"
        aria-pressed="${state.historyFilter === entry.id}">
        ${icon(entry.icon)} ${escapeHtml(entry.label)}
        <span class="filter-count">${entry.count}</span>
      </button>`
    )
    .join("");
}

function renderHistoryList() {
  const root = $("#history-root");
  if (!root) return;
  const scans = state.history || [];
  const filtered =
    state.historyFilter === "all"
      ? scans
      : scans.filter((scan) => scan.goal === state.historyFilter);
  const count = $("#history-count");
  if (count) {
    count.textContent = `${filtered.length} of ${scans.length} scan${scans.length === 1 ? "" : "s"}`;
  }

  if (!scans.length) {
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">${icon("history")}</div>
        <h2>No scans yet</h2>
        <p>Your scan history will collect every room report, correction and completed action here.</p>
        <a class="btn btn-primary" href="#/scan">Scan your first room ${icon("arrow-right")}</a>
      </div>`;
    return;
  }

  if (!filtered.length) {
    const goal = goalById(state.historyFilter);
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">${icon(goal ? goal.icon : "basket")}</div>
        <h2>No ${escapeHtml(goal ? goal.short_label.toLowerCase() : "")} scans yet</h2>
        <p>Start a scan with this goal and it will appear in this filter.</p>
        <a class="btn btn-primary" href="#/scan?goal=${encodeURIComponent(
          state.historyFilter
        )}">Scan with this goal ${icon("arrow-right")}</a>
      </div>`;
    return;
  }

  root.innerHTML = filtered.map(historyCard).join("");
  $$("[data-delete-scan]", root).forEach((button) => {
    button.addEventListener("click", () => {
      deleteScanById(button.dataset.deleteScan, {
        roomName: button.dataset.room || "this scan",
        navigate: false,
      });
    });
  });
}

function historyCard(scan) {
  const progress = clamp(Number(scan.progress_percent) || 0, 0, 100);
  const reviewed = scan.status === "completed";
  return `
    <article class="history-card">
      <a class="history-thumb" href="#/results/${encodeURIComponent(scan.id)}"
        aria-label="Open the room report for ${escapeHtml(scan.room_name)}">
        <img src="${escapeHtml(scan.image.thumbnail_url)}" alt="Room photo for ${escapeHtml(
    scan.room_name
  )}" loading="lazy" decoding="async">
        <span class="history-score">${Number(scan.score) || 0}<small>/100</small></span>
      </a>
      <div class="history-content">
        <div class="history-head">
          <span class="goal-pill">${icon(scan.goal_icon)} ${escapeHtml(scan.goal_short_label)}</span>
          <span class="history-date">${escapeHtml(formatDate(scan.created_at))} · ${escapeHtml(
    relativeDate(scan.created_at)
  )}</span>
          ${
            reviewed
              ? `<span class="chip">${icon("check")} Reviewed</span>`
              : `<span class="chip chip-gold">${icon("eye")} Pending review</span>`
          }
        </div>
        <h2><a href="#/results/${encodeURIComponent(scan.id)}">${escapeHtml(scan.room_name)}</a></h2>
        <p>${escapeHtml(scan.summary)}</p>
        <div class="history-badges">
          <span class="chip chip-neutral">${pluralise(Number(scan.detection_count) || 0, "object")}</span>
          <span class="chip chip-neutral">${Number(scan.completed_count) || 0}/${Number(
    scan.recommendation_count
  ) || 0} actions done</span>
        </div>
        <div class="history-progress">
          <div class="mini-progress" aria-hidden="true"><i style="width:${progress}%"></i></div>
          <span>${progress}% complete</span>
        </div>
      </div>
      <div class="history-actions">
        <a class="btn btn-secondary btn-small" href="#/results/${encodeURIComponent(
          scan.id
        )}">Open report</a>
        <button class="danger-link" type="button" data-delete-scan="${escapeHtml(
          scan.id
        )}" data-room="${escapeHtml(scan.room_name)}">Delete</button>
      </div>
    </article>`;
}

/* ============================================================
   Progress
   ============================================================ */

async function renderProgress(token) {
  const root = $("#progress-root");
  if (!root) return;
  root.innerHTML = `
    <div class="stat-grid" aria-hidden="true">
      ${Array.from({ length: 4 }, () => `<div class="stat-card skeleton-card" style="min-height:130px"></div>`).join("")}
    </div>
    <div class="skeleton-card" style="min-height:280px" aria-hidden="true"></div>`;

  try {
    const [stats, scansPayload] = await Promise.all([
      api("/api/stats"),
      api("/api/scans?limit=100"),
    ]);
    if (token !== state.routeToken) return;
    const scans = (scansPayload && scansPayload.scans) || [];
    state.progress = stats;
    renderProgressReport(stats, scans);
  } catch (error) {
    if (token !== state.routeToken) return;
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">${icon("alert")}</div>
        <h2>Progress could not load</h2>
        <p>${escapeHtml(error.message)}</p>
      </div>`;
  }
}

function renderProgressReport(stats, scans) {
  const root = $("#progress-root");
  if (!root) return;
  const scanStats = stats.scans || {};
  const actionStats = stats.actions || {};
  const totalScans = Number(scanStats.total) || 0;

  if (!totalScans) {
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-state-icon">${icon("chart")}</div>
        <h2>Progress starts with one scan</h2>
        <p>Complete a suggestion in a room report and this page will track the small wins over time.</p>
        <a class="btn btn-primary" href="#/scan">Scan a room ${icon("arrow-right")}</a>
      </div>`;
    return;
  }

  const average =
    scanStats.average_score === null || scanStats.average_score === undefined
      ? "—"
      : Math.round(Number(scanStats.average_score));
  const completedActions = Number(actionStats.completed) || 0;
  const totalActions = Number(actionStats.total) || 0;
  const completionPercent = Number(actionStats.completion_percent) || 0;
  const categories = Array.isArray(stats.by_category) ? stats.by_category : [];
  const wins = Array.isArray(stats.recent_completions) ? stats.recent_completions : [];
  const rooms = scans.filter((scan) => Number(scan.recommendation_count) > 0);

  root.innerHTML = `
    <div class="stat-grid">
      <article class="stat-card">
        <span class="stat-icon">${icon("camera")}</span>
        <strong class="stat-value">${totalScans}</strong>
        <span class="stat-label">Scans taken</span>
        <span class="stat-note">${Number(scanStats.completed) || 0} reviewed · ${
    Number(scanStats.pending) || 0
  } pending</span>
      </article>
      <article class="stat-card">
        <span class="stat-icon">${icon("check")}</span>
        <strong class="stat-value">${completedActions}</strong>
        <span class="stat-label">Actions completed</span>
        <span class="stat-note">of ${totalActions} suggestions</span>
      </article>
      <article class="stat-card">
        <span class="stat-icon">${icon("chart")}</span>
        <strong class="stat-value">${completionPercent}%</strong>
        <span class="stat-label">Completion rate</span>
        <span class="stat-note">based on marked-done actions</span>
      </article>
      <article class="stat-card">
        <span class="stat-icon">${icon("sparkles")}</span>
        <strong class="stat-value">${average}</strong>
        <span class="stat-label">Average score</span>
        <span class="stat-note">across your room reports</span>
      </article>
    </div>

    <div class="progress-layout">
      <section class="card progress-card" aria-labelledby="category-heading">
        <h2 id="category-heading">Where the work is</h2>
        <p>Completed suggestions by category. Small categories still count.</p>
        <div class="category-list">
          ${
            categories.length
              ? categories
                  .map((category) => {
                    const meta = categoryMeta(category.category);
                    const percent = clamp(Number(category.percent) || 0, 0, 100);
                    return `
                      <div class="category-row">
                        <span class="category-row-label">${icon(meta.icon)} ${escapeHtml(meta.label)}</span>
                        <div class="category-track" aria-hidden="true"><i style="width:${percent}%"></i></div>
                        <span class="category-row-count">${Number(category.completed) || 0}/${
                      Number(category.total) || 0
                    }</span>
                      </div>`;
                  })
                  .join("")
              : `<p class="card-sub">No suggestions have been generated yet.</p>`
          }
        </div>
      </section>

      <section class="card recent-wins" aria-labelledby="wins-heading">
        <h2 id="wins-heading">Recent wins</h2>
        ${
          wins.length
            ? `<ul class="win-list">${wins
                .map(
                  (win) => `
                  <li class="win-row">
                    <span class="win-check">${icon("check")}</span>
                    <div>
                      <strong>${escapeHtml(win.title)}</strong>
                      <small>${escapeHtml(win.room_name)} · ${escapeHtml(relativeDate(win.completed_at))}</small>
                    </div>
                  </li>`
                )
                .join("")}</ul>`
            : `<p class="card-sub">No completed actions yet. Open a report and mark one small suggestion done — that is enough to start.</p>`
        }
      </section>
    </div>

    <section class="card progress-rooms" aria-labelledby="rooms-heading">
      <div class="section-heading-inline" style="margin-bottom:14px">
        <div>
          <p class="eyebrow">Room by room</p>
          <h2 id="rooms-heading" style="font-size:1.24rem">Open reports and their progress</h2>
        </div>
        <a class="text-link" href="#/history">All history ${icon("arrow-right")}</a>
      </div>
      <div class="room-progress-list">
        ${
          rooms.length
            ? rooms
                .slice(0, 12)
                .map((scan) => {
                  const percent = clamp(Number(scan.progress_percent) || 0, 0, 100);
                  return `
                    <div class="room-progress-row">
                      <div>
                        <a href="#/results/${encodeURIComponent(scan.id)}">${escapeHtml(scan.room_name)}</a>
                        <small>${escapeHtml(scan.goal_short_label)} · ${escapeHtml(
                    formatDate(scan.created_at)
                  )}</small>
                      </div>
                      <div class="mini-progress" aria-hidden="true"><i style="width:${percent}%"></i></div>
                      <span>${Number(scan.completed_count) || 0}/${Number(scan.recommendation_count) || 0} done</span>
                    </div>`;
                })
                .join("")
            : `<p class="card-sub">No rooms with suggestions yet.</p>`
        }
      </div>
    </section>`;
}

/* ============================================================
   Global actions & boot
   ============================================================ */

async function deleteAllScans() {
  const confirmed = await askConfirmation({
    title: "Delete every scan?",
    message:
      "All room photos, detected objects, suggestions and progress will be permanently removed from this RoomSense server. This cannot be undone.",
    confirmLabel: "Delete everything",
    danger: true,
  });
  if (!confirmed) return;

  try {
    const payload = await api("/api/scans", { method: "DELETE" });
    invalidateScanData();
    state.currentScan = null;
    state.historyFilter = "all";
    const deleted = Number(payload && payload.deleted) || 0;
    showToast(
      deleted
        ? `Deleted ${pluralise(deleted, "scan")} and their stored photos.`
        : "There were no scans left to delete."
    );
  } catch (error) {
    showToast(error.message, "error");
  }
}

function bindGlobalHandlers() {
  const howItWorks = $('[data-action="how-it-works"]');
  if (howItWorks) {
    howItWorks.addEventListener("click", () => {
      const scrollToSteps = () => {
        const section = $("#how-it-works");
        if (section) {
          section.scrollIntoView({
            behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
              ? "auto"
              : "smooth",
            block: "start",
          });
        }
      };
      if (parseRoute().name !== "home") {
        window.location.hash = "#/home";
        window.setTimeout(scrollToSteps, 180);
      } else {
        scrollToSteps();
      }
    });
  }

  const filters = $("#history-filters");
  if (filters) {
    filters.addEventListener("click", (event) => {
      const chip = event.target.closest("[data-filter]");
      if (!chip) return;
      state.historyFilter = chip.dataset.filter;
      renderHistoryFilters();
      renderHistoryList();
    });
  }

  const deleteAll = $("#delete-all-data");
  if (deleteAll) {
    deleteAll.addEventListener("click", deleteAllScans);
  }

  const dialog = $("#confirm-dialog");
  if (dialog) {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close("cancel");
    });
  }
}

async function boot() {
  bindCaptureHandlers();
  bindGlobalHandlers();

  try {
    state.meta = await api("/api/meta");
    state.goals =
      Array.isArray(state.meta.goals) && state.meta.goals.length
        ? state.meta.goals
        : FALLBACK_GOALS;
    state.catalog = Array.isArray(state.meta.supported_objects)
      ? state.meta.supported_objects
      : [];
    if (state.meta.detector && state.meta.detector.state === "ready") {
      state.detectorWarmupStarted = true;
    }
    renderGoalChoices();
    updateDetectorStatus(state.meta.detector);
    renderPrivacy();
  } catch (error) {
    state.goals = FALLBACK_GOALS;
    renderGoalChoices();
    showToast("RoomSense could not load its settings. The API may be offline.", "error");
  }

  window.addEventListener("hashchange", handleRoute);
  await handleRoute();
}

document.addEventListener("DOMContentLoaded", boot);
