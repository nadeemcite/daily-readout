/* Roz ka Akhbaar — edition interactivity (progress is local; wishes go to POST /api/wish). */
(() => {
  "use strict";
  const D = JSON.parse(document.getElementById("edition-data").textContent);
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const KEY = `readout:${D.date}`;
  const state = Object.assign(
    { done: {}, points: {}, found: [], quiz: {}, spot: {}, mega: {}, submitted: false },
    JSON.parse(localStorage.getItem(KEY) || "{}")
  );
  const save = () => localStorage.setItem(KEY, JSON.stringify(state));
  const words = (s) => (s.trim().match(/\S+/g) || []).length;
  const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ---------- scoring ---------- */
  const hasSunday = !!$("#sunday");
  const MAX = { word: 2, asked: 1, tech: 1, interview: 4, read: 2, ws: 4, quiz: 3, spot: 2, comic: 1, flashback: 1, sunday: D.mega.length };
  // Lite editions leave some sections out; only count what is on the page.
  const CARD = { word: "word", asked: "asked", tech: "tech", interview: "interview", read: "read", ws: "puzzles", quiz: "puzzles", spot: "puzzles", comic: "comic", flashback: "flashback", sunday: "sunday" };
  const maxTotal = Object.entries(MAX).reduce((a, [k, v]) => a + (document.getElementById(CARD[k]) ? v : 0), 0);
  $("#score-max").textContent = maxTotal;

  function setPoints(k, v) { state.points[k] = Math.round(v * 10) / 10; save(); refresh(); }
  function markDone(section) { state.done[section] = true; save(); refresh(); }
  function total() { return Math.round(Object.values(state.points).reduce((a, b) => a + b, 0) * 10) / 10; }

  function refresh() {
    const sections = $$("[data-check]").map((li) => li.dataset.check);
    let n = 0;
    sections.forEach((s) => {
      const ok = !!state.done[s];
      n += ok;
      $(`[data-check="${s}"]`).classList.toggle("ok", ok);
      const nav = $(`[data-nav="${s}"]`);
      if (nav) nav.classList.toggle("done", ok);
    });
    $("#progress-bar").style.width = `${(100 * n) / sections.length}%`;
    $("#score-now").textContent = total();
    $$("[data-mark]").forEach((b) => { if (b.tagName === "BUTTON") b.classList.toggle("is-done", !!state.done[b.dataset.mark]); });
  }

  $$("[data-mark]").forEach((b) => b.addEventListener("click", () => {
    const s = b.dataset.mark;
    if (!state.done[s]) { markDone(s); setPoints(s, MAX[s]); }
  }));

  /* ---------- nav highlight ---------- */
  // One active tab, picked from scroll position (cards that share a row have the same top,
  // so the first one wins instead of flickering). The tab strip only scrolls sideways and
  // only when the active tab changes, so it never moves the page while the reader scrolls.
  const navStrip = $(".secnav ul");
  const navLinks = $$(".secnav a");
  const navSections = navLinks.map((a) => document.getElementById(a.getAttribute("href").slice(1))).filter(Boolean);
  let activeId = null, navTick = false;
  function updateNav() {
    navTick = false;
    const probe = window.innerHeight * 0.4;
    const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
    let cur = navSections[0], best = -Infinity;
    for (const s of navSections) {
      const top = s.getBoundingClientRect().top;
      if (top <= probe && top > best) { best = top; cur = s; }
    }
    if (atBottom) cur = navSections[navSections.length - 1];
    if (!cur || cur.id === activeId) return;
    activeId = cur.id;
    navLinks.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === `#${activeId}`));
  }
  // Slide the tab strip only once the reader has stopped scrolling, and only if the active tab
  // is out of sight; moving it mid-scroll can interrupt momentum scrolling on phones.
  let idleTimer = 0;
  function revealActiveTab() {
    const act = $(".secnav a.active");
    if (!act || !navStrip) return;
    const l = act.offsetLeft, r = l + act.offsetWidth;
    if (l >= navStrip.scrollLeft && r <= navStrip.scrollLeft + navStrip.clientWidth) return;
    navStrip.scrollLeft = Math.max(0, l - (navStrip.clientWidth - act.offsetWidth) / 2);
  }
  window.addEventListener("scroll", () => {
    if (!navTick) { navTick = true; requestAnimationFrame(updateNav); }
    clearTimeout(idleTimer);
    idleTimer = setTimeout(revealActiveTab, 250);
  }, { passive: true });
  window.addEventListener("resize", updateNav);
  updateNav();
  revealActiveTab();

  /* ---------- curiosity inbox: POST /api/wish ---------- */
  const wishForm = $("#wish-form");
  if (wishForm) wishForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const box = $("#wish-text"), msg = $("#wish-msg"), btn = $("#wish-btn");
    const text = box.value.trim().replace(/\s+/g, " ");
    const prio = (wishForm.querySelector('input[name="priority"]:checked') || {}).value || "normal";
    const say = (t, err) => { msg.hidden = false; msg.textContent = t; msg.classList.toggle("err", !!err); };
    if (text.length < 3) { say("✏️ Type a wish first (at least 3 letters)!", true); return; }
    btn.disabled = true;
    try {
      const r = await fetch("/api/wish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, priority: prio }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) {
        box.value = "";
        say(`📬 Wish saved! It joins the queue (${j.queued} waiting) and shows up in a future edition, never today's.`);
        const st = $(".sticker-wish", $("#wish"));
        if (st) st.textContent = `${j.queued} wish${j.queued === 1 ? "" : "es"} in the queue`;
      } else say(`😕 ${j.error || "Could not save the wish."}`, true);
    } catch (e) {
      say("😕 Network problem: the wish was not saved. Try again in a bit.", true);
    } finally { btn.disabled = false; }
  });

  /* ---------- text-to-speech ---------- */
  const synth = window.speechSynthesis;
  function pickVoice() {
    const vs = synth ? synth.getVoices() : [];
    return vs.find((v) => /en-(IN|GB)/.test(v.lang) && /female|google|natural/i.test(v.name)) || vs.find((v) => /^en/.test(v.lang)) || null;
  }
  function speak(text, rate, btn, onWord) {
    if (!synth) { alert("Text-to-speech isn't supported in this browser."); return; }
    synth.cancel();
    $$(".speaking").forEach((b) => b.classList.remove("speaking"));
    const u = new SpeechSynthesisUtterance(text);
    u.rate = rate || 0.9; u.lang = "en-IN";
    const v = pickVoice(); if (v) u.voice = v;
    if (btn) { btn.classList.add("speaking"); u.onend = u.onerror = () => { btn.classList.remove("speaking"); if (onWord) onWord(-1); }; }
    if (onWord) u.onboundary = (ev) => { if (ev.name === "word" || ev.name === undefined) onWord(ev.charIndex); };
    synth.speak(u);
  }
  // Read-Aloud with the pre-built Phonon track: the voice reads a spoken script
  // ("sixty" for "60"); each display word belongs to a sentence with known start/end
  // times, and words inside a sentence share its time by their spoken length.
  const RA = D.readAudio;
  let raAudio = null, raFrame = 0;
  function playStory(btn) {
    const spans = $$("#story .w");
    const clear = () => spans.forEach((s) => s.classList.remove("reading"));
    if (!raAudio) {
      raAudio = new Audio(RA.src);
      raAudio.preload = "auto";
      const bySent = RA.sentences.map(() => []);
      RA.sentenceOf.forEach((si, wi) => bySent[si] && bySent[si].push(wi));
      let lit = -1;
      const follow = () => {
        const t = raAudio.currentTime;
        const si = RA.sentences.findIndex(([a, b]) => t >= a && t < b);
        let wi = -1;
        if (si >= 0) {
          const [a, b] = RA.sentences[si], ws = bySent[si];
          const total = ws.reduce((n, w) => n + RA.weights[w], 0);
          let pos = ((t - a) / (b - a)) * total;
          wi = ws[ws.length - 1];
          for (const w of ws) { pos -= RA.weights[w]; if (pos < 0) { wi = w; break; } }
        }
        if (wi !== lit) { if (lit >= 0) spans[lit].classList.remove("reading"); if (wi >= 0) spans[wi].classList.add("reading"); lit = wi; }
        if (!raAudio.paused) raFrame = requestAnimationFrame(follow);
      };
      raAudio.addEventListener("play", () => { $$(".speaking").forEach((x) => x.classList.remove("speaking")); btn.classList.add("speaking"); cancelAnimationFrame(raFrame); raFrame = requestAnimationFrame(follow); });
      raAudio.addEventListener("pause", () => { btn.classList.remove("speaking"); cancelAnimationFrame(raFrame); });
      raAudio.addEventListener("ended", () => { btn.classList.remove("speaking"); clear(); lit = -1; raAudio.currentTime = 0; });
      raAudio.addEventListener("error", () => { btn.classList.remove("speaking"); RA.broken = true; });
    }
    if (synth) synth.cancel();
    raAudio.play().catch(() => {});
  }
  $$(".btn-speak").forEach((b) => b.addEventListener("click", () => {
    if (raAudio && !raAudio.paused && b.dataset.sayEl === "story") { raAudio.pause(); return; }
    if (b.classList.contains("speaking")) { if (synth) synth.cancel(); b.classList.remove("speaking"); return; }
    if (raAudio && !raAudio.paused) raAudio.pause();
    if (b.dataset.sayEl === "story" && RA && !RA.broken) { playStory(b); return; }
    if (b.dataset.sayEl === "story") {
      const spans = $$("#story .w");
      const starts = []; let pos = 0;
      spans.forEach((s) => { starts.push(pos); pos += s.textContent.length + 1; });
      const text = spans.map((s) => s.textContent).join(" ");
      speak(text, parseFloat(b.dataset.rate), b, (ci) => {
        spans.forEach((s) => s.classList.remove("reading"));
        if (ci < 0) return;
        let i = starts.findIndex((st, k) => ci >= st && (k === starts.length - 1 || ci < starts[k + 1]));
        if (i >= 0) spans[i].classList.add("reading");
      });
    } else speak(b.dataset.say, parseFloat(b.dataset.rate), b);
  }));

  /* ---------- Word Wall sentence ---------- */
  const sent = $("#sentence");
  sent.addEventListener("input", () => { $("#sentence-count").textContent = `${words(sent.value)} words`; });
  $("#sentence-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const txt = sent.value.trim();
    const n = words(txt);
    const uses = new RegExp(`\\b${D.word}\\b`, "i").test(txt);
    const checks = [
      [uses, uses ? `Uses “${D.word}” ✔` : `Try to include the word “${D.word}”.`],
      [n >= 8, n >= 8 ? "Nice and full sentence ✔" : "Make it a bit longer — aim for 8+ words."],
      [/^[A-Z]/.test(txt) && /[.!?]$/.test(txt), /^[A-Z]/.test(txt) && /[.!?]$/.test(txt) ? "Capital letter and full stop ✔" : "Start with a capital and end with . ! or ?"],
    ];
    const pts = checks.filter((c) => c[0]).length * (MAX.word / 3);
    const fb = $("#sentence-feedback");
    fb.hidden = false;
    fb.innerHTML = `<b>${pts >= MAX.word ? "🌟 Shabaash!" : "👍 Good start!"}</b><ul>${checks.map((c) => `<li>${c[0] ? "✅" : "💡"} ${esc(c[1])}</li>`).join("")}</ul><p class="sample-note">Quick checks only — real model feedback arrives in P3.</p>`;
    if (uses) { markDone("word"); setPoints("word", pts); }
  });

  /* ---------- Tech Word: KV cache animation ---------- */
  (() => {
    if (!$("#kv")) return;
    const toks = D.tokens;
    const elT = $("#kv-tokens"), elK = $("#kv-k"), elV = $("#kv-v"), cap = $("#kv-caption");
    let step = 0, timer = null, naive = 0, cached = 0;
    const playBtn = $("#kv-play");
    function render() {
      elT.innerHTML = ""; elK.innerHTML = ""; elV.innerHTML = "";
      for (let i = 0; i < step; i++) {
        const now = i === step - 1;
        elT.insertAdjacentHTML("beforeend", `<span class="tok${now ? " now" : ""}">${esc(toks[i])}</span>`);
        elK.insertAdjacentHTML("beforeend", `<span class="cell-k ${now ? "fresh" : "reused"}">k${i + 1}</span>`);
        elV.insertAdjacentHTML("beforeend", `<span class="cell-v ${now ? "fresh" : "reused"}">v${i + 1}</span>`);
      }
      $("#kv-naive").textContent = naive; $("#kv-cached").textContent = cached;
    }
    const capDone = (n, c) => `Done! Without a cache: <b>${n}</b> K/V computations. With it: <b>${c}</b>. That's the speed-up. 🚀`;
    const capStep = (i) => i === 1
      ? `Token 1 “${esc(toks[0])}”: compute its key &amp; value, save them in the cache.`
      : `Token ${i} “${esc(toks[i - 1])}”: compute only <b>its own</b> k,v — reuse ${i - 1} from the cache, then attend over all ${i}.`;
    // Reserve the height of the tallest caption so the card never grows/shrinks mid-animation
    // (that shifted everything below it and made the page jump while scrolling).
    function fitCaption() {
      const probe = cap.cloneNode(false);
      probe.removeAttribute("id");
      probe.style.cssText = `position:absolute;visibility:hidden;width:${cap.clientWidth}px;min-height:0;margin:0`;
      cap.parentNode.appendChild(probe);
      const all = [cap.textContent, "Press play ▶", capDone(toks.length * (toks.length + 1) / 2, toks.length)];
      for (let i = 1; i <= toks.length; i++) all.push(capStep(i));
      let h = 0;
      for (const html of all) { probe.innerHTML = html; h = Math.max(h, probe.getBoundingClientRect().height); }
      probe.remove();
      cap.style.minHeight = `${Math.ceil(h)}px`;
    }
    fitCaption();
    let fitTimer = 0;
    window.addEventListener("resize", () => { clearTimeout(fitTimer); fitTimer = setTimeout(fitCaption, 150); });
    if (document.fonts) document.fonts.ready.then(fitCaption);
    function tick() {
      if (step >= toks.length) {
        cap.innerHTML = capDone(naive, cached);
        stop(); playBtn.textContent = "▶ Replay";
        if (!state.done.tech) { /* watching counts toward Got it, but doesn't auto-complete */ }
        return;
      }
      step++; naive += step; cached += 1;
      cap.innerHTML = capStep(step);
      render();
    }
    function stop() { clearInterval(timer); timer = null; playBtn.textContent = "▶ Play"; }
    function reset() { stop(); step = 0; naive = 0; cached = 0; render(); cap.textContent = "Press play ▶"; }
    playBtn.addEventListener("click", () => {
      if (timer) { stop(); return; }
      if (step >= toks.length) reset();
      playBtn.textContent = "⏸ Pause"; tick(); timer = setInterval(tick, 2600);
    });
    $("#kv-reset").addEventListener("click", reset);
    // autoplay once when scrolled into view
    const once = new IntersectionObserver((es) => {
      if (es[0].isIntersecting && !timer && step === 0 && !matchMedia("(prefers-reduced-motion: reduce)").matches) { playBtn.click(); once.disconnect(); }
    }, { threshold: 0.6 });
    once.observe($("#kv"));
  })();

  /* ---------- Tech Word: generic step-through animation ---------- */
  (() => {
    const stage = $("#steps");
    if (!stage) return;
    const steps = D.steps, chips = $$(".step-chip", stage), cap = $("#steps-caption"), playBtn = $("#steps-play");
    let i = -1, timer = null;
    const capFor = (k) => `<b>${k + 1}. ${esc(steps[k].label)}</b> ${esc(steps[k].caption)}`;
    function fit() {
      const probe = cap.cloneNode(false);
      probe.removeAttribute("id");
      probe.style.cssText = `position:absolute;visibility:hidden;width:${cap.clientWidth}px;min-height:0;margin:0`;
      cap.parentNode.appendChild(probe);
      let h = 0;
      for (const html of ["Press play ▶", ...steps.map((_, k) => capFor(k))]) { probe.innerHTML = html; h = Math.max(h, probe.getBoundingClientRect().height); }
      probe.remove();
      cap.style.minHeight = `${Math.ceil(h)}px`;
    }
    fit();
    window.addEventListener("resize", () => setTimeout(fit, 150));
    if (document.fonts) document.fonts.ready.then(fit);
    function show() {
      chips.forEach((c, k) => { c.classList.toggle("now", k === i); c.classList.toggle("seen", k < i); });
      cap.innerHTML = i < 0 ? "Press play ▶" : capFor(i);
    }
    function stop() { clearInterval(timer); timer = null; playBtn.textContent = i >= steps.length - 1 ? "▶ Replay" : "▶ Play"; }
    function tick() { if (i >= steps.length - 1) { stop(); return; } i++; show(); }
    playBtn.addEventListener("click", () => {
      if (timer) { stop(); return; }
      if (i >= steps.length - 1) i = -1;
      playBtn.textContent = "⏸ Pause"; tick(); timer = setInterval(tick, 3200);
    });
    $("#steps-reset").addEventListener("click", () => { stop(); i = -1; show(); playBtn.textContent = "▶ Play"; });
    chips.forEach((c, k) => c.addEventListener("click", () => { stop(); i = k; show(); }));
    const once = new IntersectionObserver((es) => {
      if (es[0].isIntersecting && !timer && i < 0 && !matchMedia("(prefers-reduced-motion: reduce)").matches) { playBtn.click(); once.disconnect(); }
    }, { threshold: 0.6 });
    once.observe(stage);
  })();

  /* ---------- Interview Arena ---------- */
  const ivA = $("#iv-answer");
  if (ivA) ivA.addEventListener("input", () => { $("#iv-count").textContent = `${words(ivA.value)} words`; });
  function showInterview() {
    const g = D.interview;
    $("#iv-model").dataset.locked = "false";
    ivA.readOnly = true;
    $("#iv-form button").disabled = true;
    if (!g) { $("#iv-saved").hidden = false; return; }  // no grader until P3: just unlock the model answer
    $("#iv-result").hidden = false;
    $("#iv-stars").innerHTML = Array.from({ length: 5 }, (_, i) => `<span class="${i < g.score ? "" : "off"}">⭐</span>`).join("") + ` <b>${g.score}/5</b>`;
    $("#iv-missed").innerHTML = g.missed.map((m) => `<li>${esc(m)}</li>`).join("");
    $("#iv-nice").textContent = `✨ ${g.nice}`;
  }
  if (ivA) $("#iv-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (words(ivA.value) < 15) { ivA.focus(); ivA.placeholder = "Write at least 15 words first — then the model answer unlocks!"; ivA.value && alert("Write at least 15 words first 🙂"); return; }
    state.ivAnswer = ivA.value; markDone("interview"); setPoints("interview", D.interview ? (D.interview.score / 5) * MAX.interview : MAX.interview);
    showInterview();
  });
  if (ivA && state.done.interview) { ivA.value = state.ivAnswer || ""; showInterview(); }

  /* ---------- Read-Aloud recorder ---------- */
  (() => {
    const btn = $("#rec-btn"), timeEl = $("#rec-time"), audio = $("#rec-audio"), msg = $("#rec-msg");
    if (!btn) return;
    let rec = null, chunks = [], t0 = 0, tick = null;
    const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    function stumbles() {
      $$("#story .w").forEach((w) => w.classList.toggle("stumble", D.stumbles.includes(w.dataset.w)));
    }
    btn.addEventListener("click", async () => {
      if (rec && rec.state === "recording") { rec.stop(); return; }
      if (!navigator.mediaDevices || !window.MediaRecorder) {
        msg.hidden = false; msg.textContent = "Recording isn't available here (needs HTTPS or localhost and a mic). You can still read it aloud and tap Record later.";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        chunks = []; rec = new MediaRecorder(stream);
        rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
        rec.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          clearInterval(tick);
          btn.setAttribute("aria-pressed", "false"); $(".rec-label", btn).textContent = "Record again";
          const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
          audio.src = URL.createObjectURL(blob); audio.hidden = false;
          const secs = (Date.now() - t0) / 1000;
          msg.hidden = false;
          msg.innerHTML = secs > 20
            ? `🎉 Nice reading! (${fmt(secs)}) Words to practise are highlighted below. <i>Sample stumbles — server speech-to-text comes in P3.</i>`
            : "That was quick! Try reading the whole story — at least 20 seconds.";
          if (secs > 20) { stumbles(); markDone("read"); setPoints("read", MAX.read); }
        };
        rec.start(); t0 = Date.now();
        btn.setAttribute("aria-pressed", "true"); $(".rec-label", btn).textContent = "Stop";
        tick = setInterval(() => { timeEl.textContent = fmt((Date.now() - t0) / 1000); }, 250);
      } catch (e) {
        msg.hidden = false; msg.textContent = "Microphone permission was blocked. Allow it in the browser to record.";
      }
    });
    if (state.done.read) stumbles();
  })();

  /* ---------- Word search ---------- */
  (() => {
    const grid = $("#ws");
    const n = parseInt(getComputedStyle(grid).getPropertyValue("--n"), 10);
    const cell = (r, c) => grid.children[r * n + c];
    let start = null, cur = [], dragging = false, moved = false;
    function line(a, b) {
      const dr = Math.sign(b.r - a.r), dc = Math.sign(b.c - a.c);
      const lr = Math.abs(b.r - a.r), lc = Math.abs(b.c - a.c);
      if (!(lr === 0 || lc === 0 || lr === lc)) return null;
      const len = Math.max(lr, lc) + 1, out = [];
      for (let i = 0; i < len; i++) out.push({ r: a.r + i * dr, c: a.c + i * dc });
      return out;
    }
    const pos = (el) => ({ r: +el.dataset.r, c: +el.dataset.c });
    function paint(cells) { $$(".cell.sel", grid).forEach((c) => c.classList.remove("sel")); cells.forEach((p) => cell(p.r, p.c).classList.add("sel")); }
    function markFound(word, cells, idx, animate) {
      cells.forEach((p) => { const el = cell(p.r, p.c); el.classList.add("found", `f${idx % 8}`); if (animate) { el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash"); } });
      const li = $(`#ws-list [data-word="${word}"]`); if (li) li.classList.add("found");
    }
    function check(cells) {
      if (!cells || cells.length < 2) return false;
      const s = cells.map((p) => cell(p.r, p.c).textContent).join("");
      const rev = [...s].reverse().join("");
      const w = D.words.find((x) => (x === s || x === rev) && !state.found.some((f) => f.w === x));
      if (!w) return false;
      state.found.push({ w, cells });
      markFound(w, cells, D.words.indexOf(w), true);
      $("#ws-count").textContent = `${state.found.length}/${D.words.length}`;
      setPoints("ws", (state.found.length / D.words.length) * MAX.ws);
      puzzleDone();
      return true;
    }
    state.found.forEach((f) => markFound(f.w, f.cells, D.words.indexOf(f.w), false));
    $("#ws-count").textContent = `${state.found.length}/${D.words.length}`;

    function target(ev) {
      const el = document.elementFromPoint(ev.clientX, ev.clientY);
      return el && el.classList && el.classList.contains("cell") && grid.contains(el) ? el : null;
    }
    grid.addEventListener("pointerdown", (ev) => {
      const el = target(ev); if (!el) return;
      ev.preventDefault();
      const p = pos(el);
      if (start && !dragging) {
        // second tap of tap-tap mode
        const cells = line(start, p);
        $$(".anchor", grid).forEach((c) => c.classList.remove("anchor"));
        if (!(start.r === p.r && start.c === p.c)) check(cells);
        start = null; paint([]); return;
      }
      start = p; dragging = true; moved = false; cur = [p]; paint(cur);
    });
    grid.addEventListener("pointermove", (ev) => {
      if (!dragging || !start) return;
      const el = target(ev); if (!el) return;
      const p = pos(el);
      if (p.r !== start.r || p.c !== start.c) moved = true;
      const l = line(start, p); if (l) { cur = l; paint(cur); }
    });
    const end = () => {
      if (!dragging) return;
      dragging = false;
      if (moved) { check(cur); start = null; paint([]); }
      else { cell(start.r, start.c).classList.add("anchor"); paint([]); } // wait for second tap
    };
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  })();

  /* ---------- Quizzes ---------- */
  function bindQuiz(root, qs, store, pointsKey, onAll) {
    const answered = () => Object.keys(store).length;
    const right = () => Object.values(store).filter(Boolean).length;
    function show(qi, ok, chosen) {
      const li = $(`.q[data-q="${qi}"]`, root), q = qs[qi], why = $(".why", li);
      if (q.type === "blank") {
        const inp = $("input", li); inp.classList.add(ok ? "right" : "wrong"); inp.readOnly = true; if (chosen != null) inp.value = chosen;
        $("button", li).disabled = true;
      } else {
        $$(".opt", li).forEach((b) => { b.disabled = true; const o = +b.dataset.o; if (o === q.answer) b.classList.add("right"); else if (o === chosen) b.classList.add("wrong"); });
      }
      why.hidden = false; why.classList.toggle("bad", !ok);
      why.textContent = `${ok ? "✅ Correct! " : `❌ Answer: ${q.type === "blank" ? q.answer : q.options[q.answer]}. `}${q.why}`;
    }
    function record(qi, ok, chosen) {
      store[qi] = ok; state[`${pointsKey}Chosen`] = Object.assign(state[`${pointsKey}Chosen`] || {}, { [qi]: chosen });
      show(qi, ok, chosen);
      setPoints(pointsKey, right());
      if (answered() === qs.length) onAll();
    }
    $$(".opt", root).forEach((b) => b.addEventListener("click", () => record(+b.dataset.q, +b.dataset.o === qs[+b.dataset.q].answer, +b.dataset.o)));
    $$("form.blank", root).forEach((f) => f.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const qi = +f.dataset.q, q = qs[qi], v = $("input", f).value.trim().toLowerCase();
      if (!v) return;
      record(qi, [q.answer, ...q.accept].map((a) => a.toLowerCase()).includes(v), $("input", f).value.trim());
    }));
    const chosen = state[`${pointsKey}Chosen`] || {};
    Object.keys(store).forEach((qi) => show(+qi, store[qi], chosen[qi]));
  }
  const mainQuiz = $('[data-quiz="main"]');
  bindQuiz(mainQuiz, D.quiz, state.quiz, "quiz", puzzleDone);
  const updQuizCount = () => { $("#quiz-count").textContent = `${Object.keys(state.quiz).length}/${D.quiz.length}`; };
  mainQuiz.addEventListener("click", updQuizCount); mainQuiz.addEventListener("submit", updQuizCount); updQuizCount();
  if (hasSunday) bindQuiz($('[data-quiz="mega"]'), D.mega, state.mega, "sunday", () => markDone("sunday"));

  /* ---------- Spot the wrong word ---------- */
  function showSpot(si, ok, w) {
    const box = $(`.spot[data-s="${si}"]`), s = D.spot[si];
    $$(".sw", box).forEach((b) => { b.disabled = true; if (b.dataset.w === s.wrong.toLowerCase()) b.classList.add("right"); else if (b.dataset.w === w) b.classList.add("wrong"); });
    const why = $(".why", box); why.hidden = false; why.classList.toggle("bad", !ok);
    why.textContent = `${ok ? "🕵️ Caught it! " : `Not quite — it was “${s.wrong}”. `}Better: “${s.fix}”. ${s.why}`;
  }
  $$(".sw").forEach((b) => b.addEventListener("click", () => {
    const si = +b.dataset.s; if (si in state.spot) return;
    const ok = b.dataset.w === D.spot[si].wrong.toLowerCase();
    state.spot[si] = { ok, w: b.dataset.w }; showSpot(si, ok, b.dataset.w);
    setPoints("spot", Object.values(state.spot).filter((x) => x.ok).length * (MAX.spot / D.spot.length));
    puzzleDone();
  }));
  Object.entries(state.spot).forEach(([si, v]) => showSpot(+si, v.ok, v.w));

  function puzzleDone() {
    if (state.done.puzzles) return;
    if (Object.keys(state.quiz).length === D.quiz.length && Object.keys(state.spot).length === D.spot.length && state.found.length >= Math.ceil(D.words.length / 2)) markDone("puzzles");
  }

  /* ---------- Submit ---------- */
  function showResult() {
    const t = total(), pct = Math.round((100 * t) / maxTotal);
    const badges = [];
    if (state.found.length === D.words.length) badges.push("🔎 Word Detective");
    if (state.quiz && Object.values(state.quiz).every(Boolean) && Object.keys(state.quiz).length === D.quiz.length) badges.push("🧠 Quiz Whiz");
    if (state.done.read) badges.push("🎙️ Brave Reader");
    if (state.done.interview) badges.push("🎤 Arena Fighter");
    if (pct >= 80) badges.push("🏆 Gold Star");
    const r = $("#submit-result"); r.hidden = false;
    r.innerHTML = `<span>${pct >= 80 ? "Zabardast! 🎉" : pct >= 50 ? "Well done! 👏" : "Every bit counts! 🌱"}</span><span class="big">${t} / ${maxTotal}</span><span>Streak would become 🔥 ${(+document.querySelector(".stat-flame b")?.textContent || 0) + 1}</span><div class="badges">${badges.map((b) => `<span class="badge">${b}</span>`).join("")}</div>`;
    $("#submit-btn").textContent = "✅ Submitted — see you tomorrow!";
  }
  $("#submit-btn").addEventListener("click", () => {
    const missing = $$("[data-check]").filter((li) => !li.classList.contains("ok")).map((li) => li.textContent.trim());
    if (missing.length && !state.submitted && !confirm(`Still to do: ${missing.join(", ")}.\n\nSubmit anyway?`)) return;
    state.submitted = true; save(); showResult(); confetti();
  });
  if (state.submitted) showResult();

  /* ---------- Confetti ---------- */
  function confetti() {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const cv = $("#confetti"), ctx = cv.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    cv.width = innerWidth * dpr; cv.height = innerHeight * dpr; ctx.scale(dpr, dpr);
    const colors = ["#ff6b6b", "#ffd23f", "#4cc9f0", "#7b5cff", "#2ec4b6", "#ff70a6", "#8ac926"];
    const ps = Array.from({ length: 160 }, () => ({
      x: innerWidth / 2, y: innerHeight * 0.65, vx: (Math.random() - 0.5) * 14, vy: -Math.random() * 16 - 6,
      s: Math.random() * 8 + 5, c: colors[(Math.random() * colors.length) | 0], a: Math.random() * 6, va: (Math.random() - 0.5) * 0.4,
    }));
    let frames = 0;
    (function loop() {
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      ps.forEach((p) => { p.vy += 0.42; p.x += p.vx; p.y += p.vy; p.a += p.va; ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.a); ctx.fillStyle = p.c; ctx.fillRect(-p.s / 2, -p.s / 4, p.s, p.s / 2); ctx.restore(); });
      if (++frames < 200) requestAnimationFrame(loop); else ctx.clearRect(0, 0, innerWidth, innerHeight);
    })();
  }

  refresh();
})();
