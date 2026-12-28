/* Oprit trainer: foto's, kaders en labels. */
const $ = (id) => document.getElementById(id);

let state = { images: [], settings: {}, classes: [] };
let filter = "all";
let editor = {
  name: null,
  img: null,
  boxes: [], // [cls, cx, cy, w, h] genormaliseerd
  selected: -1,
  drawing: false,
  start: null,
  current: null,
  scale: 1,
  drawW: 0,
  drawH: 0,
};
let refreshTimer = null;
// Aangevinkte foto's (namen) om in één keer te verwijderen.
const gekozen = new Set();
let laatsteVinkje = null;
let zichtbaar = [];

function setMessage(text, ok = false) {
  const m = $("message");
  m.textContent = text || "";
  m.className = "message" + (ok ? " ok" : "");
}
function setEditorMessage(text, ok = false) {
  const m = $("editorMessage");
  m.textContent = text || "";
  m.className = "message" + (ok ? " ok" : "");
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) throw new Error((data && data.error) || ("Fout " + res.status));
  return data;
}

async function loadState(showError = true) {
  try {
    state = await api("/trainer/api/state");
    renderSettings();
    renderStats();
    renderGallery();
  } catch (e) {
    if (showError) setMessage(e.message);
  }
}

function renderSettings() {
  const s = state.settings || {};
  if (document.activeElement !== $("camera")) $("camera").value = s.camera_entity || "";
  if (document.activeElement !== $("interval")) $("interval").value = s.auto_interval || 60;
  if (document.activeElement !== $("diff")) $("diff").value = s.diff_threshold ?? 6;
  $("auto").checked = !!s.auto_enabled;
  $("prelabel").checked = s.prelabel !== false;
  const info = [];
  info.push("Model: " + (state.model || "?"));
  if (state.custom_model) info.push("(eigen model actief)");
  $("modelInfo").textContent = info.join(" ");
  if (!state.classes.length) return;
  const sel = $("classSelect");
  if (sel.options.length !== state.classes.length) {
    sel.innerHTML = "";
    state.classes.forEach((name, i) => {
      const o = document.createElement("option");
      o.value = String(i);
      o.textContent = `${i}: ${name}`;
      sel.appendChild(o);
    });
    sel.value = "3"; // car
  }
}

function renderStats() {
  const labeled = state.labeled || 0;
  const total = state.total || 0;
  const parts = [`<strong>${labeled}</strong> gelabeld van <strong>${total}</strong> foto's`];
  if (state.last_auto_error) parts.push(`<span style="color:var(--danger)">${escapeHtml(state.last_auto_error)}</span>`);
  $("stats").innerHTML = parts.join("<br>");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function formatDate(ts) {
  try {
    return new Date(ts * 1000).toLocaleString("nl-BE", { dateStyle: "short", timeStyle: "short" });
  } catch (_) { return ""; }
}

// Foto's uit een meldingsreeks hebben _melding, _tegengehouden of _twijfel in de naam.
function soortVan(name) {
  const m = /_(melding|tegengehouden|twijfel)\.jpe?g$/i.exec(name || "");
  return m ? m[1].toLowerCase() : "";
}

function renderGallery() {
  const g = $("gallery");
  g.innerHTML = "";
  const images = (state.images || []).filter((img) => {
    if (filter === "labeled") return img.has_label;
    if (filter === "unlabeled") return !img.has_label;
    if (["melding", "tegengehouden", "twijfel"].includes(filter)) return soortVan(img.name) === filter;
    return true;
  });
  $("empty").hidden = images.length > 0;
  // Vinkjes van foto's die niet meer bestaan, vallen weg.
  const bestaand = new Set((state.images || []).map((i) => i.name));
  for (const n of [...gekozen]) if (!bestaand.has(n)) gekozen.delete(n);
  zichtbaar = images.map((i) => i.name);
  for (const img of images) {
    const card = document.createElement("div");
    card.className = "thumb" + (gekozen.has(img.name) ? " gekozen" : "");
    const soort = soortVan(img.name);
    card.innerHTML = `
      <label class="vink" title="Aanvinken (Shift: hele reeks)"><input type="checkbox" ${gekozen.has(img.name) ? "checked" : ""}></label>
      ${soort ? `<span class="soort ${soort}">${{ melding: "Melding", tegengehouden: "Tegengehouden", twijfel: "Twijfel" }[soort]}</span>` : ""}
      <div class="thumb-img">
        <img loading="lazy" src="${img.url}" alt="${escapeHtml(img.name)}">
        ${kaderSvg(img)}
      </div>
      <div class="thumb-meta">
        <span>${formatDate(img.mtime)}</span>
        <span class="badge ${img.has_label ? "labeled" : (img.has_auto ? "auto" : "none")}">
          ${img.has_label ? (img.label_count + " kaders") : (img.has_auto ? "voorstel " + img.auto_count : "niet gelabeld")}
        </span>
      </div>`;
    const vink = card.querySelector(".vink");
    vink.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (ev.target.tagName !== "INPUT") return;
      zetVinkje(img.name, ev.target.checked, ev.shiftKey);
    });
    card.addEventListener("click", () => openEditor(img.name));
    g.appendChild(card);
  }
  updateSelectie();
}

