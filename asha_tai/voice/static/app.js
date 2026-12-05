// ASHA तAI phone client: mic -> 16 kHz PCM over WebSocket; 24 kHz PCM playback; captions, trail, triage, wearable trends, latency.
(() => {
  const $ = (id) => document.getElementById(id);
  const LANG_META = {
    "en-IN": { label: "English", short: "EN", defaultAsha: "asha_hi_01" },
    "hi-IN": { label: "हिन्दी", short: "HI", defaultAsha: "asha_hi_01" },
    "ta-IN": { label: "தமிழ்", short: "TA", defaultAsha: "asha_ta_01" },
    "mr-IN": { label: "मराठी", short: "MR", defaultAsha: "asha_mr_01" },
  };
  const S = {
    code: sessionStorage.getItem("ashaTaiCode") || "",
    ashaId: localStorage.getItem("ashaTaiAsha") || "asha_hi_01",
    lang: localStorage.getItem("ashaTaiLang") || "hi-IN",
    asha: null, ws: null, live: false, ctxIn: null, ctxOut: null, player: null, recNode: null, stream: null,
    playing: false, lastVoiceAt: 0, voiceActive: false, noiseFloor: 0.01, awaitingFirstAudio: false, agentTurnOpen: false,
    lat: [], startedAt: 0, timer: null, poll: null, curLine: { user: null, agent: null }, seen: new Set(),
    ptt: localStorage.getItem("ashaTaiPtt") === "1", talking: false,
    wearable: localStorage.getItem("ashaTaiWearable") === "1", patients: [],
  };
  const HINTS = {
    "en-IN": [
      "“Home visit for Sunita Devi in Rampur. BP is 145 by 100… sorry, 155 by 100.”",
      "“Yes, save and raise the referral.” — confirm after read-back",
      "“That was wrong, undo it.” — revert the last saved action",
      "“Who should I visit today?” · “Which schemes is Sunita eligible for?”",
    ],
    "hi-IN": [
      "“Sunita Devi, Rampur ka checkup. BP 145/100… nahi nahi, 155/100. Tez sir dard hai.”",
      "“Haan, bana do.” — to confirm after read-back",
      "“Woh galat tha, hata do.” — to undo",
      "“Aaj kiske ghar jaana hai?” · “Sunita ko kaun si yojana ke paise milenge?”",
    ],
    "ta-IN": [
      "“திவ்யா முருகன், காட்பாடி பரிசோதனை. BP 145/95, தலைவலி இருக்கிறது.”",
      "“ஆமா, சேவ் பண்ணுங்க.” — to confirm after read-back",
      "“அது தவறு, நீக்கிடுங்க.” — to undo",
      "“இன்று யாரைப் பார்க்க வேண்டும்?” · “திவ்யாவுக்கு என்ன திட்டப் பணம் கிடைக்கும்?”",
    ],
    "mr-IN": [
      "“प्रियांका जाधव, वडगाव. आज BP 110/70 आहे, काही त्रास नाही.”",
      "“हो, सेव्ह करा.” — to confirm after read-back",
      "“ते चुकलं, काढून टाका.” — to undo",
      "“आज कोणाकडे जायचं?” · “प्रियांकाला कोणत्या योजनेचे पैसे मिळतील?”",
    ],
  };

  // ---------------------------------------------------------------- entry
  function selectLang(b, autoPersona) {
    document.querySelectorAll(".langBtn").forEach((x) => { x.classList.remove("selected"); x.setAttribute("aria-checked", "false"); });
    b.classList.add("selected"); b.setAttribute("aria-checked", "true");
    S.lang = b.dataset.lang;
    if (autoPersona && LANG_META[S.lang]) {
      const target = document.querySelector(`.persona[data-asha="${LANG_META[S.lang].defaultAsha}"]`);
      if (target) selectPersona(target, false);
    }
  }
  function selectPersona(b, syncLang) {
    document.querySelectorAll(".persona").forEach((x) => { x.classList.remove("selected"); x.setAttribute("aria-checked", "false"); });
    b.classList.add("selected"); b.setAttribute("aria-checked", "true");
    S.ashaId = b.dataset.asha;
    if (syncLang && S.lang !== "en-IN") {
      const map = { asha_hi_01: "hi-IN", asha_mr_01: "mr-IN", asha_ta_01: "ta-IN" };
      const lb = document.querySelector(`.langBtn[data-lang="${map[S.ashaId] || "hi-IN"}"]`);
      if (lb) selectLang(lb, false);
    }
  }
  document.querySelectorAll(".langBtn").forEach((b) => {
    if (b.dataset.lang === S.lang) selectLang(b, false);
    b.onclick = () => selectLang(b, true);
  });
  document.querySelectorAll(".persona").forEach((b) => {
    if (b.dataset.asha === S.ashaId) selectPersona(b, false);
    b.onclick = () => selectPersona(b, true);
  });

  async function enter() {
    const code = $("code").value.trim() || S.code;
    $("gateMsg").textContent = "";
    try {
      const r = await fetch("/api/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
      if (!r.ok) throw new Error(r.status === 401 ? "Wrong access code" : "Server error " + r.status);
      const j = await r.json();
      S.code = code;
      sessionStorage.setItem("ashaTaiCode", code);
      localStorage.setItem("ashaTaiAsha", S.ashaId);
      localStorage.setItem("ashaTaiLang", S.lang);
      S.asha = j.ashas.find((a) => a.id === S.ashaId) || j.ashas[0];
      showStatus(j.status);
      $("gate").hidden = true; $("app").hidden = false; $("dock").hidden = false; $("menuBtn").hidden = false;
      const lm = LANG_META[S.lang] || LANG_META["hi-IN"];
      $("ashaPill").hidden = false; $("ashaPill").textContent = `${S.asha.name_local} · ${lm.label}`;
      $("lang").textContent = lm.label;
      $("hintLines").innerHTML = (HINTS[S.lang] || HINTS["hi-IN"]).map((h) => `<div class="hintLine">${esc(h)}</div>`).join("");
      if (!localStorage.getItem("ashaTaiGuideSeen")) open("guide");
      applyWearableUi();
      refreshTrail(); clearInterval(S.poll); S.poll = setInterval(() => {
        const waiting = !$("refBanner").hidden && $("refBanner").classList.contains("waiting");
        S.tick = (S.tick || 0) + 1;
        if (!S.live && (waiting || S.tick % 6 === 0)) refreshTrail();
      }, 5000);
    } catch (e) { $("gateMsg").textContent = e.message; }
  }
  function showStatus(st) {
    if (!st) return;
    $("status").textContent = st.budget_reached ? "Demo budget reached: live sessions are closed."
      : `Demo spend $${st.spend_usd.toFixed(2)} of $${st.cap_usd} cap · sessions today ${st.sessions_today}/${st.max_per_day}`;
  }
  async function refreshTrail() {
    try {
      const r = await fetch(`/api/actions?asha_id=${encodeURIComponent(S.asha.id)}`, { headers: { "X-Access-Code": S.code } });
      (await r.json()).actions.forEach(addAction);
    } catch (e) {}
  }

  // ---------------------------------------------------------------- audio
  async function startAudio() {
    S.ctxIn = new AudioContext({ sampleRate: 16000 });
    S.ctxOut = new AudioContext({ sampleRate: 24000 });
    await S.ctxIn.audioWorklet.addModule("/static/recorder-worklet.js");
    await S.ctxOut.audioWorklet.addModule("/static/player-worklet.js");
    S.player = new AudioWorkletNode(S.ctxOut, "player-processor");
    S.player.connect(S.ctxOut.destination);
    S.player.port.onmessage = (e) => { S.playing = !!e.data.playing; setState(); };
    S.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const src = S.ctxIn.createMediaStreamSource(S.stream);
    S.recNode = new AudioWorkletNode(S.ctxIn, "recorder-processor");
    src.connect(S.recNode);
    S.recNode.port.onmessage = (e) => {
      const { pcm, rms } = e.data;
      const micOpen = !S.ptt || S.talking;
      if (!S.playing && !S.ptt) {
        S.noiseFloor = rms < S.noiseFloor ? 0.9 * S.noiseFloor + 0.1 * rms : 0.998 * S.noiseFloor + 0.002 * rms;
        const speaking = rms > Math.max(0.012, S.noiseFloor * 2.5);
        if (speaking) { S.lastVoiceAt = performance.now(); S.awaitingFirstAudio = true; }
        S.voiceActive = speaking;
        const ring = document.querySelector(".mic .ring");
        if (ring && S.live) ring.style.transform = `scale(${1 + Math.min(0.24, rms * 4)})`;
      }
      if (S.ptt && S.talking) {
        const ring = document.querySelector(".mic .ring");
        if (ring) ring.style.transform = `scale(${1 + Math.min(0.24, rms * 4)})`;
      }
      setState();
      if (S.ws && S.ws.readyState === 1) S.ws.send(micOpen ? pcm : new ArrayBuffer(pcm.byteLength));
    };
  }
  function stopAudio() {
    try { S.stream && S.stream.getTracks().forEach((t) => t.stop()); } catch (e) {}
    try { S.ctxIn && S.ctxIn.close(); } catch (e) {}
    try { S.ctxOut && S.ctxOut.close(); } catch (e) {}
    S.stream = S.ctxIn = S.ctxOut = S.player = S.recNode = null; S.playing = false;
  }

  // ---------------------------------------------------------------- session
  async function start() {
    $("mic").disabled = true; $("state").textContent = "Connecting…";
    try { await startAudio(); } catch (e) { toast("Microphone not available: " + e.message); $("mic").disabled = false; setState(); return; }
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    ws.binaryType = "arraybuffer"; S.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({
      type: "start", code: S.code, asha_id: S.asha.id, language: S.lang, wearable_enabled: S.wearable,
    }));
    ws.onmessage = (ev) => (typeof ev.data === "string" ? onEvent(JSON.parse(ev.data)) : onAudio(ev.data));
    ws.onclose = () => finish();
    ws.onerror = () => toast("Connection error");
  }
  function stop() {
    if (S.ws && S.ws.readyState === 1) { try { S.ws.send(JSON.stringify({ type: "stop" })); } catch (e) {} }
    setTimeout(() => { try { S.ws && S.ws.close(); } catch (e) {} }, 500);
    finish();
  }
  function finish() {
    S.live = false; S.ws = null; stopAudio(); clearInterval(S.timer);
    $("mic").disabled = false; $("caption").innerHTML = "&nbsp;"; setState();
  }
  function onAudio(buf) {
    if (!S.player) return;
    if (!S.agentTurnOpen) {
      S.agentTurnOpen = true;
      if (S.awaitingFirstAudio && S.lastVoiceAt) {
        const ms = Math.round(performance.now() - S.lastVoiceAt);
        if (ms > 0 && ms < 15000) recordLatency(ms);
      }
      S.awaitingFirstAudio = false;
    }
    S.player.port.postMessage(buf, [buf]);
  }
  function onEvent(m) {
    switch (m.type) {
      case "ready":
        S.live = true; S.startedAt = Date.now(); $("mic").disabled = false; $("hint").hidden = false;
        S.timer = setInterval(() => {
          const s = Math.floor((Date.now() - S.startedAt) / 1000);
          $("timer").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} / ${Math.floor(m.limits.max_session_s / 60)}:00`;
        }, 1000);
        setState(); break;
      case "transcript": addTranscript(m.who, m.text, m.final); break;
      case "interrupted":
        if (S.player) S.player.port.postMessage({ cmd: "flush" });
        S.agentTurnOpen = false; S.curLine.agent = null; caption("Stopped — listening", "user"); break;
      case "turn_complete": S.agentTurnOpen = false; S.curLine.agent = null; S.curLine.user = null; break;
      case "action": addAction(m.action, true); break;
      case "usage": $("cost").textContent = "$" + m.session_usd.toFixed(3); break;
      case "error": toast(m.message || m.error); break;
      case "closed": toast(`Session ended (${m.reason}) · $${(m.session_usd || 0).toFixed(3)}`); finish(); break;
    }
  }
  function sendText(t) {
    if (!S.ws || S.ws.readyState !== 1) { toast("Start a voice session first"); return; }
    S.ws.send(JSON.stringify({ type: "text", text: t }));
    S.curLine.user = null; addTranscript("user", t, true); S.curLine.user = null;
    S.lastVoiceAt = performance.now(); S.awaitingFirstAudio = true; S.agentTurnOpen = false;
  }

  // ---------------------------------------------------------------- UI state
  function setState() {
    const mic = $("mic");
    mic.classList.remove("live", "thinking", "speaking", "talking");
    mic.classList.toggle("ptt", S.ptt);
    $("endBtn").hidden = !(S.live && S.ptt);
    const lm = LANG_META[S.lang] || LANG_META["hi-IN"];
    let st = "Tap to talk", sub = `${lm.label} · ready for visit`;
    if (S.live && S.ptt) {
      mic.classList.add("live");
      if (S.talking) { mic.classList.add("talking"); st = "Listening"; sub = "Release mic when done"; }
      else if (S.playing) { mic.classList.add("speaking"); st = "तAI speaking"; sub = "Hold mic to interrupt"; }
      else if (S.awaitingFirstAudio && performance.now() - S.lastVoiceAt > 300) {
        mic.classList.add("thinking"); st = "Checking rules"; sub = "Reviewing records & guidelines";
      } else { st = "Hold mic to talk"; sub = "Press, speak, then release"; }
    } else if (S.live) {
      mic.classList.add("live");
      if (S.playing) { mic.classList.add("speaking"); st = "तAI speaking"; sub = "Speak anytime to interrupt"; }
      else if (S.awaitingFirstAudio && !S.voiceActive && performance.now() - S.lastVoiceAt > 600) {
        mic.classList.add("thinking"); st = "Checking rules"; sub = "Reviewing records & guidelines";
      } else { st = "Listening"; sub = "Tap mic to end session"; }
    }
    $("state").textContent = st; $("subState").textContent = sub;
  }
  function recordLatency(ms) {
    S.lat.push(ms);
    const sorted = [...S.lat].sort((a, b) => a - b);
    $("latLast").textContent = ms + " ms"; $("latMed").textContent = sorted[Math.floor((sorted.length - 1) / 2)] + " ms";
  }
  function detectLang(t) {
    if (/[\u0B80-\u0BFF]/.test(t)) return "தமிழ்";
    if (/[\u0900-\u097F]/.test(t))
      return /(आहे|नाही|आहेत|झाले|झाला|केले|करा|कसे|मला|तुम्ही|होय|च्या|काढून|चुक)/.test(t) ? "मराठी" : "हिन्दी";
    return /\b(hai|nahi|ka|ki|ke|haan|kya|aur|bhi|mein|ho|aahe|illa|aama|sari)\b/i.test(t) ? "Code-mixed" : "English";
  }
  function caption(text, who) { const c = $("caption"); c.textContent = text; c.className = "caption " + (who || ""); }
  function addTranscript(who, text, final) {
    const box = $("transcript");
    let el = S.curLine[who];
    if (!el) {
      el = document.createElement("div"); el.className = "line " + who;
      el.innerHTML = `<div class="w">${who === "user" ? "ASHA" : "तAI"}</div><div class="tx"></div>`;
      box.appendChild(el); S.curLine[who] = el;
      if (who === "user") S.curLine.agent = null; else S.curLine.user = null;
    }
    const tx = el.querySelector(".tx");
    tx.textContent = final ? text : tx.textContent + text;
    caption((who === "user" ? "ASHA: " : "तAI: ") + tx.textContent.slice(-90), who);
    if (who === "user") { $("lang").textContent = detectLang(tx.textContent); $("hint").hidden = true; }
    if (final && who === "user") S.curLine.user = null;
    if ($("convo").hidden) $("convoDot").hidden = false;
    box.scrollTop = box.scrollHeight;
  }

  const LABEL = { find_patient: "Patient found", get_patient_summary: "History checked", prepare_visit: "Vitals checked by rules",
    prepare_referral: "Referral prepared", commit_action: "Saved (confirmed by ASHA)", undo_last_action: "Undone",
    referral: "Referral sent", medical_officer: "Medical Officer", approve_referral: "Medical Officer", send_back_referral: "Medical Officer",
    session: "Session", check_scheme_eligibility: "Scheme eligibility", prepare_claim: "Claim draft",
    search_protocols: "Protocol lookup", get_todays_briefing: "Today's list", sync_wearable_data: "Fitbit 7-day sync" };
  const IC_USER = `<svg class="ic xs" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg>`;
  const IC_BOOK = `<svg class="ic xs" viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>`;

  function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
  function langKey() {
    if (S.lang === "en-IN") return "en";
    if (S.lang === "ta-IN") return "ta";
    if (S.lang === "mr-IN") return "mr";
    return "hi";
  }

  function addAction(a, fresh) {
    if (!a || !a.id || a.tool === "session") return;
    const ol = $("trail");
    let li = document.getElementById("act_" + a.id);
    const isNew = !li;
    if (!li) { li = document.createElement("li"); li.id = "act_" + a.id; ol.prepend(li); li.onclick = () => li.classList.toggle("open"); }
    li.className = (a.state || "info") + (li.classList.contains("open") ? " open" : "");
    const t = a.at ? new Date(a.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
    const more = [a.heard && `Heard: ${esc(a.heard)}`, a.confirmation && `ASHA said: “${esc(a.confirmation)}”`,
      a.note && `Note: ${esc(a.note)}`, `${esc(a.outcome)} · ${t}`].filter(Boolean).join("<br>");
    li.innerHTML = `<div class="h"><span class="t">${esc(LABEL[a.tool] || a.tool)}</span>${a.latency_ms != null ? `<span class="ms">${a.latency_ms} ms</span>` : ""}</div>
      <div class="s">${esc(a.summary || a.outcome)}</div>${a.human ? `<span class="badge">${IC_USER} ${esc(a.human)}</span>` : ""}<div class="more">${more}</div>`;
    if (a.undoes) { const u = document.getElementById("act_" + a.undoes); if (u) u.classList.add("undone"); if (a.summary && /Referral/.test(a.summary)) setBanner(null); }
    if (a.state === "undone") li.classList.add("undone");
    if (a.triage && (fresh || isNew)) showTriage(a);
    if (a.wearable && (fresh || isNew)) showWearable(a.wearable);
    if (a.tool === "referral" && a.outcome === "pending_approval") setBanner("waiting", `Awaiting Medical Officer · ${a.human ? a.human.replace("Awaiting ", "") : ""}`);
    if (a.outcome === "approved" || a.outcome === "sent_back") {
      setBanner(a.outcome, (a.outcome === "approved" ? "Approved: " : "Sent back: ") + (a.human || a.summary) + (a.note ? ` — ${a.note}` : ""));
      if (isNew && S.seen.size) { li.classList.add("flash"); if (navigator.vibrate) navigator.vibrate([120, 60, 120]); toast(a.human || "Referral updated"); }
    }
    S.seen.add(a.id);
    $("actCount").textContent = ol.children.length;
  }
  function setBanner(kind, text) {
    const b = $("refBanner");
    if (!kind) { b.hidden = true; return; }
    b.hidden = false; b.className = "refBanner " + kind; b.textContent = text;
    $("triageCard").hidden = false;
  }
  function showTriage(a) {
    const tri = a.triage, card = $("triageCard");
    card.hidden = false; card.className = "card triage " + tri.level; $("hint").hidden = true;
    $("triageChip").className = "chip " + tri.level; $("triageChip").textContent = tri.level;
    $("triagePatient").textContent = (a.summary || "").split(":")[0];
    const lk = langKey();
    $("triageRules").innerHTML = (tri.rules || []).map((r) => {
      const txt = r["why_" + lk] || r.why_en || r.why_hi;
      return `<li>${esc(txt)}<span class="src">${esc(r.id)} · ${esc(r.source)}</span></li>`;
    }).join("") || "<li>No danger-sign rule fired.</li>";
    $("triageRules").querySelectorAll("li").forEach((li) => (li.onclick = () => li.classList.toggle("full")));
    if (tri.level === "RED" && navigator.vibrate) navigator.vibrate(200);
    if (tri.level !== "RED") setBanner(null);
  }
  function showWearable(w) {
    const card = $("wearableCard");
    if (!w || w.status === "no_wearable") { card.hidden = true; return; }
    const anoms = w.anomalies || [];
    const anomMetrics = new Set(anoms.map((a) => a.metric));
    const hasAlert = anoms.length > 0 || (w.corroboration && w.corroboration.wearable_alert);
    card.hidden = false; card.className = "card wearableCard" + (hasAlert ? " alert" : "");
    $("wBadge").textContent = anoms.length ? `Experimental · Fitbit · ${anoms.length} trend alert${anoms.length > 1 ? "s" : ""}` : "Experimental · Fitbit 7-day · Stable";
    $("wPatient").textContent = w.patient_name || (w.patient && w.patient.name) || "";
    const wpid = w.patient_id || (w.patient && w.patient.patient_id);
    if (wpid && [...$("wearablePatient").options].some((o) => o.value === wpid)) $("wearablePatient").value = wpid;
    $("wWindow").textContent = w.window_start && w.window_end ? `${w.window_start} to ${w.window_end}` : "";
    $("wDevice").textContent = w.device || "";
    const order = ["resting_hr_bpm", "spo2_pct", "skin_temp_delta_c", "breathing_rate_rpm", "hrv_rmssd_ms", "sleep_hours", "steps"];
    const trends = w.trends || {};
    $("wGrid").innerHTML = order.filter((k) => trends[k]).map((k) => {
      const t = trends[k];
      const dir = t.direction === "rising" ? "Up" : t.direction === "falling" ? "Down" : "Stable";
      const dp = ["resting_hr_bpm", "hrv_rmssd_ms", "steps"].includes(k) ? 0 : 1;
      const fmt = (x) => Number(x).toFixed(dp);
      const val = k === "skin_temp_delta_c" ? `${t.visit_day >= 0 ? "+" : ""}${fmt(t.visit_day)}°C` : `${fmt(t.visit_day)} ${t.unit}`;
      const base = k === "skin_temp_delta_c" ? `${t.baseline >= 0 ? "+" : ""}${fmt(t.baseline)}°C` : fmt(t.baseline);
      return `<div class="wMetric${anomMetrics.has(k) ? " warn" : ""}"><div class="wl">${esc(t.label)}</div>`
        + `<div class="wv">${esc(val)}</div><div class="wd">${dir} · 7d base ${esc(base)}</div></div>`;
    }).join("");
    const corr = w.corroboration, cEl = $("wCorr");
    if (corr && corr.status && corr.status !== "no_wearable_data") {
      cEl.hidden = false;
      const isWarn = corr.status === "check_discrepancy" || corr.status === "corroborated_with_extra_checks";
      cEl.className = "wCorr" + (isWarn ? " warn" : "");
      const txt = corr.status === "corroborated" ? "Corroborated with ASHA's visit measurements"
        : corr.status === "corroborated_with_extra_checks" ? "Partly corroborated — extra Fitbit checks recommended"
        : corr.status === "check_discrepancy" ? "Discrepancy — Fitbit trend anomaly not yet checked today"
        : "7-day Fitbit baseline stable";
      cEl.textContent = txt + (corr.discrepancies && corr.discrepancies.length ? ` · ${corr.discrepancies[0]}` : "");
    } else { cEl.hidden = true; }
    const lk = langKey();
    $("wAnom").innerHTML = anoms.map((a) => {
      const sum = a["summary_" + lk] || a.summary_en;
      const chk = a["asha_check_" + lk] || a.asha_check_en;
      return `<li><b>${esc(sum)}</b><span class="src">Check: ${esc(chk)} (${esc(a.id)})</span></li>`;
    }).join("") || "<li>No multi-day wearable anomaly detected over the past 7 days.</li>";
    const rag = w.protocol_rag || [], rEl = $("wRag");
    if (rag.length) {
      rEl.hidden = false;
      rEl.innerHTML = `<div class="wRagTitle">${IC_BOOK}<span>Medical Protocol RAG (MoHFW / NHM)</span></div>` + rag.map((p) =>
        `<div class="wRagItem">${esc(p.text)}<span class="src">${esc(p.source)}</span></div>`
      ).join("");
    } else { rEl.hidden = true; }
  }
  async function loadWearablePatients() {
    if (!S.asha || !S.code) return;
    try {
      const r = await fetch(`/api/patients?asha_id=${encodeURIComponent(S.asha.id)}`, { headers: { "X-Access-Code": S.code } });
      if (!r.ok) return;
      S.patients = (await r.json()).patients || [];
      const sel = $("wearablePatient");
      sel.innerHTML = S.patients.map((p) =>
        `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.village)})${p.has_wearable ? " · Fitbit" : " · No device"}</option>`
      ).join("");
    } catch (e) {}
  }
  async function syncSelectedWearable() {
    const pid = $("wearablePatient").value;
    if (!pid) return;
    $("wearableSyncBtn").disabled = true;
    try {
      const r = await fetch(`/api/wearable/${encodeURIComponent(pid)}`, { headers: { "X-Access-Code": S.code } });
      const j = await r.json();
      if (j.status === "no_wearable") { $("wearableCard").hidden = true; toast(j.message || "No Fitbit linked"); }
      else { showWearable(j); toast(`Synced ${j.window_days}-day Fitbit trends for ${j.patient.name}`); }
    } catch (e) { toast("Fitbit sync failed"); }
    finally { $("wearableSyncBtn").disabled = false; }
  }
  function applyWearableUi() {
    $("wearableToggle").checked = S.wearable;
    $("wearableControls").hidden = !S.wearable;
    if (S.wearable) loadWearablePatients();
    else $("wearableCard").hidden = true;
  }

  function toast(t) { const el = $("toast"); el.textContent = t; el.hidden = false; clearTimeout(S.tt); S.tt = setTimeout(() => (el.hidden = true), 3500); }
  function open(id) { $(id).hidden = false; }
  document.querySelectorAll(".sheet").forEach((sh) => sh.addEventListener("click", (e) => {
    if (e.target === sh || e.target.hasAttribute("data-close")) { sh.hidden = true; if (sh.id === "guide") localStorage.setItem("ashaTaiGuideSeen", "1"); }
  }));
  document.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => open(b.dataset.open)));
  document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    $("trail").hidden = t.dataset.tab !== "trail"; $("convo").hidden = t.dataset.tab !== "convo";
    if (t.dataset.tab === "convo") $("convoDot").hidden = true;
  }));

  // ---------------------------------------------------------------- wire up
  $("helpBtn").onclick = () => open("guide");
  $("menuBtn").onclick = async () => { open("menu"); try { showStatus(await (await fetch("/api/status")).json()); } catch (e) {} };
  $("enter").onclick = enter;
  $("code").addEventListener("keydown", (e) => { if (e.key === "Enter") enter(); });
  if (S.code) $("code").value = S.code;
  const mic = $("mic");
  mic.onclick = () => { if (S.ptt && S.live) return; (S.live || S.ws ? stop() : start()); };
  const talkStart = (e) => {
    if (!(S.ptt && S.live)) return;
    e.preventDefault(); S.talking = true; S.voiceActive = true;
    try { mic.setPointerCapture(e.pointerId); } catch (x) {}
    if (navigator.vibrate) navigator.vibrate(15);
    setState();
  };
  const talkEnd = () => {
    if (!S.talking) return;
    S.talking = false; S.voiceActive = false; S.lastVoiceAt = performance.now(); S.awaitingFirstAudio = true;
    S.agentTurnOpen = false; setState();
  };
  mic.addEventListener("pointerdown", talkStart);
  mic.addEventListener("pointerup", talkEnd);
  mic.addEventListener("pointercancel", talkEnd);
  mic.addEventListener("contextmenu", (e) => { if (S.ptt) e.preventDefault(); });
  $("endBtn").onclick = () => { S.talking = false; stop(); };
  $("ptt").checked = S.ptt;
  $("ptt").onchange = (e) => {
    S.ptt = e.target.checked; S.talking = false; localStorage.setItem("ashaTaiPtt", S.ptt ? "1" : "0");
    toast(S.ptt ? "Hold-to-talk enabled for noisy rooms" : "Hands-free mode enabled"); setState();
  };
  $("wearableToggle").checked = S.wearable;
  $("wearableToggle").onchange = (e) => {
    S.wearable = e.target.checked; localStorage.setItem("ashaTaiWearable", S.wearable ? "1" : "0");
    applyWearableUi();
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ type: "set_wearable", enabled: S.wearable }));
    toast(S.wearable ? "Fitbit 7-day trend sync enabled" : "Fitbit sync disabled");
  };
  $("wearableSyncBtn").onclick = syncSelectedWearable;
  $("textForm").onsubmit = (e) => { e.preventDefault(); const t = $("textIn").value.trim(); if (t) { sendText(t); $("textIn").value = ""; } };
  $("switchAsha").onclick = () => { if (S.live) stop(); $("menu").hidden = true; $("app").hidden = true; $("dock").hidden = true;
    $("gate").hidden = false; $("menuBtn").hidden = true; $("ashaPill").hidden = true; $("trail").innerHTML = ""; $("triageCard").hidden = true; $("wearableCard").hidden = true; clearInterval(S.poll); };
  $("reset").onclick = async () => {
    if (S.live) { toast("End the live session first"); return; }
    $("status").textContent = "Resetting…";
    const r = await fetch("/api/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: S.code }) });
    $("status").textContent = r.ok ? "Demo data restored." : "Reset failed (" + r.status + ")";
    $("trail").innerHTML = ""; $("triageCard").hidden = true; $("wearableCard").hidden = true; $("hint").hidden = false; $("actCount").textContent = "0";
    if (S.wearable) loadWearablePatients();
  };
  setInterval(() => { if (S.live) setState(); }, 250);
})();
