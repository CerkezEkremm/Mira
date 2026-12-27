"use strict";
// Ayarlar → Hafıza: kullanıcı kendini Mira'ya anlatır (profil) ve Mira'nın hatırladıklarını görür/siler/ekler.
// Kayıt data/hafiza.json'a gider; Mira bir sonraki cevabında bunu kullanır.
(() => {
  const root = document.createElement("div");
  root.id = "settingsPanel";
  root.innerHTML = `<div class="card" role="dialog" aria-label="Ayarlar">
      <div class="top"><b>Ayarlar</b><small>Hafıza ve genel ayarlar</small>
        <button id="sClose" title="Kapat (Esc)"><svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7L7 17"/></svg></button></div>
      <div class="body">
        <h3>GENEL</h3>
        <p class="hint">Değişiklikler Mira yeniden açılınca geçerli olur.</p>
        <div class="prefs" id="sPrefs">
          <label>Hitap<input data-k="ui.address" placeholder="patron"></label>
          <label>Arada kullanılan hitap (boş = yok)<input data-k="ui.alternate_address"></label>
          <div>
            <label for="sVoice">Ses</label>
            <div class="voice-choice"><select id="sVoice" data-k="tts.selection"></select>
              <button id="sPreview" type="button">Dinle</button></div>
            <p id="sVoiceStatus" class="hint" role="status"></p>
          </div>
          <label>Cevaptan sonra dinleme (sn)<input type="number" min="0" max="120" data-k="ui.follow_up_s"></label>
          <label>Uyandırma kısayolu<input data-k="ui.hotkey" placeholder="ctrl+alt+j"></label>
          <label>Tam ekranda yüzen küre<select data-k="ui.fullscreen_orb"><option value="gizle">Gizle</option>
            <option value="göster">Göster</option></select></label>
          <label class="tick"><input type="checkbox" data-k="wake.enabled">"Hey Mira" ile uyan</label>
          <label class="tick"><input type="checkbox" data-k="clap.enabled">İki alkışla uyan</label>
          <label class="tick"><input type="checkbox" data-k="ui.confirm">Riskli işlerden önce onay iste (kapatma, kaldırma, silme)</label>
          <label class="tick"><input type="checkbox" data-k="ui.agent">Ajan modu</label>
          <label class="tick"><input type="checkbox" data-k="ui.splash">Açılış animasyonu ve yükleme paneli</label>
          <label class="tick"><input type="checkbox" data-k="ui.ask_more">İş bitince "Başka isteğiniz var mı?" diye sor</label>
          <label class="tick"><input type="checkbox" data-k="ui.duck_media">Dinlerken müziğin sesini kıs</label>
          <label class="tick"><input type="checkbox" data-k="ui.game_mode">Oyun modu (oyunda sohbet modelini boşalt)</label>
        </div>
        <h3>HAKKINDA</h3>
        <p class="hint">Kendini anlat; Mira sohbette bunları doğal biçimde kullanır. Boş bıraktıkların bilinmez.</p>
        <div id="sFields"></div>
        <h3>MİRA'NIN HATIRLADIKLARI</h3>
        <p class="hint">Sohbette "şunu hatırla …" dediklerin. Buradan da ekleyip silebilirsin.</p>
        <div class="facts" id="sFacts"></div>
        <div class="add"><input id="sNew" placeholder="Örneğin: Kahveyi şekersiz içerim"><button id="sAdd">Ekle</button></div>
      </div>
      <div class="foot"><span class="ok" id="sOk"></span><button class="save" id="sSave">Kaydet</button></div>
    </div>`;
  document.body.append(root);
  const $s = id => root.querySelector("#" + id);
  const call = (name, ...args) => window.pywebview ? pywebview.api[name](...args) : Promise.resolve(null);

  function fill(snap) {
    if (!snap) return;
    $s("sFields").innerHTML = "";
    for (const f of snap.fields) {
      const label = document.createElement("label");
      label.textContent = f.label;
      const box = document.createElement("textarea");
      box.rows = f.key === "name" ? 1 : 2;
      box.dataset.key = f.key;
      box.value = snap.profile[f.key] || "";
      label.append(box);
      $s("sFields").append(label);
    }
    facts(snap.facts);
  }

  function facts(list) {
    const box = $s("sFacts");
    box.innerHTML = "";
    if (!list.length) {
      const p = document.createElement("p");
      p.className = "hint"; p.textContent = "Henüz bir şey yok.";
      box.append(p);
    }
    for (const text of list) {
      const row = document.createElement("div");
      row.className = "fact";
      const span = document.createElement("span");
      span.textContent = text;
      const x = document.createElement("button");
      x.title = "Unut";
      x.innerHTML = '<svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7L7 17"/></svg>';
      x.onclick = async () => facts((await call("memory_remove", text)).facts);
      row.append(span, x);
      box.append(row);
    }
  }

  let savedVoice;
  const prefs = () => root.querySelectorAll("#sPrefs [data-k]");
  async function open() {
    $s("sOk").textContent = "";
    fill(await call("memory_get"));
    const p = await call("prefs_get");
    if (p) {
      const voices = p.voice_options.map(([id, label]) => new Option(label, id));
      if (!p.voice_options.some(([id]) => id === p["tts.selection"])) {
        voices.push(new Option(p["tts.selection"], p["tts.selection"]));
      }
      $s("sVoice").replaceChildren(...voices);
      prefs().forEach(el => { const v = p[el.dataset.k];
        if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; });
      savedVoice = p["tts.selection"];
      voiceStatus(p.voice_status);
    }
    document.body.classList.add("settings");
  }
  const close = () => document.body.classList.remove("settings");

  function voiceStatus(text) { $s("sVoiceStatus").textContent = text; }

  $s("sPreview").onclick = async () => {
    const button = $s("sPreview");
    button.disabled = true;
    $s("sOk").textContent = "Ses örneği hazırlanıyor.";
    try {
      $s("sOk").textContent = await call("voice_preview", $s("sVoice").value);
    } catch {
      $s("sOk").textContent = "Ses örneği çalınamadı.";
    } finally {
      button.disabled = false;
    }
  };
  $s("sClose").onclick = close;
  root.addEventListener("mousedown", e => { if (e.target === root) close(); });
  addEventListener("keydown", e => { if (e.key === "Escape" && document.body.classList.contains("settings")) close(); });
  $s("sAdd").onclick = async () => {
    const v = $s("sNew").value.trim();
    if (!v) return;
    $s("sNew").value = "";
    facts((await call("memory_add", v)).facts);
  };
  $s("sNew").addEventListener("keydown", e => { if (e.key === "Enter") $s("sAdd").click(); });
  $s("sSave").onclick = async () => {
    const profile = {};
    root.querySelectorAll("#sFields textarea").forEach(t => profile[t.dataset.key] = t.value);
    fill(await call("memory_save", profile));
    const values = {};
    prefs().forEach(el => values[el.dataset.k] = el.type === "checkbox" ? el.checked
      : el.type === "number" ? Number(el.value || 0) : el.value.trim());
    const choice = values["tts.selection"];
    if (choice === savedVoice) delete values["tts.selection"];
    const result = await call("prefs_save", values);
    if (result?.startsWith("Kaydedildi") || result === "Değişiklik yok.") savedVoice = choice;
    $s("sOk").textContent = result || "Kaydedildi.";
  };

  document.getElementById("settings").onclick = open;
  window.miraSettings = { open, fill, voiceStatus };
})();