// Kaders op de thumbnail: doorlopend = opgeslagen label, stippellijn = voorstel.
function kaderSvg(img) {
  const boxes = img.boxes || [];
  if (!boxes.length) return "";
  const voorstel = !img.has_label;
  const rects = boxes.map((b) => {
    const [cls, cx, cy, w, h] = b.map(Number);
    const naam = state.classes[cls] || String(cls);
    const kleur = naam === "car" ? "#3ddc84" : (["people", "pedestrian"].includes(naam) ? "#4aa3ff" : "#ff8a3d");
    return `<rect x="${(cx - w / 2) * 100}" y="${(cy - h / 2) * 100}" width="${w * 100}" height="${h * 100}"
      fill="none" stroke="${kleur}" stroke-width="2" vector-effect="non-scaling-stroke"
      ${voorstel ? 'stroke-dasharray="5 3"' : ""}/>`;
  }).join("");
  return `<svg class="kaders" viewBox="0 0 100 100" preserveAspectRatio="none">${rects}</svg>`;
}

function zetVinkje(name, aan, reeks) {
  let namen = [name];
  // Shift ingedrukt: alles tussen het vorige vinkje en dit vinkje.
  if (reeks && laatsteVinkje && zichtbaar.includes(laatsteVinkje)) {
    const a = zichtbaar.indexOf(laatsteVinkje);
    const b = zichtbaar.indexOf(name);
    namen = zichtbaar.slice(Math.min(a, b), Math.max(a, b) + 1);
  }
  for (const n of namen) (aan ? gekozen.add(n) : gekozen.delete(n));
  laatsteVinkje = name;
  renderGallery();
}

function updateSelectie() {
  const n = gekozen.size;
  $("selectieTekst").textContent = n ? `${n} aangevinkt` : "";
  $("verwijderGekozen").disabled = n === 0;
  $("verwijderGekozen").textContent = n ? `Verwijder ${n} foto's` : "Verwijder aangevinkte";
  $("geenSelectie").disabled = n === 0;
  const teKeuren = [...gekozen].filter((x) => {
    const img = (state.images || []).find((i) => i.name === x);
    return img && !img.has_label;
  }).length;
  $("keurGekozen").disabled = teKeuren === 0;
  $("keurGekozen").textContent = teKeuren ? `Keur ${teKeuren} voorstellen goed` : "Keur voorstellen goed";
}

