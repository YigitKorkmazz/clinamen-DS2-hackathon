// Leaflet is vendored locally; street tiles are requested from OpenStreetMap
// only when a map is near the viewport. No geocoding or location guessing.
(() => {
  "use strict";
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const coord = (value, limit) => typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= limit;
  const colors = ["#1e5f66", "#b5601c", "#6d5ba8", "#c0507a", "#3f78b5", "#6b8e3a", "#2c9aa8", "#a27a12"];
  const streetMap = (sensor) => `https://www.openstreetmap.org/?mlat=${sensor.lat}&mlon=${sensor.lon}#map=16/${sensor.lat}/${sensor.lon}`;
  const linkAttributes = 'target="_blank" rel="noopener noreferrer"';
  const maps = new Map();

  function render(sensors) {
    const all = Array.isArray(sensors) ? sensors : [];
    if (!all.length) return "";
    const valid = all.filter((sensor) => sensor && coord(sensor.lat, 90) && coord(sensor.lon, 180))
      .map(({ id, name, lat, lon }) => ({ id, name, lat, lon }));
    const missing = all.length - valid.length;
    if (!valid.length) return '<p class="sensor-map__unavailable">Sensor locations are unavailable: no valid coordinates were provided.</p>';
    const legend = valid.map((sensor, index) => `<li><a href="${streetMap(sensor)}" ${linkAttributes} aria-label="${escape(sensor.name || sensor.id)} — open street map in a new tab"><span class="sensor-map__key" style="--pin-color:${colors[index % colors.length]}">${index + 1}</span><span><span class="sensor-map__name">${escape(sensor.name || sensor.id)}</span><span class="sensor-map__coordinates">${escape(sensor.id)} · ${sensor.lat.toFixed(4)}, ${sensor.lon.toFixed(4)}</span></span><span class="sensor-map__external" aria-hidden="true">↗</span></a></li>`).join("");
    return `<figure class="sensor-map"><figcaption>Sensor locations</figcaption><p class="sensor-map__caption">Select a marker for details. Sensor links open the street map in a new tab.</p><div class="sensor-map__canvas" data-sensors="${escape(JSON.stringify(valid))}" role="region" aria-label="Street map with ${valid.length} sensor${valid.length === 1 ? "" : "s"}"></div><p class="sensor-map__status" role="status" hidden></p><ul class="sensor-map__legend" aria-label="Sensors on the map">${legend}</ul>${missing ? `<p class="sensor-map__missing">${missing} sensor${missing === 1 ? " has" : "s have"} no valid coordinates and ${missing === 1 ? "is" : "are"} not plotted.</p>` : ""}</figure>`;
  }

  function initialize(host, record) {
    if (record.disposed || record.map || !host.isConnected) return;
    const status = host.parentElement.querySelector('.sensor-map__status');
    const unavailable = () => {
      status.textContent = 'The street map could not load. You can still open sensors using the links below.';
      status.hidden = false;
    };
    if (!window.L) { unavailable(); return; }
    const sensors = JSON.parse(host.dataset.sensors);
    const L = window.L;
    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const map = record.map = L.map(host, {
      scrollWheelZoom: false, maxZoom: 19, zoomAnimation: !reducedMotion,
      fadeAnimation: !reducedMotion, markerZoomAnimation: !reducedMotion,
    });
    map.attributionControl.setPrefix(false);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
    });
    let loaded = 0;
    tiles.on('tileload', () => { loaded++; status.hidden = true; });
    tiles.on('tileerror', () => { if (!loaded) unavailable(); });
    tiles.addTo(map);
    const markers = sensors.map((sensor, index) => {
      const name = String(sensor.name || sensor.id);
      const marker = L.marker([sensor.lat, sensor.lon], {
        title: name, alt: `${name} — sensor details`,
        icon: L.divIcon({ className: 'sensor-map__marker', iconSize: [30, 30], iconAnchor: [15, 15],
          popupAnchor: [0, -18], html: `<span style="--pin-color:${colors[index % colors.length]}">${index + 1}</span>` }),
      }).addTo(map);
      // Dataset text is escaped before it reaches Leaflet's HTML popup renderer.
      marker.bindPopup(`<div class="sensor-map__popup"><strong>${escape(name)}</strong><p>${escape(sensor.id)} · ${sensor.lat.toFixed(4)}, ${sensor.lon.toFixed(4)}</p><a href="${streetMap(sensor)}" ${linkAttributes}>Open in OpenStreetMap ↗</a></div>`,
        { maxWidth: Math.max(140, Math.min(260, host.clientWidth - 52)), keepInView: true, autoPanPadding: [16, 16] });
      return marker;
    });
    if (markers.length === 1) map.setView(markers[0].getLatLng(), 14);
    else map.fitBounds(L.featureGroup(markers).getBounds(), { padding: [30, 30], maxZoom: 14, animate: false });
    if (window.ResizeObserver) {
      record.resize = new ResizeObserver(() => {
        map.invalidateSize({ pan: false });
        for (const marker of markers) {
          const popup = marker.getPopup();
          if (popup.isOpen()) {
            popup.options.maxWidth = Math.max(140, Math.min(260, host.clientWidth - 52));
            popup.update();
          }
        }
      });
      record.resize.observe(host);
    }
  }

  function mount(container) {
    container.querySelectorAll('.sensor-map__canvas').forEach((host) => {
      if (maps.has(host)) return;
      const record = { map: null, observer: null, resize: null, disposed: false };
      maps.set(host, record);
      if (window.IntersectionObserver) {
        record.observer = new IntersectionObserver((entries) => {
          if (entries.some((entry) => entry.isIntersecting)) {
            record.observer.disconnect();
            initialize(host, record);
          }
        }, { rootMargin: '200px 0px' });
        record.observer.observe(host);
      } else initialize(host, record);
    });
  }

  function destroy(container) {
    // Chat rendering replaces message nodes. Release Leaflet window listeners,
    // pending observers and tile requests before those nodes are removed.
    for (const [host, record] of maps) {
      if (!container.contains(host)) continue;
      record.disposed = true;
      record.observer?.disconnect();
      record.resize?.disconnect();
      record.map?.remove();
      maps.delete(host);
    }
  }

  window.SensorMap = Object.freeze({ render, mount, destroy });
})();
