const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const sensors = [
  {id: '1', name: '<img src=x onerror=alert(1)>', lat: 0, lon: 0},
  {id: '2', name: 'Krog', lat: 46.639, lon: 16.134},
  {id: '3', name: 'Missing', lat: null, lon: null},
];
const calls = {maps: [], markers: [], tiles: [], observers: []};
class Observer {
  constructor(callback) { this.callback = callback; calls.observers.push(this); }
  observe(host) { this.host = host; }
  disconnect() { this.disconnected = true; }
  show() { this.callback([{isIntersecting: true}]); }
}
const L = {
  map(host, options) {
    const map = {host, options, attributionControl: {setPrefix() {}},
      fitBounds(bounds) { this.bounds = bounds; }, setView(point) { this.center = point; },
      remove() { this.removed = true; }, invalidateSize() {}};
    calls.maps.push(map); return map;
  },
  tileLayer(url, options) {
    const tile = {url, options, events: {}, on(type, fn) { this.events[type] = fn; return this; }, addTo() {}};
    calls.tiles.push(tile); return tile;
  },
  marker(point, options) {
    const marker = {point, options, addTo() { return this; },
      bindPopup(html) { this.popup = html; }, getLatLng() { return point; }};
    calls.markers.push(marker); return marker;
  },
  divIcon(options) { return options; },
  featureGroup(markers) { return {getBounds: () => markers.map(m => m.point)}; },
};
const context = {window: {L, IntersectionObserver: Observer}, IntersectionObserver: Observer};
vm.createContext(context);
vm.runInContext(fs.readFileSync('app/static/sensor-map.js', 'utf8'), context);
const api = context.window.SensorMap;
const html = api.render(sensors);
assert.match(html, /Street map with 2 sensors/);
assert.match(html, /1 sensor has no valid coordinates/);
assert.doesNotMatch(html, /<img src=x|sample locations|class="origin/);
assert.match(html, /target="_blank" rel="noopener noreferrer"/);
assert.equal(api.render([]), '');
assert.match(api.render([{lat: NaN, lon: 0}]), /no valid coordinates/);
const status = {hidden: true};
const host = {dataset: {sensors: JSON.stringify(sensors.slice(0, 2))}, isConnected: true,
  parentElement: {querySelector: () => status}};
const container = {querySelectorAll: () => [host], contains: node => node === host};
api.mount(container); api.mount(container);
assert.equal(calls.maps.length, 0, 'offscreen history should not request tiles');
assert.equal(calls.observers.length, 1, 'mounting twice should not duplicate observers');
calls.observers[0].show();
assert.equal(calls.maps.length, 1);
assert.deepEqual(JSON.parse(JSON.stringify(calls.maps[0].bounds)), [[0, 0], [46.639, 16.134]]);
assert.equal(calls.markers.length, 2, 'all valid sensors belong to the same map');
assert.doesNotMatch(calls.markers[0].popup, /<img src=x/);
assert.match(calls.markers[0].popup, /&lt;img/);
assert.match(calls.markers[1].popup, /target="_blank"/);
assert.equal(calls.tiles[0].url, 'https://tile.openstreetmap.org/{z}/{x}/{y}.png');
assert.match(calls.tiles[0].options.attribution, /OpenStreetMap/);
calls.tiles[0].events.tileerror(); assert.equal(status.hidden, false);
calls.tiles[0].events.tileload(); assert.equal(status.hidden, true);
api.destroy(container);
assert.equal(calls.maps[0].removed, true, 'chat rerender must release map listeners');
api.mount(container); api.destroy(container);
calls.observers[1].show();
assert.equal(calls.maps.length, 1, 'a discarded lazy callback must not create a map');
console.log('sensor map rendering, shared bounds, tile failure, lazy mounting and cleanup passed');
