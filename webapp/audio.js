/* Synthesised sound effects + generative background music (no asset files needed). */
(function () {
  let ctx = null, master = null, sfxGain = null, musGain = null;
  const S = { sfx: true, music: true };
  try { const v = JSON.parse(localStorage.getItem("ludo_audio") || "{}"); if (v.sfx === false) S.sfx = false; if (v.music === false) S.music = false; } catch (e) {}
  const save = () => { try { localStorage.setItem("ludo_audio", JSON.stringify(S)); } catch (e) {} };

  function init() {
    if (ctx) { if (ctx.state === "suspended") ctx.resume(); return; }
    const AC = window.AudioContext || window.webkitAudioContext; if (!AC) return;
    ctx = new AC(); master = ctx.createGain(); master.gain.value = 0.9; master.connect(ctx.destination);
    sfxGain = ctx.createGain(); sfxGain.gain.value = S.sfx ? 1 : 0; sfxGain.connect(master);
    musGain = ctx.createGain(); musGain.gain.value = S.music ? 0.16 : 0; musGain.connect(master);
    startMusic(); loadOverrides();
  }
  function tone(f, t0, dur, type, vol, dest, slide) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = type || "sine"; o.frequency.setValueAtTime(f, t0);
    if (slide) o.frequency.exponentialRampToValueAtTime(slide, t0 + dur);
    g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(vol, t0 + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    o.connect(g); g.connect(dest || sfxGain); o.start(t0); o.stop(t0 + dur + 0.05);
  }
  function noise(t0, dur, vol, freq) {
    const n = Math.floor(ctx.sampleRate * dur), b = ctx.createBuffer(1, n, ctx.sampleRate), d = b.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n);
    const s = ctx.createBufferSource(); s.buffer = b;
    const f = ctx.createBiquadFilter(); f.type = "bandpass"; f.frequency.value = freq || 1800; f.Q.value = 0.8;
    const g = ctx.createGain(); g.gain.value = vol; s.connect(f); f.connect(g); g.connect(sfxGain); s.start(t0);
  }
  // Optional real audio: drop mp3 files in webapp/sfx/ named like the effect (roll.mp3, win.mp3, ...) and music.mp3.
  const FILES = {}; let musicEl = null;
  function loadOverrides() {
    Object.keys(SFX).forEach(n => fetch("/app/sfx/" + n + ".mp3").then(r => r.ok && r.headers.get("content-type") !== "text/html" ? r.arrayBuffer() : null)
      .then(b => b && ctx.decodeAudioData(b)).then(buf => { if (buf) FILES[n] = buf; }).catch(() => {}));
    fetch("/app/sfx/music.mp3", { method: "HEAD" }).then(r => {
      if (!r.ok || (r.headers.get("content-type") || "").includes("html")) return;
      musicEl = new Audio("/app/sfx/music.mp3"); musicEl.loop = true; musicEl.volume = 0.35;
      clearInterval(mtimer); mtimer = 1; if (S.music) musicEl.play().catch(() => { musicEl = null; mtimer = null; startMusic(); });
    }).catch(() => {});
  }
  const SFX = {
    roll() { // wooden dice tumbling in a cup, then bouncing on the table
      const t = ctx.currentTime;
      const click = (at, v, f) => { noise(at, 0.035, v, f); tone(120 + Math.random() * 90, at, 0.06, "sine", v * 0.55, null, 55); };
      let at = t;
      for (let i = 0; i < 16; i++) { click(at, 0.22 + Math.random() * 0.22, 2200 + Math.random() * 2600); at += 0.028 + Math.random() * 0.03; }
      [0.1, 0.17, 0.26, 0.4, 0.62].forEach((gap, k) => { at += gap; click(at, 0.5 - k * 0.07, 1400 + k * 300); });
    },
    land() { const t = ctx.currentTime; tone(160, t, 0.14, "sine", 0.6, null, 70); noise(t, 0.05, 0.35, 2500); },
    step() { const t = ctx.currentTime; tone(520 + Math.random() * 40, t, 0.07, "triangle", 0.22); },
    out() { const t = ctx.currentTime; tone(440, t, 0.12, "square", 0.15); tone(660, t + 0.08, 0.16, "square", 0.15); tone(880, t + 0.16, 0.2, "square", 0.12); },
    capture() { const t = ctx.currentTime; tone(520, t, 0.35, "sawtooth", 0.25, null, 90); noise(t, 0.2, 0.4, 700); },
    home() { const t = ctx.currentTime; [523, 659, 784, 1047].forEach((f, i) => tone(f, t + i * 0.09, 0.28, "triangle", 0.28)); },
    win() { const t = ctx.currentTime; [523, 659, 784, 1047, 784, 1047, 1319].forEach((f, i) => tone(f, t + i * 0.12, 0.35, "triangle", 0.3)); },
    lose() { const t = ctx.currentTime; [392, 330, 262].forEach((f, i) => tone(f, t + i * 0.18, 0.4, "sine", 0.3)); },
    turn() { const t = ctx.currentTime; tone(880, t, 0.1, "sine", 0.3); tone(1320, t + 0.1, 0.14, "sine", 0.25); },
    tick() { const t = ctx.currentTime; tone(1000, t, 0.04, "square", 0.12); },
    pop() { const t = ctx.currentTime; tone(600, t, 0.1, "sine", 0.3, null, 1200); },
    deny() { const t = ctx.currentTime; tone(200, t, 0.18, "square", 0.2); },
    coin() { const t = ctx.currentTime; tone(988, t, 0.08, "square", 0.2); tone(1319, t + 0.07, 0.25, "square", 0.2); },
  };
  // generative lofi-ish loop: pentatonic arpeggio + soft pad
  let mtimer = null, step = 0;
  const SCALE = [0, 2, 4, 7, 9], BASE = 261.63;
  const PROG = [0, 5, 3, 4]; // semitone-ish degrees of pad roots (in scale steps)
  function note(deg, oct) { return BASE * Math.pow(2, (SCALE[((deg % 5) + 5) % 5] + 12 * (oct + Math.floor(deg / 5))) / 12); }
  function startMusic() {
    if (mtimer) return;
    const tempo = 0.28;
    let next = ctx.currentTime + 0.1;
    mtimer = setInterval(() => {
      while (next < ctx.currentTime + 0.6) {
        const bar = Math.floor(step / 8) % 4, root = PROG[bar];
        if (step % 8 === 0) { // pad chord
          [0, 2, 4].forEach(k => tone(note(root + k, -1), next, tempo * 8, "sine", 0.35, musGain));
          tone(note(root, -2), next, tempo * 4, "triangle", 0.4, musGain);
        }
        if (Math.random() < 0.8) {
          const d = root + [0, 2, 4, 5, 7][Math.floor(Math.random() * 5)];
          tone(note(d, 0), next, tempo * 1.6, "triangle", 0.28, musGain);
        }
        next += tempo; step++;
      }
    }, 150);
  }
  window.Snd = {
    S, init,
    p(name) { if (!S.sfx) return; init(); if (!ctx) return; if (FILES[name]) { const b = ctx.createBufferSource(); b.buffer = FILES[name]; b.connect(sfxGain); b.start(); return; } if (SFX[name]) try { SFX[name](); } catch (e) {} },
    setSfx(v) { S.sfx = v; save(); if (sfxGain) sfxGain.gain.value = v ? 1 : 0; if (v) this.p("pop"); },
    setMusic(v) { S.music = v; save(); init(); if (musicEl) { v ? musicEl.play().catch(() => {}) : musicEl.pause(); } if (musGain) musGain.gain.setTargetAtTime(v ? 0.16 : 0, ctx.currentTime, 0.15); },
  };
  ["pointerdown", "touchstart", "keydown"].forEach(e => window.addEventListener(e, init, { once: true, passive: true }));
})();
