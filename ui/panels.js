"use strict";
// Bölümler: sol şeritte 8 bölüm, her biri yan panelde canlı bilgi + düğmeler. Ctrl+K: tüm işlerde arama.
// Her düğme yazı kutusuna komut koyup gönderir: sesli/yazılı komutla aynı yol (onaylar, geri alma, kayıt).
(() => {
  const $ = id => document.getElementById(id);
  const api = () => window.pywebview && window.pywebview.api;
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fold = s => String(s).toLocaleLowerCase("tr").normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ı/g, "i");
  const I = {
    pc: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    bell: '<circle cx="12" cy="13" r="7"/><path d="M12 9v4l2.5 2M5 4 3 6m16-2 2 2"/>',
    file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    music: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    auto: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
    pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    mem: '<path d="M12 4a5 5 0 0 0-5 5c0 2 1 3 1 5v2h8v-2c0-2 1-3 1-5a5 5 0 0 0-5-5zM9 20h6"/>',
    chat: '<path d="M4 5h16v11H8l-4 4z"/>',
    vol: '<path d="M11 5 6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4 12H2M22 12h-2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5"/>',
    wifi: '<path d="M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.5" r=".8"/>',
    bt: '<path d="m7 7 10 10-5 5V2l5 5L7 17"/>',
    moon: '<path d="M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z"/>',
    dnd: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
    plane: '<path d="M10 3.5a1.5 1.5 0 0 1 3 0V9l8 5v2l-8-2.5V19l2 1.5V22l-3.5-1-3.5 1v-1.5l2-1.5v-5.5L2 16v-2l8-5z"/>',
  };
  const ic = k => `<svg viewBox="0 0 24 24">${I[k]}</svg>`;
  const SECTIONS = [["pc", "Bilgisayar"], ["bell", "Hatırlatmalar"], ["file", "Dosyalar ve belgeler"], ["music", "Müzik"],
                    ["auto", "Otomasyon"], ["pulse", "Durum ve bakım"], ["mem", "Hafıza"]];
  const NAMES = Object.fromEntries([["chat", "Sohbet"], ...SECTIONS]);
  let catalog = [], current = "chat", timer = null;

  // ---------- komut gönder: yazı kutusundan, yani normal mesaj yolu ----------
  function run(cmd) {
    const box = $("in");
    box.value = cmd; $("f").requestSubmit();
  }
  function fill(text) {                                   // "… çal": kullanıcı tamamlar
    const box = $("in");
    box.value = text; box.focus();
    const at = text.startsWith(" ") ? 0 : text.length;
    box.setSelectionRange(at, at); box.dispatchEvent(new Event("input"));
  }
  function act(c) { c.fill ? fill(c.fill) : run(c.cmd); }

  // ---------- şerit ----------
  $("railSecs").innerHTML = SECTIONS.map(([k, n]) => `<button data-sec="${k}" data-name="${n}">${ic(k)}</button>`).join("");
  document.querySelectorAll("nav.rail [data-sec], #railChat").forEach(b =>
    b.onclick = () => open(b.dataset.sec || "chat"));
  $("theme").dataset.name = "Açık / koyu"; $("theme").ariaLabel = "Açık / koyu"; $("theme").removeAttribute("title");

  function open(sec) {
    current = sec;
    document.body.classList.remove("collapsed");
    document.querySelectorAll("nav.rail button").forEach(b => b.classList.toggle("on", (b.dataset.sec || (b.id === "railChat" && "chat")) === sec));
    $("chatSide").hidden = sec !== "chat"; $("secSide").hidden = sec === "chat";
    clearInterval(timer);
    if (sec === "chat") { $("in").focus(); return; }
    render(sec, null); load(sec);
    timer = setInterval(() => { if (!document.hidden) load(sec); }, 10000);
  }
  async function load(sec) {
    if (!api() || !api().panel) return;
    try { const d = await api().panel(sec); if (current === sec) render(sec, d); } catch (e) { /* panel açık kalır */ }
  }

  // ---------- paneller ----------
  const groups = sec => {
    const out = {};
    for (const c of catalog.filter(c => c.sec === sec && !c.hidden)) (out[c.group] ||= []).push(c);
    return Object.entries(out).map(([g, list]) => `<div class="group">${esc(g)}</div><div class="acts">${list.map(c =>
      `<button class="act${c.risk ? " risk" : ""}" data-i="${catalog.indexOf(c)}" title="${esc(c.fill ? "Yazı kutusuna koyar: " + c.fill : c.cmd)}">${esc(c.label)}</button>`).join("")}</div>`).join("");
  };
  const meter = (name, val, pct) => `<div class="row">${name}<span class="val">${val}</span></div><div class="meter"><i style="width:${Math.max(0, Math.min(100, pct))}%"></i></div>`;
  const wait = d => d ? "" : `<p class="muted">Okunuyor…</p>`;
  const LIVE = {
    pc: d => {
      if (!d) return wait(d);
      const slider = (k, icon, name, v, cmd) => v == null ? "" :
        `<div class="row">${ic(icon)}${name}<span class="val" id="v_${k}">${v}</span></div>
         <input type="range" min="0" max="100" value="${v}" data-cmd="${cmd}" data-k="${k}">`;
      const radio = (k, icon, name, on, word) => on == null ? "" :
        `<button class="tg${on ? " on" : ""}" data-run="${word} ${on ? "kapat" : "aç"}">${ic(icon)}${name}<span>${on ? "Açık" : "Kapalı"}</span></button>`;
      const two = (icon, name, word) => `<div class="tg two">${ic(icon)}${name}<span><a data-run="${word} aç">Aç</a> · <a data-run="${word} kapat">Kapat</a></span></div>`;
      return `<div class="ctl">${slider("vol", "vol", "Ses", d.volume, "sesi yüzde {} yap")}${slider("br", "sun", "Parlaklık", d.brightness, "parlaklığı yüzde {} yap")}</div>
        <div class="toggles">${radio("wifi", "wifi", "Wi-Fi", d.wifi, "wifiyi")}${radio("bt", "bt", "Bluetooth", d.bluetooth, "bluetoothu")}
        ${two("moon", "Gece ışığı", "gece ışığını")}${two("dnd", "Rahatsız etme", "rahatsız etme modunu")}${two("plane", "Uçak modu", "uçak modunu")}</div>`;
    },
    bell: d => {
      if (!d) return wait(d);
      const rows = d.items.map(i => `<div class="item"><span class="when">${esc(i.when)}</span><span class="txt">${esc(i.label)}${i.repeat ? ` <em>· ${esc(i.repeat)}</em>` : ""}</span>
        ${i.id != null ? `<button class="x" data-rm="${i.id}" title="Sil">×</button>` : ""}</div>`).join("");
      const sk = d.skills.map(i => `<div class="item"><span class="when">${esc(i.when)}</span><span class="txt">${esc(i.label)} <em>· beceri</em></span></div>`).join("");
      return (rows || sk) ? rows + sk : `<p class="muted">Bekleyen hatırlatma yok.</p>`;
    },
    file: d => !d ? wait(d) : (d.recent.length ? `<div class="group">Son dosyalar</div>` + d.recent.map((f, i) =>
        `<button class="item" data-open="${i}" title="${esc(f.path)}"><span class="txt">${esc(f.name)}</span><small>${esc(f.when)}</small></button>`).join("") : "")
      + (d.watches.length ? `<div class="group">İzlenen klasörler</div>` + d.watches.map(w => `<div class="item"><span class="txt">${esc(w)}</span></div>`).join("") : ""),
    music: d => !d ? wait(d) : d.now ? `<div class="ctl"><small class="muted">${d.now.playing ? "Şu an çalan" : "Duraklatıldı"}</small>
        <div class="np">${esc(d.now.title)}</div><div class="muted">${esc(d.now.artist)}</div></div>` : `<p class="muted">Şu an bir şey çalmıyor.</p>`,
    auto: d => {
      if (!d) return wait(d);
      const jobs = (d.jobs || []).map(j => `<div class="job"><b>${esc(j.label)}</b><small>${esc(j.status)}${j.pct ? ` · %${j.pct}` : ""}${d.paused ? " · bekletiliyor" : ""}</small><div class="meter"><i style="width:${j.pct}%"></i></div></div>`).join("");
      const rt = (d.routines || []).map(r => `<button class="item" data-run="${esc(r.name)} rutinini çalıştır"><span class="txt">${esc(r.name)}</span><small>${r.steps} adım ▸</small></button>`).join("");
      const sk = (d.skills || []).map(s => `<div class="item" title="${esc(s.about)}"><span class="txt">${esc(s.name)}</span></div>`).join("");
      return (jobs ? `<div class="group">Çalışan işler</div>${jobs}` : "") + (rt ? `<div class="group">Rutinler</div>${rt}` : "")
        + (sk ? `<div class="group">Beceriler</div>${sk}` : "") || `<p class="muted">Çalışan iş, rutin ya da beceri yok.</p>`;
    },
    pulse: d => {
      if (!d) return wait(d);
      let m = "";
      if (d.cpu != null) m += meter("İşlemci", `%${Math.round(d.cpu)}`, d.cpu);
      if (d.mem != null) m += meter("Bellek", `%${Math.round(d.mem)}`, d.mem);
      if (d.gpu) m += meter("Ekran kartı belleği", `${d.gpu.used} / ${d.gpu.total} GB`, 100 * d.gpu.used / d.gpu.total);
      if (d.disk) m += meter("Disk C:", `${d.disk.free} GB boş`, d.disk.pct);
      if (d.battery) m += meter("Pil", `%${d.battery.pct}${d.battery.plugged ? " · şarjda" : ""}`, d.battery.pct);
      const ch = (d.changes || []).map(c => `<div class="item"><span class="when">${esc(c.when)}</span><span class="txt">${esc(c.what)}</span>${c.undo ? `<button class="undo" data-run="${esc(c.undo)}">↶ geri al</button>` : ""}</div>`).join("");
      return `<div class="ctl">${m}</div>` + (ch ? `<div class="group">Son değişiklikler</div>${ch}` : "");
    },
    mem: d => !d ? wait(d) : `<div class="group">Mira'nın hatırladıkları</div>` + ((d.facts || []).map(f => `<div class="item"><span class="txt">${esc(f)}</span></div>`).join("")
      || `<p class="muted">Henüz bir şey hatırlamıyorum.</p>`) + `<div class="acts"><button class="act" id="memEdit">Ayarlar'da düzenle</button></div>`,
  };
  let lastData = {};
  function render(sec, d) {
    if (d) lastData[sec] = d; else d = lastData[sec];
    const side = $("secSide"), keep = side.scrollTop;
    side.innerHTML = `<div class="sec-title">${NAMES[sec]}</div><div class="live">${LIVE[sec](d)}</div>${groups(sec)}`;
    side.scrollTop = keep;
  }
  $("secSide").addEventListener("click", e => {
    const t = e.target.closest("[data-i],[data-run],[data-rm],[data-open],#memEdit");
    if (!t) return;
    if (t.dataset.i) act(catalog[+t.dataset.i]);
    else if (t.dataset.run) run(t.dataset.run);
    else if (t.dataset.rm) api() && api().timer_remove(+t.dataset.rm).then(() => load(current));
    else if (t.dataset.open) api() && api().open_recent(+t.dataset.open);
    else if (t.id === "memEdit") $("settings").click();
  });
  $("secSide").addEventListener("input", e => {
    if (e.target.type === "range") $("v_" + e.target.dataset.k).textContent = e.target.value;
  });
  $("secSide").addEventListener("change", e => {                // bırakınca bir kez gönder
    if (e.target.type === "range") run(e.target.dataset.cmd.replace("{}", e.target.value));
  });

  // ---------- Ctrl+K ----------
  const veil = document.createElement("div");
  veil.id = "palette"; veil.hidden = true;
  veil.innerHTML = `<div class="pal" role="dialog" aria-label="İş ara"><input id="pq" placeholder="Bir iş arayın: parlaklık, yedek, PDF, şarkı…" autocomplete="off">
    <div id="pres"></div><div class="pfoot"><span>↑↓ seç</span><span>Enter çalıştır</span><span>Esc kapat</span><span class="grow"></span><span id="pcount"></span></div></div>`;
  document.body.append(veil);
  let hits = [], sel = 0;
  function draw() {
    const q = fold($("pq").value.trim()), words = q.split(/\s+/).filter(Boolean);
    hits = catalog.filter(c => words.every(w => fold(`${c.label} ${c.secName} ${c.group} ${c.cmd}`).includes(w))).slice(0, 10);
    sel = Math.max(0, Math.min(sel, hits.length - 1));
    $("pres").innerHTML = hits.map((c, i) => `<div class="res${i === sel ? " sel" : ""}" data-h="${i}"><span class="ic">${ic(c.sec)}</span>
      <span>${esc(c.label)}${c.risk ? ' <em>· onay ister</em>' : ""}</span><small>${esc(c.secName)}</small></div>`).join("")
      + (q ? `<div class="res ask${hits.length ? "" : " sel"}" data-h="-1"><span class="ic">${ic("chat")}</span><span>Mira'ya söyle: “${esc($("pq").value.trim())}”</span></div>` : "");
    $("pcount").textContent = `${catalog.length} iş`;
  }
  function choose(i) {
    const text = $("pq").value.trim();
    close();
    if (i >= 0 && hits[i]) act(hits[i]); else if (text) run(text);
  }
  function openK() { veil.hidden = false; $("pq").value = ""; sel = 0; draw(); setTimeout(() => $("pq").focus(), 10); }
  function close() { veil.hidden = true; }
  $("pq").oninput = () => { sel = 0; draw(); };
  $("pres").onclick = e => { const r = e.target.closest("[data-h]"); if (r) choose(+r.dataset.h); };
  veil.onclick = e => { if (e.target === veil) close(); };
  $("findBtn").onclick = openK;
  addEventListener("keydown", e => {
    if (e.ctrlKey && e.key.toLowerCase() === "k") { e.preventDefault(); openK(); return; }
    if (veil.hidden) return;
    if (e.key === "Escape") { e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown") { sel = Math.min(sel + 1, hits.length - ($("pq").value.trim() ? 0 : 1)); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); draw(); e.preventDefault(); }
    else if (e.key === "Enter") { e.preventDefault(); choose(sel < hits.length ? sel : -1); }
  }, true);

  // ---------- sohbet: onay düğmeleri, sonuç etiketleri ----------
  const lastMira = () => [...document.querySelectorAll("#col .msg.mira:not(.typing)")].pop();
  function ask(options) {                                     // ["Evet", "Hayır"]: bekleyen onay
    const m = lastMira(); if (!m) return;
    const row = document.createElement("div"); row.className = "answers";
    for (const o of options) {
      const b = document.createElement("button"); b.className = o === options[0] ? "btn main" : "btn ghost"; b.textContent = o;
      b.onclick = () => { row.remove(); run(o.toLocaleLowerCase("tr")); };
      row.append(b);
    }
    m.append(row); $("log").scrollTop = $("log").scrollHeight;
  }
  function chips(list) {                                      // [{text}|{undo, text}]
    const m = lastMira(); if (!m || !list.length) return;
    const row = document.createElement("div"); row.className = "chips";
    for (const c of list) {
      const s = document.createElement(c.undo ? "button" : "span");
      s.className = c.undo ? "chip undo" : "chip"; s.textContent = c.undo ? "↶ Geri al" : `✓ ${c.text}`;
      if (c.undo) { s.title = c.text; s.onclick = () => { s.disabled = true; run(c.undo); }; }
      row.append(s);
    }
    m.append(row); $("log").scrollTop = $("log").scrollHeight;
  }
  // yeni mesaj gelince eski cevapsız onay düğmeleri kalkar
  new MutationObserver(() => {
    const rows = document.querySelectorAll("#col .answers");
    rows.forEach((r, i) => { if (r.closest(".msg") !== lastMira()) r.remove(); });
  }).observe($("col"), { childList: true });

  // ---------- dinleme şeridi: gerçek mikrofon seviyesi ----------
  const cv = $("lwave"), cx = cv.getContext("2d");
  let mic = 0, listening = false, drawing = false;
  function wave(now) {
    const r = devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== w * r) { cv.width = w * r; cv.height = h * r; }
    cx.setTransform(r, 0, 0, r, 0, 0); cx.clearRect(0, 0, w, h);
    cx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#7F77DD";
    cx.lineWidth = 1.6; cx.beginPath();
    const lv = .08 + mic;
    for (let x = 0; x <= w; x += 2) {
      const env = Math.sin(x / w * Math.PI), y = h / 2 + Math.sin(x * .25 + now / 80) * env * h * .45 * Math.min(1, lv);
      x ? cx.lineTo(x, y) : cx.moveTo(x, y);
    }
    cx.stroke(); mic *= .88;
    if (listening) requestAnimationFrame(wave); else drawing = false;
  }
  const baseState = window.mira.state, baseAdd = window.mira.add;
  window.mira.state = s => {
    baseState(s);
    listening = s === "listening";
    $("listen").classList.toggle("off", !listening);
    if (listening) { $("heard").textContent = ""; if (!drawing) { drawing = true; requestAnimationFrame(wave); } }
  };
  window.mira.add = (role, text, ok = true) => {
    if (role === "me" && listening) $("heard").textContent = text;
    baseAdd(role, text, ok);
  };
  Object.assign(window.mira, {
    ask, chips, open,
    mic: v => { mic = Math.max(mic, Math.min(1, v)); window.mira.level(v * .6); },  // sıvı küre de sesle dalgalanır
    panelRefresh: () => current !== "chat" && load(current),
  });

  async function boot() {
    if (api() && api().catalog) catalog = await api().catalog();
  }
  addEventListener("pywebviewready", boot);
  window.miraPanels = { open, setCatalog: c => { catalog = c; }, openK };
})();