// Sla de voorstelkaders van de aangevinkte, nog niet gelabelde foto's op als label.
async function keurGekozenGoed() {
  const imgs = [...gekozen]
    .map((n) => (state.images || []).find((i) => i.name === n))
    .filter((i) => i && !i.has_label);
  if (!imgs.length) return;
  const leeg = imgs.filter((i) => !(i.boxes || []).length).length;
  const vraag = `${imgs.length} foto's opslaan met de kaders die je nu ziet?` +
    (leeg ? `\n${leeg} daarvan hebben geen kaders: die worden opgeslagen als "geen voertuig".` : "");
  if (!confirm(vraag)) return;
  const knop = $("keurGekozen");
  knop.disabled = true;
  let ok = 0;
  for (const img of imgs) {
    try {
      await api("/trainer/api/labels/" + encodeURIComponent(img.name), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ boxes: img.boxes || [] }),
      });
      gekozen.delete(img.name);
      ok += 1;
      knop.textContent = `Bezig… ${ok}/${imgs.length}`;
    } catch (_) { /* volgende */ }
  }
  await loadState(false);
  setMessage(ok === imgs.length ? `${ok} foto's goedgekeurd.` : `${ok} van ${imgs.length} foto's goedgekeurd.`, ok === imgs.length);
}

async function verwijderGekozen() {
  const namen = [...gekozen];
  if (!namen.length) return;
  if (!confirm(`${namen.length} foto's en hun labels verwijderen? Dit kan niet ongedaan gemaakt worden.`)) return;
  let ok = 0;
  const knop = $("verwijderGekozen");
  knop.disabled = true;
  for (const n of namen) {
    try {
      await api("/trainer/api/delete/" + encodeURIComponent(n), { method: "POST", body: "{}" });
      gekozen.delete(n);
      ok += 1;
      knop.textContent = `Bezig… ${ok}/${namen.length}`;
    } catch (_) { /* volgende */ }
  }
  await loadState(false);
  setMessage(ok === namen.length ? `${ok} foto's verwijderd.` : `${ok} van ${namen.length} foto's verwijderd.`, ok === namen.length);
}

