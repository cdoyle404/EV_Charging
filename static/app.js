"use strict";

// ---------- Config ----------
const BERLIN = [52.52, 13.405];
const MIN_ZOOM_FOR_STATIONS = 11; // zoomed out further than this, the area is too big to load
const FETCH_LIMIT = 500;          // must not exceed the API's own limit (2000)
const DEBOUNCE_MS = 300;

// Marker colour depends on the fastest connector at a station.
// The first match wins, so keep this ordered from highest to lowest.
const POWER_CLASSES = [
  { min: 150, colour: "#0b6e4f", label: "150 kW or more" },
  { min: 50, colour: "#2f9e6f", label: "50 to 149 kW" },
  { min: 1, colour: "#8bc9a8", label: "Under 50 kW" },
  { min: 0, colour: "#9aa5a0", label: "Power unknown" },
];

// ---------- Small helpers ----------
const $ = (id) => document.getElementById(id);

// Builds a DOM element. Text is always set with textContent, never innerHTML,
// because station names come from OpenStreetMap and anyone can edit them.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}

function debounce(fn, ms) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

function setStatus(message, isError = false) {
  const status = $("status");
  status.textContent = message;
  status.classList.toggle("error", isError);
}

function timeAgo(iso) {
  if (!iso) return "Unknown";
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  for (const [name, size] of [["day", 86400], ["hour", 3600], ["minute", 60]]) {
    if (seconds >= size) {
      const n = Math.floor(seconds / size);
      return `${n} ${name}${n === 1 ? "" : "s"} ago`;
    }
  }
  return "Just now";
}

function formatDistance(metres) {
  if (metres == null) return "";
  return metres < 1000 ? `${Math.round(metres)} m` : `${(metres / 1000).toFixed(1)} km`;
}

const stationTitle = (p) => p.name || p.operator || "Charging station";

const maxPower = (connectors) =>
  Math.max(0, ...connectors.map((c) => Number(c.power_kw) || 0));

const colourFor = (kw) => POWER_CLASSES.find((c) => kw >= c.min).colour;

function markerStyle(kw, selected) {
  return {
    radius: selected ? 11 : 8,
    color: selected ? "#111111" : "#ffffff",
    weight: selected ? 3 : 2,
    fillColor: colourFor(kw),
    fillOpacity: 0.95,
  };
}

// ---------- Map ----------
const map = L.map("map").setView(BERLIN, 13);

L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);

// Groups nearby markers into numbered circles that split as you zoom in.
const cluster = L.markerClusterGroup({
  showCoverageOnHover: false,
  maxClusterRadius: 50,
  chunkedLoading: true,
});
map.addLayer(cluster);

// ---------- State ----------
let markersById = new Map();   // station id -> Leaflet marker (for highlighting)
let selectedId = null;         // id of the station shown in the detail card
let lastPosition = null;       // {lat, lon} after "near me" succeeds
let youMarker = null;          // the blue "you are here" dot
let inflight = null;           // AbortController of the current stations request

// ---------- Filters ----------
function currentFilters() {
  const params = new URLSearchParams();
  const connector = $("f-connector").value;
  const power = $("f-power").value;
  const operator = $("f-operator").value.trim();
  if (connector) params.set("connector_type", connector);
  if (power) params.set("min_power_kw", power);
  if (operator) params.set("operator", operator);
  return params;
}

// ---------- Loading stations for the visible map area ----------
async function loadStations() {
  if (map.getZoom() < MIN_ZOOM_FOR_STATIONS) {
    inflight?.abort();
    cluster.clearLayers();
    markersById.clear();
    setStatus("Zoom in to see charging stations.");
    return;
  }

  const bounds = map.getBounds();
  const params = currentFilters();
  // The API expects: west,south,east,north
  params.set(
    "bbox",
    [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()]
      .map((n) => n.toFixed(5))
      .join(",")
  );
  params.set("limit", FETCH_LIMIT);

  // If the user keeps panning, cancel the request that is now out of date.
  inflight?.abort();
  inflight = new AbortController();

  setStatus("Loading stations…");
  try {
    const res = await fetch(`/stations?${params}`, { signal: inflight.signal });
    if (!res.ok) throw new Error(`The API answered with status ${res.status}`);
    const data = await res.json();
    renderStations(data.features);

    const n = data.features.length;
    if (n === 0) {
      setStatus("No stations match here. Try zooming out or clearing the filters.");
    } else if (n >= FETCH_LIMIT) {
      setStatus(`Showing the first ${FETCH_LIMIT} stations. Zoom in to see all of them.`);
    } else {
      setStatus(`${n} station${n === 1 ? "" : "s"} in view.`);
    }
  } catch (err) {
    if (err.name === "AbortError") return; // replaced by a newer request, not an error
    console.error(err);
    setStatus("Could not load stations. Is the API running?", true);
  }
}

function renderStations(features) {
  cluster.clearLayers();
  markersById = new Map();

  const markers = features.map((feature) => {
    const p = feature.properties;
    const [lon, lat] = feature.geometry.coordinates; // GeoJSON is lon, lat
    const kw = maxPower(p.connectors);

    const marker = L.circleMarker([lat, lon], markerStyle(kw, p.id === selectedId));
    marker.kw = kw;
    marker.on("click", () => selectStation(feature));
    markersById.set(p.id, marker);
    return marker;
  });

  cluster.addLayers(markers);
}

// ---------- Selecting a station and the detail card ----------
function restyle(id) {
  const marker = markersById.get(id);
  if (marker) marker.setStyle(markerStyle(marker.kw, id === selectedId));
}

function selectStation(feature) {
  const previousId = selectedId;
  selectedId = feature.properties.id;
  restyle(previousId);
  restyle(selectedId);
  showDetail(feature);
  $("panel").scrollTo({ top: 0, behavior: "smooth" });
}

