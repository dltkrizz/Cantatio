/* Cantatio Web Audio Synth & GPU 60-144 FPS Falling Notes Engine */
(() => {
  const BLACK_PC = new Set([1, 3, 6, 8, 10]);
  const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
  const COLOR_INK = "#121a2b";
  const COLOR_LOW = "#b095ff";
  const COLOR_HIGH = "#51d5c5";
  const GRADE_COLORS = { Perfect: "#62ead2", Good: "#ffd075", Miss: "#ff859a" };

  function pitchName(midi) {
    return `${NOTE_NAMES[((midi % 12) + 12) % 12]}${Math.floor(midi / 12) - 1}`;
  }

  function midiToFreq(midi) {
    return 440 * Math.pow(2, (midi - 69) / 12);
  }

  class WebPianoSynth {
    constructor() {
      this.ctx = null;
      this.activeVoices = new Map();
      this.guideNodes = [];
    }

    ensure() {
      if (!this.ctx) {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        this.ctx = new AudioCtx({ latencyHint: "interactive" });
      }
      if (this.ctx.state === "suspended") this.ctx.resume();
      return this.ctx;
    }

    press(pitch, velocity = 0.8) {
      const ctx = this.ensure();
      this.release(pitch);
      const now = ctx.currentTime;
      const freq = midiToFreq(pitch);

      const gain = ctx.createGain();
      const peak = Math.min(0.28, 0.24 * Math.max(0.2, velocity));
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.linearRampToValueAtTime(peak, now + 0.008);
      gain.gain.exponentialRampToValueAtTime(peak * 0.45, now + 0.35);
      gain.gain.exponentialRampToValueAtTime(0.0008, now + 2.2);

      const osc1 = ctx.createOscillator();
      osc1.type = "triangle";
      osc1.frequency.setValueAtTime(freq, now);

      const osc2 = ctx.createOscillator();
      osc2.type = "sine";
      osc2.frequency.setValueAtTime(freq * 2, now);
      const g2 = ctx.createGain();
      g2.gain.value = 0.26;

      osc1.connect(gain);
      osc2.connect(g2);
      g2.connect(gain);
      gain.connect(ctx.destination);

      osc1.start(now);
      osc2.start(now);
      osc1.stop(now + 2.3);
      osc2.stop(now + 2.3);

      this.activeVoices.set(pitch, { gain, osc1, osc2 });
    }

    release(pitch) {
      const voice = this.activeVoices.get(pitch);
      if (!voice || !this.ctx) return;
      this.activeVoices.delete(pitch);
      const now = this.ctx.currentTime;
      try {
        voice.gain.gain.cancelScheduledValues(now);
        voice.gain.gain.setValueAtTime(Math.max(0.0001, voice.gain.gain.value), now);
        voice.gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.09);
        voice.osc1.stop(now + 0.1);
        voice.osc2.stop(now + 0.1);
      } catch (_) {}
    }

    releaseAll() {
      for (const pitch of Array.from(this.activeVoices.keys())) this.release(pitch);
    }

    playClick(volume = 0.45, accent = false) {
      if (volume <= 0.001) return;
      const ctx = this.ensure();
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(accent ? 1760 : 1320, now);
      gain.gain.setValueAtTime(0.32 * volume, now);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.042);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.045);
    }

    playGuideNote(pitch, durationSec, volume = 0.7) {
      if (volume <= 0.001) return;
      const ctx = this.ensure();
      const now = ctx.currentTime;
      const dur = Math.max(0.06, Math.min(4.0, durationSec));
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(midiToFreq(pitch), now);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.linearRampToValueAtTime(0.08 * volume, now + 0.012);
      gain.gain.setValueAtTime(0.07 * volume, now + Math.max(0.015, dur - 0.025));
      gain.gain.exponentialRampToValueAtTime(0.0001, now + dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + dur + 0.02);
      this.guideNodes.push(osc);
      osc.onended = () => {
        const idx = this.guideNodes.indexOf(osc);
        if (idx >= 0) this.guideNodes.splice(idx, 1);
      };
    }

    stopGuides() {
      for (const node of this.guideNodes) {
        try { node.stop(); } catch (_) {}
      }
      this.guideNodes.length = 0;
    }
  }

  class RhythmPerformance {
    constructor(notes, endQuarter, bpm, quartersPerBeat, toleranceMs, bars) {
      this.perfectWindow = 0.05;
      this.goodWindow = toleranceMs / 1000;
      this.secondsPerQuarter = 60 / bpm;
      this.bars = bars;
      this.barIndex = 0;
      this.endQuarter = endQuarter;
      this.beatUnit = quartersPerBeat;
      const first = bars[0];
      const unit = quartersPerBeat || 4 / first.beat_type;
      this.period = this.secondsPerQuarter * unit;
      this.countIn = Math.ceil(first.beats * 4 / first.beat_type / unit);

      const durations = new Map();
      for (const [q, d, p] of notes) {
        const key = `${q}:${p}`;
        const prev = durations.get(key);
        if (!prev || d > prev.d) durations.set(key, { q, d, p });
      }
      this.notes = Array.from(durations.values())
        .sort((a, b) => a.q - b.q || a.p - b.p)
        .map(({ q, d, p }) => ({
          start: q * this.secondsPerQuarter,
          end: (q + d) * this.secondsPerQuarter,
          pitch: p,
          grade: null,
        }));
      const lastEnd = this.notes.reduce((m, n) => Math.max(m, n.end), 0);
      const lastStart = this.notes.length ? this.notes[this.notes.length - 1].start : 0;
      this.end = Math.max(endQuarter * this.secondsPerQuarter, lastEnd, lastStart + this.goodWindow);
      this.counts = { Perfect: 0, Good: 0, Miss: 0 };
      this.wrongAt = new Map();
      this.expired = 0;
    }

    positionAt(now) {
      if (now < 0) {
        const beat = Math.floor(now / this.period);
        return { written: 0, click: beat * this.period, accent: beat === -this.countIn };
      }
      const q = now / this.secondsPerQuarter;
      while (this.barIndex + 1 < this.bars.length && this.bars[this.barIndex + 1].start <= q + 1e-9) {
        this.barIndex++;
      }
      const bar = this.bars[this.barIndex];
      const end = this.bars[this.barIndex + 1]?.start ?? this.endQuarter;
      const step = this.beatUnit || 4 / bar.beat_type;
      // Count a partial opening bar back from the first full downbeat.
      const offset = bar.pickup ? (end - bar.start) % step : 0;
      const beat = Math.floor((q - bar.start - offset + 1e-9) / step);
      const click = bar.start + offset + beat * step;
      return {
        written: bar.written + q - bar.start,
        click: beat >= 0 && click < end - 1e-9 ? click * this.secondsPerQuarter : -Infinity,
        accent: beat === 0 && !bar.pickup,
      };
    }

    expire(now) {
      const fb = [];
      while (this.expired < this.notes.length && this.notes[this.expired].start + this.goodWindow + 1e-9 < now) {
        const item = this.notes[this.expired++];
        if (item.grade !== null) continue;
        item.grade = "Miss";
        const wrongs = this.wrongAt.get(item.start) || 0;
        if (wrongs > 0) {
          this.wrongAt.set(item.start, wrongs - 1);
        } else {
          this.counts.Miss += 1;
          fb.push({ pitch: item.pitch, grade: "Miss" });
        }
      }
      return fb;
    }

    press(pitch, when) {
      if (when < -this.goodWindow || when > this.end) return [];
      const fb = this.expire(when);
      const lo = when - this.goodWindow - 1e-9;
      const hi = when + this.goodWindow + 1e-9;
      const pending = [];
      for (let i = this.expired; i < this.notes.length; i++) {
        const n = this.notes[i];
        if (n.start > hi) break;
        if (n.start >= lo && n.grade === null) pending.push(i);
      }
      const matches = pending.filter((i) => this.notes[i].pitch === pitch);
      let grade;
      if (matches.length) {
        let best = matches[0];
        let bestErr = Math.abs(this.notes[best].start - when);
        for (let k = 1; k < matches.length; k++) {
          const err = Math.abs(this.notes[matches[k]].start - when);
          if (err < bestErr) { best = matches[k]; bestErr = err; }
        }
        grade = bestErr <= this.perfectWindow + 1e-9 ? "Perfect" : "Good";
        this.notes[best].grade = grade;
      } else {
        grade = "Miss";
        if (pending.length) {
          let nearest = pending[0];
          let nearestErr = Math.abs(this.notes[nearest].start - when);
          for (let k = 1; k < pending.length; k++) {
            const err = Math.abs(this.notes[pending[k]].start - when);
            if (err < nearestErr) { nearest = pending[k]; nearestErr = err; }
          }
          const key = this.notes[nearest].start;
          this.wrongAt.set(key, (this.wrongAt.get(key) || 0) + 1);
        }
      }
      this.counts[grade] += 1;
      fb.push({ pitch, grade });
      return fb;
    }
  }

  class FallingNotesController {
    constructor(synth, api) {
      this.synth = synth;
      this.api = api;
      this.sheet = null;
      this.game = null;
      this.running = false;
      this.rafId = null;
      this.originSec = 0;
      this.held = new Set();
      this.feedback = [];
      this.guideIndex = 0;
      this.currentSystemIndex = -1;
      this.keyLayout = new Map();
      this.pitches = [];
      this.keyLineY = 0;
      this.barWidth = 10;
      this.activePointers = new Map(); // pointerId -> pitch (multi-touch / mouse piano!)

      this.elTitle = document.getElementById("fallingTitle");
      this.elStart = document.getElementById("btnFallingStart");
      this.elStop = document.getElementById("btnFallingStop");
      this.elBpm = document.getElementById("fallBpm");
      this.elBeatUnit = document.getElementById("fallBeatUnit");
      this.elTolerance = document.getElementById("fallTolerance");
      this.elDevice = document.getElementById("fallDevice");
      this.elRefresh = document.getElementById("btnFallRefresh");
      this.elMetroVol = document.getElementById("fallMetroVol");
      this.elPlaySound = document.getElementById("chkFallSound");
      this.elBacking = document.getElementById("chkFallBacking");
      this.elBackingVol = document.getElementById("fallBackingVol");
      this.elStatus = document.getElementById("fallStatus");
      this.elCountIn = document.getElementById("fallCountInBadge");
      this.elScoreStrip = document.getElementById("fallScoreStrip");
      this.elScoreViewport = document.getElementById("fallScoreViewport");
      this.elScoreCursor = document.getElementById("fallScoreCursor");
      this.canvas = document.getElementById("fallCanvas");
      this.ctx = this.canvas.getContext("2d", { alpha: false });
      this.elResults = document.getElementById("fallResults");
      this.elStatP = document.getElementById("statPerfect");
      this.elStatG = document.getElementById("statGood");
      this.elStatM = document.getElementById("statMiss");

      this._bindUI();
      this._resizeObserver = new ResizeObserver(() => {
        this._resizeCanvas();
        if (this.sheet) this._renderSystem(Math.max(0, this.currentSystemIndex), true);
        if (!this.running) this._drawIdle();
      });
      this._resizeObserver.observe(this.canvas.parentElement);
    }

    _bindUI() {
      this.elStart.addEventListener("click", () => this.start());
      this.elStop.addEventListener("click", () => this.stop());
      document.getElementById("btnFallBpmDown").addEventListener("click", () => this._stepBpm(-5));
      document.getElementById("btnFallBpmUp").addEventListener("click", () => this._stepBpm(5));
      this.elRefresh.addEventListener("click", () => this.scanDevices());
      document.getElementById("btnFallAgain").addEventListener("click", () => this.start());
      this.elDevice.addEventListener("change", () => this._updateDeviceHint());
      this._bindCanvasTouch();
    }

    _pitchAtPoint(x, y) {
      if (y < this.keyLineY - 12) return null;
      const blackH = (this.canvasH - this.keyLineY) * 0.64;
      if (y <= this.keyLineY + blackH) {
        for (const p of this.pitches) {
          const kl = this.keyLayout.get(p);
          if (kl && kl.black && x >= kl.left - 2 && x <= kl.right + 2) return p;
        }
      }
      for (const p of this.pitches) {
        const kl = this.keyLayout.get(p);
        if (kl && !kl.black && x >= kl.left && x <= kl.right) return p;
      }
      return null;
    }

    _bindCanvasTouch() {
      const releasePointer = (id) => {
        const prev = this.activePointers.get(id);
        if (prev !== undefined) {
          this.activePointers.delete(id);
          if (!Array.from(this.activePointers.values()).includes(prev)) {
            this.handleNoteInput("note_off", prev, 0);
          }
        }
      };

      this.canvas.addEventListener("pointerdown", (e) => {
        const rect = this.canvas.getBoundingClientRect();
        const pitch = this._pitchAtPoint(e.clientX - rect.left, e.clientY - rect.top);
        if (pitch === null) return;
        e.preventDefault();
        try { this.canvas.setPointerCapture(e.pointerId); } catch (_) {}
        this.activePointers.set(e.pointerId, pitch);
        this.handleNoteInput("note_on", pitch, 96);
      });

      this.canvas.addEventListener("pointermove", (e) => {
        if (!this.activePointers.has(e.pointerId)) return;
        const rect = this.canvas.getBoundingClientRect();
        const pitch = this._pitchAtPoint(e.clientX - rect.left, e.clientY - rect.top);
        const prev = this.activePointers.get(e.pointerId);
        if (pitch === prev) return;
        releasePointer(e.pointerId);
        if (pitch !== null) {
          this.activePointers.set(e.pointerId, pitch);
          this.handleNoteInput("note_on", pitch, 92);
        }
      });

      this.canvas.addEventListener("pointerup", (e) => releasePointer(e.pointerId));
      this.canvas.addEventListener("pointercancel", (e) => releasePointer(e.pointerId));
    }

    _stepBpm(delta) {
      let v = parseFloat(this.elBpm.value) || 100;
      this.elBpm.value = String(Math.round(Math.max(20, Math.min(400, v + delta))));
    }

    loadSheet(sheet) {
      this.stop(true);
      this.sheet = sheet;
      this.elTitle.textContent = sheet.title || "Untitled score";
      const defaultTempo = sheet.tempos && sheet.tempos.length ? Math.round(sheet.tempos[0][1]) : 120;
      this.elBpm.value = String(defaultTempo);

      const notes = sheet.practice?.notes || [];
      let low = 21, high = 108;
      for (const [, , pitch] of notes) {
        low = Math.min(low, pitch);
        high = Math.max(high, pitch);
      }
      const startP = low - (BLACK_PC.has(((low % 12) + 12) % 12) ? 1 : 0);
      const endP = high + (BLACK_PC.has(((high % 12) + 12) % 12) ? 1 : 0);
      this.pitches = [];
      for (let p = startP; p <= endP; p++) this.pitches.push(p);

      this.currentSystemIndex = -1;
      this._loadedStripPage = -1;
      this._resizeCanvas();
      this._renderSystem(0, true);
      this._updateStats({ Perfect: 0, Good: 0, Miss: 0 });
      this.elResults.classList.add("hidden");
      this._drawIdle();
      requestAnimationFrame(() => {
        this._resizeCanvas();
        this._renderSystem(Math.max(0, this.currentSystemIndex), true);
        if (!this.running) this._drawIdle();
      });
      this.scanDevices();
    }

    async scanDevices() {
      const prev = this.elDevice.value;
      const res = await this.api("/api/devices?input_type=midi");
      const ports = (res.devices || []).map((d) => d.label);
      this.elDevice.innerHTML = "";
      for (const name of [...ports, "Computer keyboard", "No MIDI input"]) {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        this.elDevice.appendChild(opt);
      }
      if ([...ports, "Computer keyboard", "No MIDI input"].includes(prev)) this.elDevice.value = prev;
      else this.elDevice.value = ports.length ? ports[0] : "Computer keyboard";
      this._updateDeviceHint();
    }

    _updateDeviceHint() {
      const dev = this.elDevice.value;
      if (dev === "Computer keyboard") {
        this.elStatus.textContent = "A S D F G H J K: white keys | W E T Y U: black keys | Z / X: octave — Press Start to play.";
      } else if (dev === "No MIDI input") {
        this.elStatus.textContent = "Watch mode — Press Start to follow the score, or choose Computer keyboard to play.";
      } else {
        this.elStatus.textContent = `MIDI ready (${dev}) — Press Start to play.`;
      }
    }

    _resizeCanvas() {
      const wrap = this.canvas.parentElement;
      if (!wrap) return;
      const rect = wrap.getBoundingClientRect();
      if (rect.width < 10 || rect.height < 10) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.canvasW = rect.width;
      this.canvasH = rect.height;
      this.canvas.width = Math.round(rect.width * dpr);
      this.canvas.height = Math.round(rect.height * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this._computeKeyLayout();
    }

    _computeKeyLayout() {
      this.keyLayout.clear();
      if (!this.pitches.length || !this.canvasW) return;
      const whiteCount = this.pitches.filter((p) => !BLACK_PC.has(((p % 12) + 12) % 12)).length;
      const whiteW = this.canvasW / Math.max(1, whiteCount);
      this.keyLineY = this.canvasH - Math.min(116, Math.max(58, this.canvasH * (window.innerWidth <= 860 ? 0.30 : 0.22)));
      this.barWidth = Math.max(3, whiteW * 0.58);
      let x = 0;
      for (const p of this.pitches) {
        const black = BLACK_PC.has(((p % 12) + 12) % 12);
        if (black) {
          this.keyLayout.set(p, { left: x - whiteW * 0.31, right: x + whiteW * 0.31, black: true });
        } else {
          this.keyLayout.set(p, { left: x, right: x + whiteW, black: false });
          x += whiteW;
        }
      }
    }

    _renderSystem(index, force = false) {
      if (!this.sheet) return;
      const systems = this.sheet.practice?.systems || [];
      if (!systems.length) { this.elScoreViewport.innerHTML = ""; return; }
      const clamped = Math.max(0, Math.min(index, systems.length - 1));
      if (!force && clamped === this.currentSystemIndex) return;
      this.currentSystemIndex = clamped;

      const sys = systems[clamped];
      const page = this.sheet.pages[sys.page];
      if (!page) return;
      const stripRect = this.elScoreStrip.getBoundingClientRect();
      const sw = Math.max(200, stripRect.width);
      const sh = Math.max(120, stripRect.height);

      const [x1, y1, x2, y2] = sys.bounds;
      const padX = 28, padY = 44;
      const cropL = Math.max(0, x1 - padX);
      const cropT = Math.max(0, y1 - padY);
      const cropW = Math.min(page.width, x2 + padX) - cropL;
      const cropH = Math.min(page.height, y2 + padY) - cropT;

      const scale = Math.min((sw - 28) / Math.max(1, cropW), (sh - 20) / Math.max(1, cropH), 2.3);
      const offsetX = (sw - cropW * scale) / 2;
      const offsetY = (sh - cropH * scale) / 2;

      if (this._loadedStripPage !== sys.page || !this.elScoreViewport.firstChild) {
        this.elScoreViewport.innerHTML = page.svg;
        this._loadedStripPage = sys.page;
        const svgEl = this.elScoreViewport.querySelector("svg");
        if (svgEl) {
          svgEl.style.width = `${page.width}px`;
          svgEl.style.height = `${page.height}px`;
        }
      }
      const svgEl = this.elScoreViewport.querySelector("svg");
      if (svgEl) {
        svgEl.style.transform = `translate3d(${offsetX - cropL * scale}px, ${offsetY - cropT * scale}px, 0) scale(${scale})`;
      }

      const endQ = clamped + 1 < systems.length ? systems[clamped + 1].start : this.sheet.practice.written_end;
      const anchorMap = new Map(sys.anchors || []);
      if (!anchorMap.has(endQ)) anchorMap.set(endQ, x2);
      const sortedAnchors = Array.from(anchorMap.entries()).sort((a, b) => a[0] - b[0]);
      this._stripLayout = { sortedAnchors, cropL, scale, offsetX };
    }

    _updateScoreStripCursor(quarter) {
      if (!this.sheet) return;
      const systems = this.sheet.practice?.systems || [];
      if (!systems.length) return;
      let idx = 0;
      for (let i = 0; i < systems.length; i++) {
        if (systems[i].start <= quarter + 1e-4) idx = i;
        else break;
      }
      this._renderSystem(idx);
      const layout = this._stripLayout;
      if (!layout || !layout.sortedAnchors.length) return;
      const anchors = layout.sortedAnchors;
      let j = 0;
      for (let k = 0; k < anchors.length; k++) {
        if (anchors[k][0] <= quarter) j = k;
        else break;
      }
      let x = anchors[j][1];
      if (j + 1 < anchors.length) {
        const [q0, x0] = anchors[j];
        const [q1, x1] = anchors[j + 1];
        x = x0 + (x1 - x0) * Math.max(0, Math.min(1, (quarter - q0) / Math.max(0.001, q1 - q0)));
      }
      this.elScoreCursor.style.transform = `translate3d(${layout.offsetX + (x - layout.cropL) * layout.scale}px, 0, 0)`;
    }

    async start() {
      if (!this.sheet || !this.sheet.practice?.notes?.length) {
        this.elStatus.textContent = "This score has no playable notes.";
        return;
      }
      this.stop(true);
      const bpm = parseFloat(this.elBpm.value);
      if (!Number.isFinite(bpm) || bpm < 20 || bpm > 400) {
        this.elStatus.textContent = "Enter a BPM from 20 to 400.";
        return;
      }
      const beatUnit = parseFloat(this.elBeatUnit.value) || null;
      const tolMs = parseInt(this.elTolerance.value, 10) || 140;

      const dev = this.elDevice.value;
      if (dev && dev !== "Computer keyboard" && dev !== "No MIDI input") {
        const res = await this.api("/api/midi/open", { method: "POST", body: { device: dev } });
        if (res.error) { this.elStatus.textContent = `MIDI error: ${res.error}`; return; }
      }

      this.synth.ensure();
      const { notes, end, bars } = this.sheet.practice;
      this.game = new RhythmPerformance(notes, end, bpm, beatUnit, tolMs, bars);
      this.originSec = performance.now() / 1000 + this.game.countIn * this.game.period + 0.12;
      this.held.clear();
      this.feedback = [];
      this.lastBeatTriggered = -Infinity;
      this.guideIndex = 0;
      this.running = true;
      this.elResults.classList.add("hidden");
      this.elStart.disabled = true;
      this.elStop.disabled = false;
      this._setControlsDisabled(true);
      this._updateStats(this.game.counts);
      this._loop();
    }

    stop(silent = false) {
      if (this.rafId !== null) { cancelAnimationFrame(this.rafId); this.rafId = null; }
      this.running = false;
      this.game = null;
      this.held.clear();
      this.synth.releaseAll();
      this.synth.stopGuides();
      this.api("/api/midi/close", { method: "POST", body: {} }).catch(() => {});
      this.elStart.disabled = false;
      this.elStop.disabled = true;
      this.elCountIn.classList.add("hidden");
      this._setControlsDisabled(false);
      if (!silent) {
        this.elStatus.textContent = "Stopped. Press Start to play from the beginning.";
        this._drawIdle();
      }
    }

    _setControlsDisabled(disabled) {
      this.elBpm.disabled = disabled;
      this.elBeatUnit.disabled = disabled;
      this.elTolerance.disabled = disabled;
      this.elDevice.disabled = disabled;
    }

    handleNoteInput(type, pitch, velocity = 80) {
      if (type === "note_on" && velocity > 0) {
        this.held.add(pitch);
        if (this.elPlaySound.checked) this.synth.press(pitch, velocity / 127);
        if (this.running && this.game) {
          const now = performance.now() / 1000 - this.originSec;
          for (const item of this.game.press(pitch, now)) {
            this.feedback.push({ at: now, pitch: item.pitch, grade: item.grade });
          }
          this._updateStats(this.game.counts);
        } else {
          this._drawIdle();
        }
      } else {
        this.held.delete(pitch);
        this.synth.release(pitch);
        if (!this.running) this._drawIdle();
      }
    }

    _updateStats(c) {
      this.elStatP.textContent = String(c.Perfect);
      this.elStatG.textContent = String(c.Good);
      this.elStatM.textContent = String(c.Miss);
    }

    _loop() {
      if (!this.running || !this.game) return;
      const now = performance.now() / 1000 - this.originSec;
      const game = this.game;

      const position = game.positionAt(now);
      if (position.click > this.lastBeatTriggered && position.click >= -game.countIn * game.period) {
        this.lastBeatTriggered = position.click;
        this.synth.playClick(parseFloat(this.elMetroVol.value) || 0, position.accent);
      }

      if (this.elBacking.checked && now >= 0) {
        const bVol = parseFloat(this.elBackingVol.value) || 0;
        while (this.guideIndex < game.notes.length && game.notes[this.guideIndex].start <= now + 0.015) {
          const n = game.notes[this.guideIndex++];
          if (now - n.start < 0.08) this.synth.playGuideNote(n.pitch, n.end - n.start, bVol);
        }
      } else if (now >= 0) {
        while (this.guideIndex < game.notes.length && game.notes[this.guideIndex].start <= now) this.guideIndex++;
      }

      const expired = game.expire(now);
      if (expired.length) {
        for (const item of expired) this.feedback.push({ at: now, pitch: item.pitch, grade: item.grade });
        this._updateStats(game.counts);
      }
      this.feedback = this.feedback.filter((f) => now - f.at < 0.6);

      if (now < 0) {
        const count = Math.min(game.countIn, Math.max(1, Math.ceil(-now / game.period)));
        this.elCountIn.textContent = String(count);
        this.elCountIn.classList.remove("hidden");
        this.elStatus.textContent = `Count in... ${count}`;
      } else {
        this.elCountIn.classList.add("hidden");
        this.elStatus.textContent = `Perfect: ${game.counts.Perfect}   •   Good: ${game.counts.Good}   •   Miss: ${game.counts.Miss}`;
      }

      this._updateScoreStripCursor(position.written);
      this._drawFrame(game, now);

      if (now > game.end) { this._finish(game.counts); return; }
      this.rafId = requestAnimationFrame(() => this._loop());
    }

    _finish(counts) {
      this.stop(true);
      document.getElementById("resPerfect").textContent = String(counts.Perfect);
      document.getElementById("resGood").textContent = String(counts.Good);
      document.getElementById("resMiss").textContent = String(counts.Miss);
      const total = counts.Perfect + counts.Good + counts.Miss;
      const pct = total ? Math.round(((counts.Perfect + counts.Good * 0.7) / total) * 100) : 100;
      document.getElementById("resAccuracy").textContent = `Accuracy: ${pct}%`;
      this.elStatus.textContent = "Performance complete!";
      this.elResults.classList.remove("hidden");
      this._drawIdle();
    }

    _drawIdle() { this._drawFrame(null, 0); }

    _drawFrame(game, now) {
      const ctx = this.ctx;
      const w = this.canvasW, h = this.canvasH;
      if (!w || !h) return;

      ctx.fillStyle = COLOR_INK;
      ctx.fillRect(0, 0, w, h);
      const lineY = this.keyLineY;

      ctx.strokeStyle = "rgba(84, 102, 140, 0.24)";
      ctx.lineWidth = 1;
      for (const p of this.pitches) {
        if (((p % 12) + 12) % 12 === 0) {
          const layout = this.keyLayout.get(p);
          if (layout) { ctx.beginPath(); ctx.moveTo(layout.left, 0); ctx.lineTo(layout.left, lineY); ctx.stroke(); }
        }
      }

      if (game) {
        const lookahead = 4 * game.secondsPerQuarter;
        const halfBar = this.barWidth / 2;
        for (let i = 0; i < game.notes.length; i++) {
          const n = game.notes[i];
          if (n.end < now - 0.05) continue;
          if (n.start > now + lookahead) break;
          const kl = this.keyLayout.get(n.pitch);
          if (!kl) continue;
          const bottom = Math.min(lineY - 2, lineY * (1 - (n.start - now) / lookahead));
          if (bottom <= 0) continue;
          const top = Math.max(0, Math.min(bottom - 5, lineY * (1 - (n.end - now) / lookahead) + 1));
          const cx = (kl.left + kl.right) / 2;
          ctx.fillStyle = n.grade ? GRADE_COLORS[n.grade] : (n.pitch >= 60 ? COLOR_HIGH : COLOR_LOW);
          ctx.beginPath();
          ctx.roundRect(cx - halfBar, top, this.barWidth, Math.max(4, bottom - top), 4);
          ctx.fill();
        }
      }

      ctx.fillStyle = COLOR_HIGH;
      ctx.fillRect(0, lineY - 1, w, 2.5);

      for (const p of this.pitches) {
        const kl = this.keyLayout.get(p);
        if (!kl || kl.black) continue;
        const pressed = this.held.has(p);
        ctx.fillStyle = pressed ? (p >= 60 ? COLOR_HIGH : COLOR_LOW) : "#f1f4f8";
        ctx.fillRect(kl.left + 0.5, lineY + 1, kl.right - kl.left - 1, h - lineY - 1);
        if (((p % 12) + 12) % 12 === 0) {
          ctx.fillStyle = pressed ? "#0f1323" : "#64748b";
          ctx.font = "700 9px 'Roboto Slab', sans-serif";
          ctx.textAlign = "center";
          ctx.fillText(pitchName(p), (kl.left + kl.right) / 2, h - 6);
        }
      }

      const blackH = (h - lineY) * 0.62;
      for (const p of this.pitches) {
        const kl = this.keyLayout.get(p);
        if (!kl || !kl.black) continue;
        const pressed = this.held.has(p);
        ctx.fillStyle = pressed ? (p >= 60 ? COLOR_HIGH : COLOR_LOW) : "#242f45";
        ctx.beginPath();
        ctx.roundRect(kl.left, lineY + 1, kl.right - kl.left, blackH, [0, 0, 3, 3]);
        ctx.fill();
        ctx.strokeStyle = COLOR_INK;
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      if (this.feedback.length) {
        ctx.font = "700 13px 'Roboto Slab', sans-serif";
        ctx.textAlign = "center";
        for (let idx = 0; idx < this.feedback.length; idx++) {
          const f = this.feedback[idx];
          const kl = this.keyLayout.get(f.pitch);
          if (!kl) continue;
          const age = Math.max(0, now - f.at);
          ctx.save();
          ctx.globalAlpha = Math.max(0, 1 - age / 0.6);
          ctx.fillStyle = GRADE_COLORS[f.grade] || "#ffffff";
          ctx.fillText(f.grade, Math.min(Math.max(36, (kl.left + kl.right) / 2), w - 36), lineY - 18 - age * 46 - (idx % 3) * 14);
          ctx.restore();
        }
      }
    }
  }

  window.CantatioAudio = { WebPianoSynth, FallingNotesController, pitchName };
})();