async function saveSettings() {
  try {
    const data = {
      camera_entity: $("camera").value.trim(),
      auto_interval: Number($("interval").value || 60),
      auto_enabled: $("auto").checked,
      prelabel: $("prelabel").checked,
      diff_threshold: Number($("diff").value || 6),
    };
    await api("/trainer/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    setMessage("Instellingen opgeslagen.", true);
    await loadState();
  } catch (e) { setMessage(e.message); }
}

async function captureNow() {
  const btn = $("capture");
  btn.disabled = true;
  setMessage("Foto nemen…");
  try {
    const res = await api("/trainer/api/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (res.skipped) setMessage("Foto lijkt te veel op de vorige; niets opgeslagen.");
    else setMessage(`Foto opgeslagen${res.prelabel ? ` met ${res.prelabel} voorstel-kader(s)` : ""}.`, true);
    await loadState();
  } catch (e) { setMessage(e.message); }
  finally { btn.disabled = false; }
}

async function uploadModel(file) {
  if (!file) return;
  setMessage("Model controleren en uploaden…");
  try {
    const buf = await file.arrayBuffer();
    const res = await fetch("/trainer/api/model", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: buf,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ("Fout " + res.status));
    setMessage("Model geüpload en meteen actief.", true);
    await loadState();
  } catch (e) { setMessage(e.message); }
  finally { $("modelFile").value = ""; }
}

/* ---------- editor ---------- */
async function openEditor(name) {
  const item = (state.images || []).find((i) => i.name === name);
  setEditorMessage("");
  $("editor").hidden = false;
  $("editorTitle").textContent = "Foto labelen: " + name;
  try {
    const info = await api("/trainer/api/labels/" + encodeURIComponent(name));
    editor.name = name;
    editor.boxes = (info.boxes || []).map((b) => [Number(b[0]), Number(b[1]), Number(b[2]), Number(b[3]), Number(b[4])]);
    editor.selected = -1;
    if (info.auto) setEditorMessage("Voorstel-kaders van het huidige model. Controleer en pas aan.");
    const img = new Image();
    img.onload = () => {
      editor.img = img;
      layoutCanvas();
      draw();
      renderBoxList();
    };
    img.onerror = () => setEditorMessage("Foto kon niet geladen worden.");
    img.src = "/trainer/api/image/" + encodeURIComponent(name) + "?t=" + Date.now();
  } catch (e) { setEditorMessage(e.message); }
}

function layoutCanvas() {
  const img = editor.img;
  if (!img) return;
  const maxW = Math.min(1200, window.innerWidth - 90);
  const maxH = Math.min(window.innerHeight - 210, 720);
  const scale = Math.min(maxW / img.naturalWidth, maxH / img.naturalHeight, 1.5);
  editor.scale = scale;
  editor.drawW = Math.round(img.naturalWidth * scale);
  editor.drawH = Math.round(img.naturalHeight * scale);
  const canvas = $("canvas");
  canvas.width = editor.drawW;
  canvas.height = editor.drawH;
  canvas.style.width = editor.drawW + "px";
  canvas.style.height = editor.drawH + "px";
}

function boxToPx(b, imgW, imgH) {
  const [, cx, cy, w, h] = b;
  return [
    (cx - w / 2) * imgW * editor.scale,
    (cy - h / 2) * imgH * editor.scale,
    (cx + w / 2) * imgW * editor.scale,
    (cy + h / 2) * imgH * editor.scale,
  ];
}

function renderBoxList() {
  const wrap = $("boxList");
  if (!wrap) return;
  wrap.innerHTML = "";
  if (!editor.boxes.length) {
    wrap.innerHTML = '<span class="muted">Geen kaders.</span>';
    return;
  }
  editor.boxes.forEach((b, idx) => {
    const row = document.createElement("div");
    row.className = "box-row" + (idx === editor.selected ? " selected" : "");
    const pick = document.createElement("button");
    pick.type = "button";
    pick.textContent = "Kader " + (idx + 1);
    pick.title = "Klik om dit kader te selecteren";
    pick.addEventListener("click", () => {
      editor.selected = idx;
      syncClassSelect();
      draw();
      renderBoxList();
    });
    const sel = document.createElement("select");
    state.classes.forEach((name, i) => {
      const o = document.createElement("option");
      o.value = String(i);
      o.textContent = `${i}: ${name}`;
      sel.appendChild(o);
    });
    sel.value = String(Math.max(0, Math.min(state.classes.length - 1, Number(b[0]) || 0)));
    sel.addEventListener("change", () => {
      editor.boxes[idx][0] = Number(sel.value);
      editor.selected = idx;
      syncClassSelect();
      draw();
      renderBoxList();
    });
    const del = document.createElement("button");
    del.type = "button";
    del.className = "box-delete";
    del.textContent = "Verwijder";
    del.addEventListener("click", () => {
      editor.boxes.splice(idx, 1);
      editor.selected = -1;
      draw();
      renderBoxList();
    });
    row.appendChild(pick);
    row.appendChild(sel);
    row.appendChild(del);
    wrap.appendChild(row);
  });
}

function syncClassSelect() {
  if (editor.selected >= 0 && editor.boxes[editor.selected]) {
    const cls = Number(editor.boxes[editor.selected][0]);
    if (!Number.isNaN(cls)) $("classSelect").value = String(cls);
  }
}

function draw() {
  const canvas = $("canvas");
  const ctx = canvas.getContext("2d");
  const img = editor.img;
  if (!img) return;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  const colors = ["#ff5252", "#ffd740", "#40c4ff", "#69f0ae", "#e040fb", "#ffab40", "#b2ff59", "#18ffff", "#ff4081", "#fff176"];
  editor.boxes.forEach((b, idx) => {
    const [x1, y1, x2, y2] = boxToPx(b, img.naturalWidth, img.naturalHeight);
    const cls = Math.max(0, Math.min(colors.length - 1, Number(b[0]) || 0));
    const selected = idx === editor.selected;
    ctx.strokeStyle = selected ? "#ffffff" : colors[cls];
    ctx.lineWidth = selected ? 4 : 2.5;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    const label = (state.classes[Number(b[0])] || String(b[0]));
    const text = label + (selected ? "  (Delete = weg)" : "");
    ctx.font = "600 14px system-ui, sans-serif";
    const tw = ctx.measureText(text).width + 10;
    const ty = Math.max(0, y1 - 22);
    ctx.fillStyle = selected ? "#ffffff" : colors[cls];
    ctx.fillRect(x1, ty, tw, 22);
    ctx.fillStyle = "#091018";
    ctx.fillText(text, x1 + 5, ty + 16);
  });
  if (editor.drawing && editor.start && editor.current) {
    const x1 = Math.min(editor.start.x, editor.current.x);
    const y1 = Math.min(editor.start.y, editor.current.y);
    const x2 = Math.max(editor.start.x, editor.current.x);
    const y2 = Math.max(editor.start.y, editor.current.y);
    ctx.strokeStyle = "#4da3ff";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 4]);
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    ctx.setLineDash([]);
  }
}

