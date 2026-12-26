// Exercise the actual WebView playback loop with a deterministic clock.
const assert = require("node:assert/strict");
const test = require("node:test");

global.window = {};
global.requestAnimationFrame = () => null;
require("./web/falling.js");

test("count-in, accents, backing track and score cursor follow repeated measures", async (t) => {
  let now = 0;
  t.mock.method(performance, "now", () => now * 1000);
  const clicks = [], guides = [], cursor = [];
  const panel = Object.create(window.CantatioAudio.FallingNotesController.prototype);
  const badge = { classList: { add() {}, remove() {} } };
  Object.assign(panel, {
    sheet: { practice: {
      notes: [0, 3, 5, 8].map(q => [q, 1, 60]),
      end: 11,
      bars: [
        { start: 0, written: 0, beats: 3, beat_type: 4 },
        { start: 3, written: 3, beats: 2, beat_type: 4 },
        { start: 5, written: 0, beats: 3, beat_type: 4 },
        { start: 8, written: 5, beats: 6, beat_type: 8 },
      ],
    } },
    synth: {
      ensure() {}, releaseAll() {}, stopGuides() {},
      playClick: (_, accent) => clicks.push([Math.round((now - panel.originSec) * 2) / 2, accent]),
      playGuideNote: () => guides.push(Math.round(now - panel.originSec)),
    },
    api: async () => ({}), held: new Set(), rafId: null,
    elStatus: {}, elStart: {}, elStop: {}, elCountIn: badge, elResults: badge,
    elMetroVol: { value: "0.5" }, elBpm: { value: "60" }, elBeatUnit: { value: "auto" },
    elTolerance: { value: "140" }, elDevice: { value: "No MIDI input" },
    elBacking: { checked: true }, elBackingVol: { value: "1" },
    _updateStats() {}, _drawFrame() {},
    _updateScoreStripCursor: q => cursor.push(q),
  });
  await panel.start();
  assert.equal(panel.elCountIn.textContent, "3");
  for (let tick = -30; tick < 110; tick++) {
    now = panel.originSec + tick / 10 + .001;
    panel._loop();
  }
  assert.deepEqual(clicks.filter(([, accent]) => accent).map(([time]) => time), [-3, 0, 3, 5, 8]);
  assert.deepEqual(clicks.slice(-6).map(([time]) => time), [8, 8.5, 9, 9.5, 10, 10.5]);
  assert.equal(clicks.length, 17);
  assert.deepEqual(guides, [0, 3, 5, 8]);
  assert.deepEqual([0, 3, 5, 8].map(q => Math.floor(cursor[31 + q * 10])), [0, 3, 0, 5]);
  assert.equal(panel.game.counts.Miss, 4);
});
