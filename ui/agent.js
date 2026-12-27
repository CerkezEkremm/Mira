"use strict";
// Ajan modu: binlerce parçacıktan küre; çevresinde CPU / sıcaklık / GPU / bellek parçacık yayları (uçta etiket),
// dış yörüngede en çok işlemci kullanan işlemler uydu olarak döner. Python mira.agentStats(...) ile besler.
(() => {
  const root = document.createElement("div");
  root.id = "agent";
  root.innerHTML = `<canvas id="agentFx"></canvas>
    <div class="a-top"><span><b>MİRA // AJAN</b> <span id="aState">· AKTİF</span></span><span id="aUp">00:00:00</span></div>
    <div class="a-mode">PERFORMANS · <b id="aMode">okunuyor…</b></div>
    <div class="a-say" id="aSay"></div>
    <div class="a-bottom"><span id="aLog">&gt; sensörler bağlanıyor</span><button id="aExit">ESC · NORMAL MOD</button></div>`;
  document.body.append(root);

  const cv = root.querySelector("#agentFx"), x = cv.getContext("2d"), $a = id => root.querySelector("#" + id);
  const MONO = 'ui-monospace, "Cascadia Mono", Consolas, monospace';
  let W = 0, H = 0, R = 0, on = false, raf = 0, form = 0, rot = 0, t0 = 0, lvl = 0;

  function resize() {
    const d = devicePixelRatio || 1;
    W = cv.clientWidth; H = cv.clientHeight; cv.width = W * d; cv.height = H * d;
    x.setTransform(d, 0, 0, d, 0, 0); R = Math.min(W, H) * 0.2;
  }
  addEventListener("resize", () => on && resize());

  // küre: Fibonacci dağılımı; giriş için dağınık başlangıç noktaları
  const N = 4200, golden = Math.PI * (3 - Math.sqrt(5));
  const pts = Array.from({ length: N }, (_, i) => {
    const y = 1 - 2 * (i + .5) / N, r = Math.sqrt(1 - y * y), t = golden * i;
    return { sx: Math.cos(t) * r, sy: y, sz: Math.sin(t) * r, cx: (Math.random() - .5) * 4.4,
             cy: (Math.random() - .5) * 2.8, cz: (Math.random() - .5) * 3, j: Math.random() * 6.283 };
  });
  const gauges = [
    { n: "CPU", k: 1.45, v: 0, d: 0, u: "%", max: 100 },
    { n: "SICAKLIK", k: 1.62, v: 0, d: 0, u: "°C", max: 100, hot: 85 },
    { n: "GPU", k: 1.79, v: 0, d: 0, u: "%", max: 100 },
    { n: "BELLEK", k: 1.96, v: 0, d: 0, u: "%", max: 100, hot: 90 },
  ];
  gauges.forEach(g => g.dots = Array.from({ length: 300 }, (_, i) => ({ f: i / 300, o: Math.random() - .5, j: Math.random() * 6.283 })));
  let sats = [];
  const START = -2.6, SPAN = 4.2;

  function frame() {
    const now = performance.now();
    x.globalCompositeOperation = "source-over"; x.fillStyle = "rgba(3,3,6,0.38)"; x.fillRect(0, 0, W, H);
    form += ((on ? 1 : 0) - form) * 0.03; rot += 0.003 + 0.01 * (1 - form);
    lvl *= 0.92;
    const cx = W / 2, cy = H / 2 - 10, co = Math.cos(rot), si = Math.sin(rot), ct = Math.cos(.35), st = Math.sin(.35);

    x.globalCompositeOperation = "lighter";
    for (const p of pts) {
      const pulse = 1 + form * (0.025 + 0.09 * lvl) * Math.sin(p.j + now / 170);
      const X = p.sx * pulse * form + p.cx * (1 - form), Y = p.sy * pulse * form + p.cy * (1 - form),
            Z = p.sz * pulse * form + p.cz * (1 - form);
      const x1 = X * co - Z * si, z1 = X * si + Z * co, y1 = Y * ct - z1 * st, z2 = Y * st + z1 * ct;
      const s = 1 / (1.9 - z2 * .5), a = Math.max(.08, (z2 + 1.3) / 2.6);
      x.fillStyle = `rgba(175,169,236,${a * .75})`;
      x.fillRect(cx + x1 * R * s, cy + y1 * R * s, 1.3 * s, 1.3 * s);
    }

    for (const g of gauges) {
      g.d += (g.v - g.d) * 0.06;
      const fill = Math.max(0, Math.min(1, g.d / g.max)), hot = g.hot ? g.d >= g.hot : g.d >= 90;
      for (const q of g.dots) {
        const lit = q.f <= fill, an = START + q.f * SPAN;
        const rr = R * (g.k + q.o * (lit ? .035 : .01)) + (lit ? Math.sin(q.j + now / 300) * 1.2 : 0);
        x.fillStyle = lit ? (hot ? `rgba(237,147,177,${.6 * form})` : `rgba(206,203,246,${.5 * form})`)
                          : `rgba(83,74,183,${.18 * form})`;
        x.fillRect(cx + Math.cos(an) * rr, cy + Math.sin(an) * rr, lit ? 1.5 : 1, lit ? 1.5 : 1);
      }
      const ae = START + fill * SPAN, ex = cx + Math.cos(ae) * R * g.k, ey = cy + Math.sin(ae) * R * g.k;
      const side = Math.cos(ae) >= 0 ? 1 : -1, lx = ex + side * (28 + g.k * 16), ly = ey - 10;
      x.globalCompositeOperation = "source-over"; x.globalAlpha = form;
      x.strokeStyle = "rgba(175,169,236,.55)"; x.lineWidth = .8;
      x.beginPath(); x.moveTo(ex, ey); x.lineTo(ex + side * 12, ly); x.lineTo(lx, ly); x.stroke();
      x.textAlign = side > 0 ? "left" : "right";
      x.fillStyle = hot ? "#ED93B1" : "#EEEDFE"; x.font = `500 15px ${MONO}`;
      x.fillText(g.v == null ? "—" : Math.round(g.d) + g.u, lx + side * 4, ly + 5);
      x.fillStyle = "#7F77DD"; x.font = `11px ${MONO}`; x.fillText(g.n, lx + side * 4, ly + 19);
      x.globalAlpha = 1; x.globalCompositeOperation = "lighter";
    }

    x.globalCompositeOperation = "source-over"; x.globalAlpha = form;
    const OR = Math.min(R * 2.5, W / 2 - 90);          // uydu etiketleri ekrandan taşmasın
    x.strokeStyle = "rgba(83,74,183,.35)"; x.setLineDash([2, 7]);
    x.beginPath(); x.ellipse(cx, cy, OR, OR * .42, 0, 0, 6.283); x.stroke(); x.setLineDash([]);
    x.textAlign = "center";
    for (const s of sats) {
      s.a += 0.0025;
      const px = cx + Math.cos(s.a) * OR, py = cy + Math.sin(s.a) * OR * .42, big = s.cpu >= 15, r = 2 + Math.min(s.cpu, 40) * .3;
      x.fillStyle = big ? "#ED93B1" : "#AFA9EC"; x.beginPath(); x.arc(px, py, r, 0, 6.283); x.fill();
      x.fillStyle = big ? "#ED93B1" : "#CECBF6"; x.font = `11px ${MONO}`;
      x.fillText(`${s.name} ${s.cpu.toFixed(1)}%`, px, py - r - 7);
    }
    x.globalAlpha = 1;

    $a("aUp").textContent = new Date(Math.max(0, Date.now() - t0)).toISOString().substr(11, 8);
    if (on || form > 0.01) raf = requestAnimationFrame(frame);
    else { raf = 0; x.clearRect(0, 0, W, H); }
  }

  function setAgent(v) {
    if (v === on) return;
    on = v;
    document.body.classList.toggle("agent", on);
    if (on) {
      t0 = Date.now(); form = 0; resize();
      $a("aSay").textContent = "Ajan modu açık. Sistemi izliyorum.";
      if (!raf) raf = requestAnimationFrame(frame);
    }
  }

  function stats(s) {
    gauges[0].v = s.cpu; gauges[1].v = s.temp; gauges[2].v = s.gpu ? s.gpu.util : null; gauges[3].v = s.ram;
    const old = Object.fromEntries(sats.map(o => [o.name, o.a]));
    sats = (s.procs || []).map((p, i) => ({ name: p.name, cpu: p.cpu, a: old[p.name] ?? i * 1.2566 }));
    if (s.mode) $a("aMode").textContent = s.mode;
    const warn = s.temp >= 90 ? `UYARI · işlemci ${Math.round(s.temp)}°C`
               : s.gpu && s.gpu.temp >= 85 ? `UYARI · ekran kartı ${Math.round(s.gpu.temp)}°C` : "";
    $a("aLog").textContent = "> " + (warn || `GPU ${s.gpu ? Math.round(s.gpu.temp) + "°C · " + s.gpu.vram_used + "/" + s.gpu.vram_total + " GB" : "—"}`
      + ` · ↓ ${s.down} KB/s ↑ ${s.up} KB/s · C: ${s.disk_free} GB` + (s.battery != null ? ` · pil %${s.battery}${s.plugged ? " ⚡" : ""}` : ""));
  }

  $a("aExit").onclick = () => window.pywebview && pywebview.api.agent_exit();
  addEventListener("keydown", e => { if (e.key === "Escape" && on && window.pywebview) pywebview.api.agent_exit(); }, true);

  // mira köprüsüne ekle: ajan modu, ölçümler; konuşurken küre nabzı ve son cümle ekranda
  const ready = () => {
    const m = window.mira;
    if (!m) return setTimeout(ready, 50);
    m.agent = setAgent; m.agentStats = stats;
    const add = m.add, level = m.level, stream = m.stream;
    m.add = (role, text, ok) => { if (on && role === "mira") $a("aSay").textContent = text; return add(role, text, ok); };
    m.stream = s => { if (on) $a("aSay").textContent = s; return stream(s); };
    m.level = v => { lvl = Math.max(lvl, Math.min(1, v)); return level(v); };
  };
  ready();
})();
