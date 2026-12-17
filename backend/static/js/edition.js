/* Roz ka Akhbaar — edition interactivity.
   Answers are saved and scored on the server (/api/state, /api/response, /api/read, /api/submit);
   sample editions that are not in the database fall back to this browser's localStorage. */
(async () => {
  "use strict";
  const D = JSON.parse(document.getElementById("edition-data").textContent);
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const KEY = `readout:${D.date}`;

  /* ---------- server API ---------- */
  async function api(path, body) {
    const init = { method: body === undefined ? "GET" : "POST", credentials: "same-origin", headers: {} };
    if (body instanceof Blob) { init.body = body; init.headers["Content-Type"] = (body.type || "audio/webm").split(";")[0]; }
    else if (body !== undefined) { init.body = JSON.stringify(body); init.headers["Content-Type"] = "application/json"; }
    const r = await fetch(path, init);
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) {
      const e = new Error(r.status === 401 ? "Locked: open today's link from Todoist again." : j.error || `HTTP ${r.status}`);
      e.status = r.status; throw e;
    }
    return j;
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const retryable = (e) => !e.status || e.status >= 500 || e.status === 429;  // network / server hiccup
  async function withRetry(fn, tries = 3) {
    for (let i = 1; ; i++) {
      try { return await fn(); } catch (e) { if (i >= tries || !retryable(e)) throw e; await sleep(800 * i * i); }
    }
  }
  let S = null, loadFailed = false;
  try { S = await withRetry(() => api(`/api/state?date=${D.date}`)); } catch (e) { S = null; loadFailed = retryable(e); }
  const SERVER = !!(S && S.stored);  // false: sample edition (or offline) -> this browser only
  function fromServer(st) {
    const out = { done: {}, points: {}, found: [], quiz: {}, spot: {}, mega: {}, submitted: st.submitted || false, res: st.responses };
    const R = st.responses;
    for (const [k, r] of Object.entries(R)) if (r.score != null && k !== "marks") out.points[k] = r.score;
    if (R.word) out.done.word = true;
    if (R.interview) { out.done.interview = true; out.ivAnswer = R.interview.answer.text; }
    if (R.read) out.done.read = true;
    if (R.ws) out.found = R.ws.answer.found.map((w) => ({ w, cells: null }));
    const picks = (r, store, key) => {
      if (!r) return;
      out[`${key}Chosen`] = r.answer.answers;
      for (const [qi, ok] of Object.entries(r.answer.right)) store[qi] = ok;
    };
    picks(R.quiz, out.quiz, "quiz"); picks(R.sunday, out.mega, "sunday");
    if (R.sunday && Object.keys(out.mega).length === D.mega.length) out.done.sunday = true;
    if (R.spot) for (const [qi, w] of Object.entries(R.spot.answer.picks)) out.spot[qi] = { ok: R.spot.answer.right[qi], w };
    if (R.marks) for (const [k, v] of Object.entries(R.marks.answer)) if (v) { out.done[k] = true; out.points[k] = (st.max || {})[k] || 1; }
    return out;
  }
  const state = SERVER ? fromServer(S) : Object.assign(
    { done: {}, points: {}, found: [], quiz: {}, spot: {}, mega: {}, submitted: false, res: {} },
    JSON.parse(localStorage.getItem(KEY) || "{}")
  );
  const save = () => { if (!SERVER) localStorage.setItem(KEY, JSON.stringify(state)); };
  const saveNote = $("#save-note");
  if (saveNote && !SERVER) saveNote.textContent = S ? "Sample edition: graded, but kept in this browser only (not counted for streaks)."
    : "Offline: answers are kept in this browser for now.";
  if (loadFailed) {  // never let a server hiccup silently turn a real edition into "this browser only"
    const bar = document.createElement("div");
    bar.className = "load-warn";
    bar.setAttribute("role", "alert");
    bar.innerHTML = "⚠️ Couldn't load your saved answers. <button type=\"button\">Reload</button> before answering, so nothing is lost.";
    $("button", bar).addEventListener("click", () => location.reload());
    document.body.prepend(bar);
  }
  function sendAnswer(key, answer) {  // fire-and-forget save of a deterministic answer
    if (!SERVER) return Promise.resolve(null);
    return withRetry(() => api("/api/response", { date: D.date, key, answer })).then((j) => {  // upsert: safe to retry
      if (key !== "marks" && j.score != null) setPoints(key, j.score);
      return j;
    }).catch((e) => { if (saveNote) { saveNote.textContent = `⚠️ Not saved: ${e.message}`; } return null; });
  }

  /* ---------- masthead: live streak + yesterday ---------- */
  function setStreak(cur, best) {
    if (cur == null) return;
    $("#stat-streak").textContent = cur;
    if (best != null) $("#stat-best").textContent = best;
  }
  if (S && S.streak) {
    setStreak(S.streak.current, S.streak.best);
    const y = S.streak.yesterday, ring = $("#stat-yesterday");
    if (y && y.max && ring) {
      ring.hidden = false; ring.style.setProperty("--pct", Math.round((100 * y.score) / y.max));
      $("b", ring).textContent = Math.round(y.score); $("small", ring).textContent = `/${Math.round(y.max)}`;
    } else if (ring && SERVER) ring.hidden = true;
  }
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
    if (!state.done[s]) { markDone(s); setPoints(s, MAX[s]); sendAnswer("marks", { [s]: true }); }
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

  /* ---------- voice: Phonon only ---------- */
  // Every voice on this page is the Phonon model. Pre-built clips (made when the edition is
  // rendered) play from the edition folder; text without a clip is synthesized on demand by the
  // local audio server through POST /api/speak. The browser's own speech voice is never used.
  const CLIPS = D.clips || {}, SAY = D.say || {};
  const onDemand = new Map();  // text -> Promise<blob URL>
  function phononUrl(text) {
    if (!onDemand.has(text)) {
      const p = fetch("/api/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) })
        .then(async (r) => {
          if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || "audio unavailable"); }
          return URL.createObjectURL(await r.blob());
        });
      p.catch(() => onDemand.delete(text));  // let a later tap try again
      onDemand.set(text, p);
    }
    return onDemand.get(text);
  }
  let clipAudio = null, clipBtn = null;
  function stopVoices() {
    if (clipAudio) clipAudio.pause();
    if (raAudio && !raAudio.paused) raAudio.pause();
    $$(".speaking").forEach((x) => x.classList.remove("speaking"));
  }
  async function playClip(key, btn) {
    stopVoices();
    clipBtn = btn;
    btn.classList.add("speaking");
    let src = CLIPS[key];
    try {
      if (!src) {
        if (!SAY[key]) throw new Error("no text");
        btn.classList.add("loading");
        src = await phononUrl(SAY[key]);
        btn.classList.remove("loading");
      }
      if (clipBtn !== btn) return;  // another button was tapped while this one loaded
      const a = clipAudio = new Audio(src);  // one element per play, so a late event can't touch the next button
      const done = () => btn.classList.remove("speaking");
      a.addEventListener("ended", done);
      a.addEventListener("pause", done);
      a.addEventListener("error", done);
      await a.play();
    } catch (e) {
      btn.classList.remove("speaking", "loading");
      btn.title = "Audio isn't available right now. Try again in a bit.";
    }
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
      raAudio.addEventListener("play", () => { btn.classList.add("speaking"); cancelAnimationFrame(raFrame); raFrame = requestAnimationFrame(follow); });
      raAudio.addEventListener("pause", () => { btn.classList.remove("speaking"); cancelAnimationFrame(raFrame); });
      raAudio.addEventListener("ended", () => { btn.classList.remove("speaking"); clear(); lit = -1; raAudio.currentTime = 0; });
      raAudio.addEventListener("error", () => { btn.classList.remove("speaking"); RA.broken = true; });
    }
    stopVoices();
    clipBtn = null;
    raAudio.play().catch(() => {});
  }
  $$(".btn-speak").forEach((b) => b.addEventListener("click", () => {
    const key = b.dataset.clip;
    if (b.classList.contains("speaking")) { stopVoices(); clipBtn = null; return; }  // tap again = stop
    if (key === "story" && RA && !RA.broken) { playStory(b); return; }
    playClip(key, b);  // story without its track falls back to on-demand Phonon (no word highlight)
  }));

  /* ---------- Read-Aloud: tap a word -> hear it (Phonon) + see what it means here ---------- */
  // Click/tap only (never hover). The meaning comes from the edition's glossary (written for this
  // story); the audio is the word's pre-built Phonon clip, or the audio server if it's missing.
  (() => {
    const story = $("#story");
    if (!story) return;
    const G = D.gloss || {};
    const tip = document.createElement("div");
    tip.className = "word-tip";
    tip.hidden = true;
    tip.setAttribute("role", "dialog");
    document.body.appendChild(tip);
    let openFor = null;
    const recording = () => $("#rec-btn")?.getAttribute("aria-pressed") === "true";
    function close() {
      if (!openFor) return;
      tip.hidden = true;
      openFor.classList.remove("tip-open");
      if (clipBtn && tip.contains(clipBtn)) stopVoices();
      openFor = null;
    }
    function place(w) {
      tip.classList.remove("below");
      const r = w.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight, pad = 8;
      const cx = r.left + r.width / 2;
      const left = Math.min(Math.max(pad, cx - tw / 2), document.documentElement.clientWidth - tw - pad);
      let top = r.top - th - 14;
      if (top < pad) { top = r.bottom + 14; tip.classList.add("below"); }
      tip.style.left = `${left + scrollX}px`;
      tip.style.top = `${top + scrollY}px`;
      tip.style.setProperty("--ax", `${Math.min(Math.max(18, cx - left), tw - 18)}px`);
    }
    function sayWord(key, btn) {
      if (recording()) { btn.title = "Paused while you record"; return; }  // the mic would hear it
      playClip(`w:${key}`, btn);
    }
    function open(w) {
      const key = w.dataset.w;
      if (!key) return;
      openFor = w;
      w.classList.add("tip-open");
      const g = G[key], shown = w.textContent.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
      tip.setAttribute("aria-label", `${shown}: meaning`);
      tip.innerHTML =
        `<button type="button" class="tip-x" aria-label="Close">×</button>` +
        `<div class="tip-head"><b class="tip-word">${esc(shown)}</b>` +
        (g ? `<span class="tip-pos">${esc(g.pos)}</span>` : "") +
        `<button type="button" class="tip-say" aria-label="Say “${esc(shown)}” again">🔊</button></div>` +
        `<p class="tip-meaning">${g ? esc(g.meaning) : "The meaning of this word isn't ready yet. Tap 🔊 to hear it."}</p>`;
      tip.hidden = false;
      place(w);
      const say = $(".tip-say", tip);
      say.addEventListener("click", (ev) => { ev.stopPropagation(); sayWord(key, say); });
      $(".tip-x", tip).addEventListener("click", (ev) => { ev.stopPropagation(); close(); });
      sayWord(key, say);
    }
    story.addEventListener("click", (ev) => {
      const w = ev.target.closest(".w");
      if (!w) return;
      ev.stopPropagation();
      const same = w === openFor;
      close();
      if (!same) open(w);
    });
    tip.addEventListener("click", (ev) => ev.stopPropagation());
    document.addEventListener("click", close);
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") close(); });
    addEventListener("resize", () => { if (openFor) place(openFor); });
  })();

  /* ---------- Comic: panels reveal one by one (P4) ---------- */
  (() => {
    const strip = $(".strip");
    if (!strip || matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) return;
    strip.classList.add("anim");
    const io = new IntersectionObserver((es) => { if (es[0].isIntersecting) { strip.classList.add("in"); io.disconnect(); } }, { threshold: 0.2 });
    io.observe(strip);
  })();

  /* ---------- Word Wall art: tap to replay (P4) ---------- */
  $$(".word-art").forEach((a) => a.addEventListener("click", () => {
    a.classList.remove("boop"); void a.offsetWidth; a.classList.add("boop");
  }));

  /* ---------- Word Wall sentence ---------- */
  const sent = $("#sentence");
  sent.addEventListener("input", () => { $("#sentence-count").textContent = `${words(sent.value)} words`; });
  const RESULT = { correct: "🌟 Shabaash!", close: "👍 Almost there!", missed: "💡 Let's try again" };
  function showSentence(r) {
    const fb = $("#sentence-feedback"), f = r.feedback || {};
    fb.hidden = false;
    fb.innerHTML = `<b>${RESULT[r.result] || "👍"}</b> <span class="pts">${r.score}/${r.max}</span><p>${esc(f.feedback || "")}</p>` +
      (f.better ? `<p class="better">✍️ <i>Better:</i> ${esc(f.better)}</p>` : "") +
      (r.graded_by === "rules" ? `<p class="sample-note">Quick rules check (the grader was busy).</p>` : "");
  }
  if (state.res && state.res.word) { sent.value = state.res.word.answer.text; showSentence(state.res.word); sent.dispatchEvent(new Event("input")); }
  $("#sentence-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const txt = sent.value.trim(), fb = $("#sentence-feedback"), btn = $("#sentence-form button");
    if (words(txt) < 3) { fb.hidden = false; fb.innerHTML = "<b>✏️ Write a full sentence first.</b>"; return; }
    if (!new RegExp(`\\b${D.word.slice(0, Math.max(4, D.word.length - 3))}`, "i").test(txt)) {
      fb.hidden = false; fb.innerHTML = `<b>💡 Use the word “${esc(D.word)}” in your sentence.</b>`; return;
    }
    btn.disabled = true; fb.hidden = false; fb.innerHTML = "<b>⏳ Checking your sentence…</b>";
    try {
      const r = await api("/api/response", { date: D.date, key: "word", answer: { text: txt } });
      state.res.word = r; showSentence(r); markDone("word"); setPoints("word", r.score);
    } catch (e) { fb.innerHTML = `<b>😕 ${esc(e.message)}</b>`; }
    finally { btn.disabled = false; }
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
    // P4: a three.js scene for this term, loaded only when the card comes near the screen. If WebGL or the
    // import fails, the box is removed and the plain step-through below still works on its own.
    let ctl = null;
    const box = $("#scene3d", stage);
    if (box) {
      const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
      const near = new IntersectionObserver((es) => {
        if (!es[0].isIntersecting) return;
        near.disconnect();
        import(box.dataset.src)
          .then((m) => m.mount(box, { scene: box.dataset.scene, labels: D.tokens, steps: steps.length, reduced }))
          .then((c) => { ctl = c; ctl.goto(i, steps.length); })
          .catch(() => box.remove());
      }, { rootMargin: "300px" });
      near.observe(box);
    }
    function show() {
      chips.forEach((c, k) => { c.classList.toggle("now", k === i); c.classList.toggle("seen", k < i); });
      cap.innerHTML = i < 0 ? "Press play ▶" : capFor(i);
      if (ctl) ctl.goto(i, steps.length);
    }
    function stop() { clearInterval(timer); timer = null; playBtn.textContent = i >= steps.length - 1 ? "▶ Replay" : "▶ Play"; }
    function tick() { if (i >= steps.length - 1) { stop(); return; } i++; show(); }
    playBtn.addEventListener("click", () => {
      if (timer) { stop(); return; }
      if (i >= steps.length - 1) i = -1;
      playBtn.textContent = "⏸ Pause"; tick(); timer = setInterval(tick, 5000);  // ~5 s a step: 15-30 s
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
  function showInterview(r) {
    $("#iv-model").dataset.locked = "false";
    ivA.readOnly = true;
    $("#iv-form button").disabled = true;
    if (r.model_answer) $("#iv-model-list").innerHTML = r.model_answer.map((p) => `<li>${esc(p)}</li>`).join("");
    const g = r.feedback || {};
    $("#iv-result").hidden = false;
    $("#iv-stars").innerHTML = Array.from({ length: 5 }, (_, i) => `<span class="${i < g.stars ? "" : "off"}">⭐</span>`).join("") + ` <b>${g.stars}/5</b>`;
    $("#iv-missed").innerHTML = (g.missed || []).map((m) => `<li>${esc(m)}</li>`).join("");
    $("#iv-missed-box").hidden = !(g.missed || []).length;
    $("#iv-nice").textContent = g.nice ? `✨ ${g.nice}` : "";
    const note = $("#iv-saved");
    note.hidden = r.graded_by !== "rules";
    note.textContent = "Rough score: the grader was busy. Compare with the model answer below.";
    if (g.stars < 3) { note.hidden = false; note.textContent = "This topic comes back in a few days for another try. 💪"; }
  }
  if (ivA) $("#iv-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (words(ivA.value) < 15) { ivA.focus(); ivA.placeholder = "Write at least 15 words first — then the model answer unlocks!"; ivA.value && alert("Write at least 15 words first 🙂"); return; }
    const btn = $("#iv-form button"), note = $("#iv-saved");
    btn.disabled = true; note.hidden = false; note.textContent = "⏳ Grading your answer…";
    try {
      const r = await api("/api/response", { date: D.date, key: "interview", answer: { text: ivA.value } });
      state.ivAnswer = ivA.value; state.res.interview = r;
      markDone("interview"); setPoints("interview", r.score); showInterview(r);
    } catch (e) { note.textContent = `😕 ${e.message}`; btn.disabled = false; }
  });
  if (ivA && state.res && state.res.interview) { ivA.value = state.ivAnswer || ""; showInterview(state.res.interview); }

  /* ---------- Read-Aloud recorder ---------- */
  (() => {
    const btn = $("#rec-btn"), timeEl = $("#rec-time"), audio = $("#rec-audio"), msg = $("#rec-msg");
    if (!btn) return;
    let rec = null, chunks = [], t0 = 0, tick = null;
    const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    function showRead(r) {
      const idx = new Set((r.feedback || {}).stumble_idx || []);
      $$("#story .w").forEach((w, i) => w.classList.toggle("stumble", idx.has(i)));
    }
    function readMsg(r) {
      const f = r.feedback || {}, n = (f.stumbles || []).length;
      const cov = Math.round(100 * (f.coverage || 0));
      return `${cov >= 80 ? "🎉 Nice reading!" : "👍 Good try!"} You read ${cov}% of the story` +
        (n ? `; ${n} word${n === 1 ? "" : "s"} to practise ${n === 1 ? "is" : "are"} highlighted below.` : " with no stumbles! 🌟") +
        ` <b>${r.score}/${r.max}</b>` + fluencyMsg(f.fluency);
    }
    function fluencyMsg(fl) {  // speaking skill: fillers (uh/um/hmm), long pauses, pace
      if (!fl) return "";
      const fw = Object.entries(fl.filler_words || {}).map(([w, n]) => `“${esc(w)}” ×${n}`).join(", ");
      return `<span class="fluency">🗣️ <b>${fl.fillers}</b> filler${fl.fillers === 1 ? "" : "s"}${fw ? ` (${fw})` : ""}` +
        ` · <b>${fl.long_pauses}</b> long pause${fl.long_pauses === 1 ? "" : "s"} · <b>${Math.round(fl.wpm)}</b> words/min</span>`;
    }
    async function upload(blob, secs) {
      msg.hidden = false; msg.textContent = "⏳ Listening to your reading…";
      try {
        const r = await api(`/api/read?date=${D.date}&seconds=${secs.toFixed(1)}`, blob);
        state.res.read = r; showRead(r); msg.innerHTML = readMsg(r);
        markDone("read"); setPoints("read", r.score);
      } catch (e) { msg.textContent = `😕 ${e.message} Your recording is still here to replay.`; }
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
          if (secs > 20) upload(blob, secs);
          else msg.textContent = "That was quick! Try reading the whole story — at least 20 seconds.";
        };
        rec.start(); t0 = Date.now();
        btn.setAttribute("aria-pressed", "true"); $(".rec-label", btn).textContent = "Stop";
        tick = setInterval(() => { timeEl.textContent = fmt((Date.now() - t0) / 1000); }, 250);
      } catch (e) {
        msg.hidden = false; msg.textContent = "Microphone permission was blocked. Allow it in the browser to record.";
      }
    });
    if (state.res && state.res.read) { showRead(state.res.read); msg.hidden = false; msg.innerHTML = readMsg(state.res.read); }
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
      sendAnswer("ws", { found: [w] });
      puzzleDone();
      return true;
    }
    function locate(word) {  // cells of a placed word, for answers restored from the server
      const at = (r, c) => (r >= 0 && c >= 0 && r < n && c < n ? cell(r, c).textContent : "");
      for (let r = 0; r < n; r++) for (let c = 0; c < n; c++)
        for (const [dr, dc] of [[0, 1], [1, 0], [1, 1], [-1, 1], [0, -1], [-1, 0], [-1, -1], [1, -1]]) {
          let ok = true;
          for (let i = 0; i < word.length && ok; i++) ok = at(r + i * dr, c + i * dc) === word[i];
          if (ok) return Array.from({ length: word.length }, (_, i) => ({ r: r + i * dr, c: c + i * dc }));
        }
      return [];
    }
    state.found.forEach((f) => { if (!f.cells) f.cells = locate(f.w); markFound(f.w, f.cells, D.words.indexOf(f.w), false); });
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
      sendAnswer(pointsKey, { answers: { [qi]: chosen } });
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
    sendAnswer("spot", { picks: { [si]: b.dataset.w } });
    puzzleDone();
  }));
  Object.entries(state.spot).forEach(([si, v]) => showSpot(+si, v.ok, v.w));

  function puzzleDone() {
    if (state.done.puzzles) return;
    if (Object.keys(state.quiz).length === D.quiz.length && Object.keys(state.spot).length === D.spot.length && state.found.length >= Math.ceil(D.words.length / 2)) markDone("puzzles");
  }

  /* ---------- Submit ---------- */
  function localSummary() {
    const t = total(), pct = Math.round((100 * t) / maxTotal), badges = [];
    if (state.found.length === D.words.length) badges.push("🔎 Word Detective");
    if (Object.keys(state.quiz).length === D.quiz.length && Object.values(state.quiz).every(Boolean)) badges.push("🧠 Quiz Whiz");
    if (pct >= 80) badges.push("🏆 Gold Star");
    return { score: t, max: maxTotal, pct, badges, streak: null, stored: false };
  }
  function showResult(sm) {
    const r = $("#submit-result"); r.hidden = false;
    const streak = sm.stored ? `🔥 ${sm.streak}-day streak${sm.best_streak > sm.streak ? ` (best ${sm.best_streak})` : ""}` : "Sample edition: not counted for streaks";
    const words = sm.words ? `<span class="sr-note">📚 Words for review: ${sm.words.correct} ✅ ${sm.words.close} 🤏 ${sm.words.missed} 🔁</span>` : "";
    r.innerHTML = `<span>${sm.pct >= 80 ? "Zabardast! 🎉" : sm.pct >= 50 ? "Well done! 👏" : "Every bit counts! 🌱"}</span><span class="big">${sm.score} / ${sm.max}</span><span>${streak}</span>${words}<div class="badges">${(sm.badges || []).map((b) => `<span class="badge">${esc(b)}</span>`).join("")}</div>`;
    $("#submit-btn").textContent = "✅ Submitted — see you tomorrow!";
    if (sm.stored) { setStreak(sm.streak, sm.best_streak); $("#score-now").textContent = sm.score; }
  }
  $("#submit-btn").addEventListener("click", async () => {
    const missing = $$("[data-check]").filter((li) => !li.classList.contains("ok")).map((li) => li.textContent.trim());
    if (missing.length && !state.submitted && !confirm(`Still to do: ${missing.join(", ")}.\n\nSubmit anyway?`)) return;
    const btn = $("#submit-btn");
    let sm = null;
    if (SERVER) {
      btn.disabled = true; btn.textContent = "⏳ Scoring…";
      try { sm = (await api("/api/submit", { date: D.date })).summary; }
      catch (e) { btn.textContent = "📰 I'm done!"; if (saveNote) saveNote.textContent = `⚠️ Not submitted: ${e.message}`; return; }
      finally { btn.disabled = false; }
    } else sm = localSummary();
    const first = !state.submitted;
    state.submitted = sm; save(); showResult(sm); if (first) confetti();
  });
  if (state.submitted) showResult(typeof state.submitted === "object" ? state.submitted : localSummary());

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

  puzzleDone();
  refresh();
})();
