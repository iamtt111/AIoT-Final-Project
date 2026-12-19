// Run with Node to verify the browser geolocation failure path without a real device.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const html = fs.readFileSync('weather_data/templates/weather_data/itinerary_form.html', 'utf8');
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
function element(value = '') {
  return {value, textContent: '', handlers: {}, addEventListener(name, fn) { this.handlers[name] = fn; }, replaceChildren() {}, add() {}};
}
const fields = Object.fromEntries(['county', 'township', 'latitude', 'longitude', 'accuracy'].map(name => [name, element()]));
const locate = element();
const clear = element();
const status = element();
const box = {querySelector(selector) {
  if (selector === '.locate') return locate;
  if (selector === '.clear-location') return clear;
  if (selector === '.location-status') return status;
  return fields[selector.match(/-([a-z]+)"\]/)[1]];
}};
const elements = {'township-options': {textContent: '{}'}, 'add-segment': element()};
const document = {getElementById(id) { return elements[id]; }, querySelectorAll() { return [box]; }};
const navigator = {geolocation: {getCurrentPosition(success, failure) { failure(); }}};
vm.runInNewContext(script, {document, navigator, Option: function () {}});
fields.latitude.value = '24'; fields.longitude.value = '120'; fields.accuracy.value = '5';
locate.handlers.click();
assert.strictEqual(fields.latitude.value, '');
assert.strictEqual(fields.longitude.value, '');
assert.strictEqual(fields.accuracy.value, '');
assert.match(status.textContent, /定位遭拒絕或無法取得/);
