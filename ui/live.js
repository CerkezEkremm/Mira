"use strict";
// Sağ canlı sütun, öneriler ve cevap altındaki saat; hepsi gerçek veri, gelmeyen parça gösterilmez.
(() => {
  const $ = id => document.getElementById(id);
  const api = () => window.pywebview && window.pywebview.api;
  const run = cmd => { $("in").value = cmd; $("f").requestSubmit(); };
  const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  let np = null, npAt = 0;

  function music(now) {
    np = now; npAt = performance.now();
    $("lMusic").hidden = !now || !(now.title || now.artist);
    if ($("lMusic").hidden) return;
    $("npTitle").textContent = now.title || "Bilinmeyen parça";
    $("npArtist").textContent = now.artist || "";
    $("npEq").classList.toggle("on", !!now.playing);
    $("npPlay").dataset.run = now.playing ? "şarkıyı durdur" : "müziği devam ettir";
    $("npPlay").innerHTML = now.playing ? '<svg viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>'
                                        : '<svg viewBox="0 0 24 24"><path d="m7 5 12 7-12 7z"/></svg>';
    tick();
  }
  function tick() {
    const ok = np && np.dur > 0 && np.pos != null;
    $("npProg").hidden = !ok;
    if (!ok) { $("npTime").textContent = ""; return; }
    const pos = Math.min(np.dur, np.pos + (np.playing ? (performance.now() - npAt) / 1000 : 0));
    $("npBar").style.width = `${100 * pos / np.dur}%`;
    $("npTime").textContent = `${mmss(pos)} / ${mmss(np.dur)}`;
  }
  setInterval(() => { if (np && np.playing && !document.hidden) tick(); }, 1000);

  function ring(id, pct, small) {
    const g = $(id);
    g.hidden = pct == null; if (g.hidden) return false;
    const r = g.querySelector(".ring"), p = Math.max(0, Math.min(100, Math.round(pct)));
    r.style.setProperty("--p", p); r.dataset.v = p;
    g.querySelector("small").textContent = small;
    return true;
  }
  function system(d) {
    const fmt = n => String(n).replace(".", ",");
    const shown = [
      ring("gCpu", d.cpu, `%${Math.round(d.cpu)}`),
      ring("gGpu", d.gpu ? 100 * d.gpu.used / d.gpu.total : null, d.gpu ? `${fmt(d.gpu.used)} / ${fmt(d.gpu.total)} GB` : ""),
      ring("gMem", d.mem ? d.mem.pct : null, d.mem ? `${fmt(d.mem.used)} / ${d.mem.total} GB` : ""),
      ring("gVol", d.volume, `%${d.volume}`),
    ];
    $("lSys").hidden = !shown.some(Boolean);
  }

  ["gCpu", "gGpu", "gMem", "gVol"].forEach(id => { $(id).querySelector(".ring").dataset.v = "…"; });   // ilk ölçüme kadar

  const DOTS = ["#ED93B1", "#85B7EB", "#A78BFA"];
  function upcoming(items) {
    const list = (items || []).slice(0, 4);
    $("upList").innerHTML = list.length ? "" : '<p class="muted">Bekleyen hatırlatma yok.<br><small>“Yarın 9’da toplantıyı hatırlat” diyebilirsiniz.</small></p>';
    list.forEach((u, i) => {
      const row = document.createElement("div");
      row.innerHTML = `<time></time><span class="dot" style="background:${DOTS[i % 3]}"></span><span class="txt"></span>`;
      row.querySelector("time").textContent = u.when; row.querySelector(".txt").textContent = u.label;
      $("upList").append(row);
    });
  }

  async function load() {
    if (!api() || !api().live || document.hidden || document.body.classList.contains("voice")) return;
    try {
      const d = await api().live();
      if (d && !d.error && Object.keys(d).length) { music(d.now); system(d); }
      if (api().upcoming) upcoming(await api().upcoming());
    } catch (e) { /* sütun eski hâliyle kalır */ }
  }
  setInterval(load, 5000);
  addEventListener("visibilitychange", load);                            // pencere açılır açılmaz ölçümler gelsin

  $("live").addEventListener("click", e => {
    const b = e.target.closest("[data-run]");
    if (b) { e.stopPropagation(); run(b.dataset.run); setTimeout(load, 1500); return; }
    const card = e.target.closest("[data-sec]");
    if (card && window.miraPanels) window.miraPanels.open(card.dataset.sec);
  });

  function suggest(list) {
    $("sugg").replaceChildren(...list.map(s => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = s.label; b.title = s.cmd;
      b.onclick = () => run(s.cmd); return b;
    }));
  }

  function meta(clock, ms) {
    const m = [...document.querySelectorAll("#col .msg.mira:not(.typing)")].pop();
    if (!m || m.querySelector(".meta")) return;
    const s = document.createElement("small"); s.className = "meta";
    s.textContent = `${clock} · ${ms} ms`; s.title = "Komutun anlaşılma süresi";
    m.append(s);
  }

  addEventListener("pywebviewready", async () => {
    if (api().suggestions) suggest(await api().suggestions());
    load();
  });
  Object.assign(window.mira, { meta, liveRefresh: load });
  window.miraLive = { music, system, upcoming, suggest, meta };
})();