function eventPoint(ev) {
  const canvas = $("canvas");
  const rect = canvas.getBoundingClientRect();
  return {
    x: (ev.clientX - rect.left) * (canvas.width / rect.width),
    y: (ev.clientY - rect.top) * (canvas.height / rect.height),
  };
}

function hitBox(p) {
  const img = editor.img;
  for (let i = editor.boxes.length - 1; i >= 0; i--) {
    const [x1, y1, x2, y2] = boxToPx(editor.boxes[i], img.naturalWidth, img.naturalHeight);
    if (p.x >= x1 && p.x <= x2 && p.y >= y1 && p.y <= y2) return i;
  }
  return -1;
}

function setupCanvasEvents() {
  const canvas = $("canvas");
  canvas.addEventListener("pointerdown", (ev) => {
    if (!editor.img || ev.button !== 0) return;
    canvas.setPointerCapture(ev.pointerId);
    const p = eventPoint(ev);
    const hit = hitBox(p);
    if (hit >= 0) {
      editor.selected = hit;
      editor.drawing = false;
      syncClassSelect();
      draw();
      renderBoxList();
      return;
    }
    editor.selected = -1;
    editor.drawing = true;
    editor.start = p;
    editor.current = p;
    draw();
  });
  canvas.addEventListener("pointermove", (ev) => {
    if (!editor.drawing) return;
    editor.current = eventPoint(ev);
    draw();
  });
  canvas.addEventListener("pointerup", (ev) => {
    if (!editor.drawing) return;
    editor.drawing = false;
    const p = eventPoint(ev);
    const canvasRect = canvas.getBoundingClientRect();
    const dx = Math.abs(p.x - editor.start.x);
    const dy = Math.abs(p.y - editor.start.y);
    if (dx * canvasRect.width / canvas.width < 5 || dy * canvasRect.height / canvas.height < 5) {
      editor.start = null; editor.current = null; draw(); return;
    }
    const img = editor.img;
    const x1 = Math.min(editor.start.x, p.x) / editor.scale / img.naturalWidth;
    const y1 = Math.min(editor.start.y, p.y) / editor.scale / img.naturalHeight;
    const x2 = Math.max(editor.start.x, p.x) / editor.scale / img.naturalWidth;
    const y2 = Math.max(editor.start.y, p.y) / editor.scale / img.naturalHeight;
    const cx = Math.max(0, Math.min(1, (x1 + x2) / 2));
    const cy = Math.max(0, Math.min(1, (y1 + y2) / 2));
    const w = Math.max(0, Math.min(1, x2 - x1));
    const h = Math.max(0, Math.min(1, y2 - y1));
    const cls = Number($("classSelect").value || 3);
    editor.boxes.push([cls, cx, cy, w, h]);
    editor.selected = editor.boxes.length - 1;
    editor.start = null; editor.current = null;
    draw();
    renderBoxList();
  });
  window.addEventListener("keydown", (ev) => {
    if ($("editor").hidden) return;
    if (ev.key === "Escape") closeEditor();
    if ((ev.key === "Delete" || ev.key === "Backspace") && editor.selected >= 0) {
      ev.preventDefault();
      editor.boxes.splice(editor.selected, 1);
      editor.selected = -1;
      draw();
      renderBoxList();
    }
  });
  window.addEventListener("resize", () => {
    if (!$("editor").hidden && editor.img) { layoutCanvas(); draw(); }
  });
}