function clearSelection() {
  const previousId = selectedId;
  selectedId = null;
  restyle(previousId);
  $("detail").hidden = true;
}

function detailRow(label, value) {
  return [el("dt", { text: label }), el("dd", { text: value })];
}

function showDetail(feature) {
  const p = feature.properties;
  const [lon, lat] = feature.geometry.coordinates;

  const closeButton = el("button", {
    type: "button",
    class: "icon",
    "aria-label": "Close details",
    text: "×",
  });
  closeButton.addEventListener("click", clearSelection);

  const connectors = p.connectors.length
    ? el(
        "ul",
        { class: "connectors" },
        ...p.connectors.map((c) =>
          el("li", {
            text:
              `${c.type}${c.current ? ` (${c.current})` : ""}: ` +
              (c.power_kw != null ? `${c.power_kw} kW` : "power unknown"),
          })
        )
      )
    : el("p", { class: "muted", text: "No connector details in OpenStreetMap." });

  $("detail").replaceChildren(
    el("div", { class: "card-head" }, el("h2", { text: stationTitle(p) }), closeButton),
    el(
      "dl",
      {},
      ...detailRow("Operator", p.operator || "Unknown"),
      ...detailRow("Address", p.address || "Not tagged"),
      ...detailRow("Last updated", timeAgo(p.updated_at))
    ),
    el("h3", { text: "Connectors" }),
    connectors,
    el("p", { class: "note", text: "Availability estimate: coming in Phase 4." }),
    el("a", {
      href: `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=18/${lat}/${lon}`,
      target: "_blank",
      rel: "noopener",
      text: "View on OpenStreetMap",
    })
  );
  $("detail").hidden = false;
}

// ---------- "Near me" ----------
function showYou(lat, lon) {
  youMarker?.remove();
  youMarker = L.circleMarker([lat, lon], {
    radius: 8,
    color: "#ffffff",
    weight: 3,
    fillColor: "#1d6fd8",
    fillOpacity: 1,
    interactive: false,
  }).addTo(map);
}

async function loadNearest() {
  if (!lastPosition) return;
  const params = currentFilters();
  params.set("lat", lastPosition.lat);
  params.set("lon", lastPosition.lon);
  params.set("limit", 5);

  try {
    const res = await fetch(`/stations/nearest?${params}`);
    if (!res.ok) throw new Error(`The API answered with status ${res.status}`);
    const data = await res.json();
    renderNearest(data.features);
  } catch (err) {
    console.error(err);
    setStatus("Could not load the nearest chargers.", true);
  }
}

function renderNearest(features) {
  const list = $("nearest");
  list.replaceChildren();

  if (features.length === 0) {
    list.append(el("li", { class: "muted", text: "No matching chargers found." }));
  }

  for (const feature of features) {
    const p = feature.properties;
    const kw = maxPower(p.connectors);
    const meta = [formatDistance(p.distance_m), kw > 0 ? `${kw} kW` : ""]
      .filter(Boolean)
      .join(" · ");

    const button = el(
      "button",
      { type: "button", class: "list-item" },
      el("span", { class: "li-name", text: stationTitle(p) }),
      el("span", { class: "li-meta", text: meta })
    );
    button.addEventListener("click", () => {
      const [lon, lat] = feature.geometry.coordinates;
      map.setView([lat, lon], 17);
      selectStation(feature);
    });
    list.append(el("li", {}, button));
  }
  list.hidden = false;
}

function findNearMe() {
  const button = $("near-me");
  if (!("geolocation" in navigator)) {
    setStatus("Your browser does not support location.", true);
    return;
  }

  const done = () => {
    button.disabled = false;
    button.textContent = "Find chargers near me";
  };
  button.disabled = true;
  button.textContent = "Locating…";

  navigator.geolocation.getCurrentPosition(
    async (position) => {
      lastPosition = { lat: position.coords.latitude, lon: position.coords.longitude };
      showYou(lastPosition.lat, lastPosition.lon);
      map.setView([lastPosition.lat, lastPosition.lon], 15);
      await loadNearest();
      done();
    },
    (err) => {
      setStatus(
        err.code === 1
          ? "Location permission was denied. Allow it in your browser's site settings."
          : "Could not get your location.",
        true
      );
      done();
    },
    { timeout: 10000 }
  );
}

// ---------- Wiring ----------
const debouncedLoad = debounce(loadStations, DEBOUNCE_MS);

function onFiltersChanged() {
  loadStations();
  loadNearest(); // does nothing until "near me" has been used
}

map.on("moveend", debouncedLoad); // fires after every pan or zoom

$("f-connector").addEventListener("change", onFiltersChanged);
$("f-power").addEventListener("change", onFiltersChanged);
$("f-operator").addEventListener("input", debounce(onFiltersChanged, DEBOUNCE_MS));
$("f-reset").addEventListener("click", () => {
  $("f-connector").value = "";
  $("f-power").value = "";
  $("f-operator").value = "";
  onFiltersChanged();
});
$("near-me").addEventListener("click", findNearMe);

// Legend is built from POWER_CLASSES so the colours are defined in one place.
for (const c of POWER_CLASSES) {
  const dot = el("span", { class: "dot" });
  dot.style.background = c.colour;
  $("legend").append(el("li", {}, dot, el("span", { text: c.label })));
}

loadStations();

// ---------- Theme toggle ----------
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("theme-toggle").textContent = theme === "dark" ? "Light mode" : "Dark mode";
  try { localStorage.setItem("theme", theme); } catch (e) {}
}

$("theme-toggle").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});
applyTheme(document.documentElement.dataset.theme || "light");