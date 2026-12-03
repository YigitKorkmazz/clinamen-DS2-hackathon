// Dependency-free geographic overview. No sensor coordinates leave this page until
// a user follows an OpenStreetMap link. The overview remains usable without tiles.
// Public API: SensorMap.render(sensors, {sample: boolean}) -> HTML;
// SensorMap.mount(container) -> void (no initialization required for this SVG view).
(() => {
  "use strict";
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const coord = (value, limit) => typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= limit;
  const colors = ["#1e5f66", "#b5601c", "#6d5ba8", "#c0507a", "#3f78b5", "#6b8e3a", "#2c9aa8", "#a27a12"];
  const streetMap = (sensor) => `https://www.openstreetmap.org/?mlat=${sensor.lat}&mlon=${sensor.lon}#map=16/${sensor.lat}/${sensor.lon}`;
  const linkAttributes = 'target="_blank" rel="noopener noreferrer"';
  const degrees = (value, axis) => `${Math.abs(value).toFixed(3)}° ${axis === "lat" ? (value < 0 ? "S" : "N") : (value < 0 ? "W" : "E")}`;

  function render(sensors, { sample = false } = {}) {
    const all = Array.isArray(sensors) ? sensors : [];
    if (!all.length) return "";
    const valid = all.filter((sensor) => sensor && coord(sensor.lat, 90) && coord(sensor.lon, 180));
    const missing = all.length - valid.length;
    if (!valid.length) return '<p class="sensor-map__unavailable">Sensor locations are unavailable: no valid coordinates were provided.</p>';

    const width = 500, height = 300, left = 58, right = 22, top = 30, bottom = 32;
    const plotWidth = width - left - right, plotHeight = height - top - bottom;
    const lats = valid.map((sensor) => sensor.lat), lons = valid.map((sensor) => sensor.lon);
    const centerLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const centerLon = (Math.min(...lons) + Math.max(...lons)) / 2;
    // Compensate longitude scale for latitude; keep a minimum local extent for a
    // single point, and fit both axes without stretching relative positions.
    const cosLat = Math.max(0.01, Math.cos(centerLat * Math.PI / 180));
    let latSpan = Math.max(0.008, (Math.max(...lats) - Math.min(...lats)) * 1.35);
    let lonSpan = Math.max(0.008 / cosLat, (Math.max(...lons) - Math.min(...lons)) * 1.35);
    if (lonSpan * cosLat / latSpan < plotWidth / plotHeight) lonSpan = latSpan * plotWidth / plotHeight / cosLat;
    else latSpan = lonSpan * cosLat * plotHeight / plotWidth;
    latSpan = Math.min(180, latSpan);
    lonSpan = Math.min(360, lonSpan);
    const minLat = Math.max(-90, Math.min(centerLat - latSpan / 2, 90 - latSpan));
    const minLon = Math.max(-180, Math.min(centerLon - lonSpan / 2, 180 - lonSpan));
    const x = (lon) => left + (lon - minLon) / lonSpan * plotWidth;
    const y = (lat) => top + (1 - (lat - minLat) / latSpan) * plotHeight;
    const grid = [];
    for (let index = 0; index <= 3; index++) {
      const px = left + plotWidth * index / 3, py = top + plotHeight * index / 3;
      grid.push(`<line x1="${px}" x2="${px}" y1="${top}" y2="${height - bottom}"/><line x1="${left}" x2="${width - right}" y1="${py}" y2="${py}"/>`);
      grid.push(`<text x="${left - 7}" y="${py + 3}" text-anchor="end">${degrees(minLat + latSpan * (1 - index / 3), "lat")}</text>`);
      grid.push(`<text x="${px}" y="${height - 10}" text-anchor="${index === 0 ? "start" : index === 3 ? "end" : "middle"}">${degrees(minLon + lonSpan * index / 3, "lon")}</text>`);
    }
    const pins = valid.map((sensor, index) => {
      const color = colors[index % colors.length];
      const label = `${sensor.name || sensor.id} · ${sensor.lat.toFixed(4)}, ${sensor.lon.toFixed(4)}`;
      return `<a href="${streetMap(sensor)}" ${linkAttributes} aria-label="${escape(label)} — open street map"><title>${escape(label)}</title><circle class="sensor-map__pin-halo" cx="${x(sensor.lon)}" cy="${y(sensor.lat)}" r="14"/><circle class="sensor-map__pin" cx="${x(sensor.lon)}" cy="${y(sensor.lat)}" r="10" fill="${color}"/><text class="sensor-map__pin-number" x="${x(sensor.lon)}" y="${y(sensor.lat) + 4}" text-anchor="middle">${index + 1}</text></a>`;
    }).join("");
    const legend = valid.map((sensor, index) => `<li><a href="${streetMap(sensor)}" ${linkAttributes} aria-label="${escape(sensor.name || sensor.id)} — open street map in a new tab"><span class="sensor-map__key" style="--pin-color:${colors[index % colors.length]}">${index + 1}</span><span><span class="sensor-map__name">${escape(sensor.name || sensor.id)}</span><span class="sensor-map__coordinates">${escape(sensor.id)} · ${sensor.lat.toFixed(4)}, ${sensor.lon.toFixed(4)}</span></span><span class="sensor-map__external" aria-hidden="true">↗</span></a></li>`).join("");
    return `<figure class="sensor-map"><figcaption>Sensor locations${sample ? '<span class="sensor-map__sample">Invented sample locations</span>' : ""}</figcaption><p class="sensor-map__caption">Coordinate overview without a street basemap. Select a sensor to open its street map in a new tab.</p><div class="sensor-map__layout"><svg class="sensor-map__canvas" viewBox="0 0 ${width} ${height}" role="img" aria-label="Geographic coordinate overview of ${valid.length} sensor${valid.length === 1 ? "" : "s"}, north at the top"><rect class="sensor-map__background" x="${left}" y="${top}" width="${plotWidth}" height="${plotHeight}" rx="7"/><g class="sensor-map__grid">${grid.join("")}</g><text class="sensor-map__north" x="${width - right}" y="17" text-anchor="end">N ↑</text>${pins}</svg><ul class="sensor-map__legend" aria-label="Sensors on the map">${legend}</ul></div>${missing ? `<p class="sensor-map__missing">${missing} sensor${missing === 1 ? " has" : "s have"} no valid coordinates and ${missing === 1 ? "is" : "are"} not plotted.</p>` : ""}</figure>`;
  }

  window.SensorMap = Object.freeze({ render, mount() {} });
})();