async function saveLabel(empty = false) {
  if (!editor.name) return;
  try {
    const boxes = empty ? [] : editor.boxes;
    const res = await api("/trainer/api/labels/" + encodeURIComponent(editor.name), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ boxes }),
    });
    setEditorMessage(`Opgeslagen (${res.count} kaders).`, true);
    await loadState(false);
    setTimeout(closeEditor, 350);
  } catch (e) { setEditorMessage(e.message); }
}

async function saveAllCar() {
  if (!editor.name) return;
  if (!editor.boxes.length) {
    setEditorMessage("Geen kaders om als car op te slaan. Gebruik 'Leeg opslaan' als er geen voertuig is.");
    return;
  }
  const carClass = Math.max(0, state.classes.indexOf("car"));
  editor.boxes.forEach((b) => { b[0] = carClass; });
  await saveLabel(false);
}

async function deleteCurrentImage() {
  if (!editor.name) return;
  if (!confirm("Deze foto en het label verwijderen?")) return;
  try {
    await api("/trainer/api/delete/" + encodeURIComponent(editor.name), { method: "POST", body: "{}" });
    await loadState(false);
    closeEditor();
    setMessage("Foto verwijderd.", true);
  } catch (e) { setEditorMessage(e.message); }
}

function closeEditor() {
  $("editor").hidden = true;
  editor.name = null;
  editor.img = null;
  editor.boxes = [];
  editor.selected = -1;
  editor.drawing = false;
  const list = $("boxList");
  if (list) list.innerHTML = "";
}

/* ---------- init ---------- */
document.addEventListener("DOMContentLoaded", () => {
  $("saveSettings").addEventListener("click", saveSettings);
  $("capture").addEventListener("click", captureNow);
  $("modelFile").addEventListener("change", (ev) => uploadModel(ev.target.files[0]));
  $("saveLabel").addEventListener("click", () => saveLabel(false));
  $("saveAllCar").addEventListener("click", saveAllCar);
  $("saveEmpty").addEventListener("click", () => saveLabel(true));
  $("deleteImage").addEventListener("click", deleteCurrentImage);
  $("closeEditor").addEventListener("click", closeEditor);
  $("editor").addEventListener("click", (ev) => { if (ev.target === $("editor")) closeEditor(); });
  $("classSelect").addEventListener("change", () => {
    if (!$("editor").hidden && editor.selected >= 0 && editor.boxes[editor.selected]) {
      editor.boxes[editor.selected][0] = Number($("classSelect").value);
      draw();
      renderBoxList();
    }
  });
  document.querySelectorAll(".filter").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      filter = btn.dataset.filter;
      renderGallery();
    });
  });
  $("alleZichtbaar").addEventListener("click", () => {
    zichtbaar.forEach((n) => gekozen.add(n));
    renderGallery();
  });
  $("geenSelectie").addEventListener("click", () => {
    gekozen.clear();
    renderGallery();
  });
  $("verwijderGekozen").addEventListener("click", verwijderGekozen);
  $("keurGekozen").addEventListener("click", keurGekozenGoed);
  setupCanvasEvents();
  loadState();
  refreshTimer = setInterval(() => {
    if ($("editor").hidden && !document.hidden) loadState(false);
  }, 8000);
});
