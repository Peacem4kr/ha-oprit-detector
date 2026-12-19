// Zijbalk-paneel "Oprit zones": teken de telzone (groen) en de straat (rood)
// op de laatste foto en sla ze direct op in de integratie.
(() => {
'use strict';

const REF_W = 1280;
const REF_H = 800;
const DEFAULT_ZONE = '0,285 250,255 500,225 700,205 980,200 1050,800 0,800';

function parsePoints(text) {
  const out = [];
  for (const part of String(text || '').replace(/;/g, ' ').split(/\s+/)) {
    if (!part) continue;
    const bits = part.split(',');
    if (bits.length !== 2) continue;
    const x = Number(bits[0]);
    const y = Number(bits[1]);
    if (Number.isFinite(x) && Number.isFinite(y)) out.push({ x, y });
  }
  return out;
}

function pointsText(points) {
  return points.map((p) => `${Math.round(p.x)},${Math.round(p.y)}`).join(' ');
}

const TMPL = document.createElement('template');
TMPL.innerHTML = `
<style>
  :host {
    display: block;
    min-height: calc(100vh - 56px);
    background: var(--primary-background-color, #f4f5f7);
    color: var(--primary-text-color, #1c1c1c);
    font-family: var(--paper-font-body1_-_font-family, 'Roboto', system-ui, sans-serif);
  }
  .page { max-width: 1100px; margin: 0 auto; padding: 16px; }
  h1 { font-size: 22px; margin: 0 0 4px; font-weight: 500; }
  .sub { color: var(--secondary-text-color, #666); margin: 0 0 14px; font-size: 14px; }
  .card {
    background: var(--card-background-color, #fff);
    border-radius: 12px;
    box-shadow: 0 1px 4px rgba(0,0,0,0.12);
    padding: 12px;
    margin-bottom: 12px;
  }
  .bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  button {
    font: inherit;
    font-size: 14px;
    padding: 9px 14px;
    border-radius: 8px;
    border: 1px solid var(--divider-color, #d0d0d0);
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color, #1c1c1c);
    cursor: pointer;
  }
  button:hover { border-color: var(--primary-color, #03a9f4); }
  button.mode { font-weight: 500; }
  button.mode.active.green { background: #2e7d32; border-color: #2e7d32; color: #fff; }
  button.mode.active.red { background: #c62828; border-color: #c62828; color: #fff; }
  button.primary {
    background: var(--primary-color, #03a9f4);
    border-color: var(--primary-color, #03a9f4);
    color: #fff;
    font-weight: 500;
  }
  button:disabled { opacity: .5; cursor: default; }
  .spacer { flex: 1; }
  .wrap {
    position: relative;
    background: #111;
    border-radius: 10px;
    overflow: hidden;
    line-height: 0;
  }
  canvas {
    display: none;
    width: 100%;
    height: auto;
    touch-action: none;
    cursor: crosshair;
  }
  .loading { padding: 60px 20px; text-align: center; color: #ccc; line-height: 1.4; }
  .status { min-height: 20px; margin-top: 8px; font-size: 14px; }
  .status.ok { color: #2e7d32; }
  .status.err { color: #c62828; }
  .legend { display: flex; gap: 14px; flex-wrap: wrap; font-size: 13px; color: var(--secondary-text-color, #666); margin-top: 8px; }
  .dot { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }
  .hint { font-size: 13px; color: var(--secondary-text-color, #666); margin: 0 0 10px; line-height: 1.4; }
</style>
<div class="page">
  <h1>Oprit zones</h1>
  <p class="sub">Teken de zone op de foto en klik op Opslaan. De detector gebruikt de zone meteen.</p>
  <div class="card">
    <p class="hint">Kies een kleur en klik op de foto om punten te zetten. Sleep een punt om het te verplaatsen.</p>
    <div class="bar">
      <button id="mode-zone" class="mode active green">Oprit (groen)</button>
      <button id="mode-street" class="mode">Straat (rood)</button>
      <span class="spacer"></span>
      <button id="undo">Laatste punt weg</button>
      <button id="clear">Leegmaken</button>
      <button id="photo">Nieuwe foto</button>
      <button id="save" class="primary">Opslaan</button>
    </div>
  </div>
  <div class="card">
    <div class="wrap" id="wrap">
      <div class="loading" id="loading">Foto laden...</div>
      <canvas id="canvas"></canvas>
    </div>
    <div class="legend">
      <span><span class="dot" style="background:#2e7d32"></span>Groen = oprit (telt mee)</span>
      <span><span class="dot" style="background:#c62828"></span>Rood = straat (telt niet mee)</span>
    </div>
    <div class="status" id="status"></div>
  </div>
</div>`;

class OpritZonesPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' }).appendChild(TMPL.content.cloneNode(true));
    this._hass = null;
    this._started = false;
    this._img = null;
    this._zone = [];
    this._street = [];
    this._mode = 'zone';
    this._drag = null;
  }

  set hass(hass) {
    this._hass = hass;
    this._start();
  }

  connectedCallback() {
    this._start();
  }

  $(id) {
    return this.shadowRoot.getElementById(id);
  }

  _start() {
    if (this._started || !this._hass) return;
    this._started = true;
    this._bind();
    const state = this._hass.states['sensor.oprit_aantal_auto_s'];
    const attrs = state ? state.attributes : {};
    this._zone = parsePoints(attrs.zone || DEFAULT_ZONE);
    this._street = parsePoints(attrs.straatzone || '');
    this._loadImage(true);
  }

  _bind() {
    this.$('mode-zone').addEventListener('click', () => this._setMode('zone'));
    this.$('mode-street').addEventListener('click', () => this._setMode('street'));
    this.$('undo').addEventListener('click', () => this._undo());
    this.$('clear').addEventListener('click', () => this._clear());
    this.$('photo').addEventListener('click', () => this._newPhoto());
    this.$('save').addEventListener('click', () => this._save());
    const c = this.$('canvas');
    c.addEventListener('pointerdown', (e) => this._pointerDown(e));
    c.addEventListener('pointermove', (e) => this._pointerMove(e));
    c.addEventListener('pointerup', (e) => this._pointerUp(e));
    c.addEventListener('pointercancel', (e) => this._pointerUp(e));
  }

  _status(text, cls) {
    const el = this.$('status');
    el.textContent = text || '';
    el.className = 'status' + (cls ? ' ' + cls : '');
  }

  _setMode(mode) {
    this._mode = mode;
    this.$('mode-zone').classList.toggle('active', mode === 'zone');
    this.$('mode-street').classList.toggle('active', mode === 'street');
    this._draw();
  }

  _loadImage(bust) {
    const img = new Image();
    img.onload = () => {
      this._img = img;
      const c = this.$('canvas');
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      this.$('loading').style.display = 'none';
      c.style.display = 'block';
      this._draw();
    };
    img.onerror = () => {
      this.$('loading').textContent = 'Foto niet gevonden. Klik op Nieuwe foto.';
    };
    img.src = '/local/oprit-zones/laatste.jpg' + (bust ? '?t=' + Date.now() : '');
  }

  _newPhoto() {
    const camState = this._hass.states['camera.oprit_laatste_foto'];
    const camEntity =
      (camState && camState.attributes.camera) || 'camera.axis_m3204_00408cc5287b';
    this._status('Nieuwe foto maken...', '');
    this._hass
      .callService(
        'camera',
        'snapshot',
        { filename: '/config/www/oprit-zones/laatste.jpg' },
        { entity_id: camEntity }
      )
      .then(() => {
        this._loadImage(true);
        this._status('Nieuwe foto geladen.', 'ok');
      })
      .catch((e) => {
        this._status('Foto mislukt: ' + (e.message || e), 'err');
      });
  }

  async _save() {
    if (this._zone.length < 3) {
      this._status('De groene zone heeft minstens 3 punten nodig.', 'err');
      return;
    }
    if (this._street.length > 0 && this._street.length < 3) {
      this._status('De rode zone heeft 0 of minstens 3 punten nodig.', 'err');
      return;
    }
    this._status('Opslaan...', '');
    try {
      await this._hass.callService('oprit_detect', 'set_zones', {
        zone: pointsText(this._zone),
        exclude_zone: this._street.length >= 3 ? pointsText(this._street) : '',
      });
      this._status('Zones opgeslagen.', 'ok');
    } catch (e) {
      this._status('Opslaan mislukt: ' + (e.message || e), 'err');
    }
  }

  _undo() {
    const poly = this._mode === 'zone' ? this._zone : this._street;
    if (poly.length) {
      poly.pop();
      this._draw();
    }
  }

  _clear() {
    if (this._mode === 'zone') {
      this._zone = [];
    } else {
      this._street = [];
    }
    this._draw();
  }

  _refToPx(p) {
    const c = this.$('canvas');
    return { x: (p.x * c.width) / REF_W, y: (p.y * c.height) / REF_H };
  }

  _pxToRef(x, y) {
    const c = this.$('canvas');
    return {
      x: Math.max(0, Math.min(REF_W, (x * REF_W) / c.width)),
      y: Math.max(0, Math.min(REF_H, (y * REF_H) / c.height)),
    };
  }

  _eventToCanvas(e) {
    const c = this.$('canvas');
    const rect = c.getBoundingClientRect();
    const scale = c.width / rect.width;
    return {
      x: (e.clientX - rect.left) * scale,
      y: (e.clientY - rect.top) * scale,
      scale,
    };
  }

  _findVertex(pt) {
    const hit = 14 * pt.scale;
    const polys = [
      ['zone', this._zone],
      ['street', this._street],
    ];
    for (const [name, poly] of polys) {
      for (let i = poly.length - 1; i >= 0; i--) {
        const p = this._refToPx(poly[i]);
        const dx = p.x - pt.x;
        const dy = p.y - pt.y;
        if (dx * dx + dy * dy <= hit * hit) return { poly: name, index: i };
      }
    }
    return null;
  }

  _pointerDown(e) {
    if (!this._img) return;
    e.preventDefault();
    try {
      this.$('canvas').setPointerCapture(e.pointerId);
    } catch (_) {
      // negeren
    }
    const pt = this._eventToCanvas(e);
    const found = this._findVertex(pt);
    if (found) {
      this._drag = found;
      return;
    }
    const poly = this._mode === 'zone' ? this._zone : this._street;
    poly.push(this._pxToRef(pt.x, pt.y));
    this._draw();
  }

  _pointerMove(e) {
    if (!this._drag) return;
    e.preventDefault();
    const pt = this._eventToCanvas(e);
    const poly = this._drag.poly === 'zone' ? this._zone : this._street;
    if (!poly[this._drag.index]) return;
    poly[this._drag.index] = this._pxToRef(pt.x, pt.y);
    this._draw();
  }

  _pointerUp(e) {
    if (this._drag) {
      this._drag = null;
      try {
        this.$('canvas').releasePointerCapture(e.pointerId);
      } catch (_) {
        // negeren
      }
    }
  }

  _polyPath(ctx, poly) {
    ctx.beginPath();
    poly.forEach((p, i) => {
      const q = this._refToPx(p);
      if (i === 0) ctx.moveTo(q.x, q.y);
      else ctx.lineTo(q.x, q.y);
    });
    ctx.closePath();
  }

  _draw() {
    const c = this.$('canvas');
    if (!this._img || !c.width) return;
    const ctx = c.getContext('2d');
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.drawImage(this._img, 0, 0, c.width, c.height);

    const lineW = Math.max(2, c.width / 450);
    const rad = Math.max(4, c.width / 180);

    const paint = (poly, fill, stroke) => {
      if (poly.length < 3) return;
      ctx.save();
      this._polyPath(ctx, poly);
      ctx.fillStyle = fill;
      ctx.fill();
      ctx.lineWidth = lineW;
      ctx.strokeStyle = stroke;
      ctx.stroke();
      ctx.restore();
    };

    paint(this._street, 'rgba(198, 40, 40, 0.28)', 'rgba(198, 40, 40, 0.95)');
    paint(this._zone, 'rgba(46, 125, 50, 0.30)', 'rgba(46, 125, 50, 0.95)');

    const open = (poly, stroke) => {
      if (poly.length === 0 || poly.length >= 3) return;
      ctx.beginPath();
      poly.forEach((p, i) => {
        const q = this._refToPx(p);
        if (i === 0) ctx.moveTo(q.x, q.y);
        else ctx.lineTo(q.x, q.y);
      });
      ctx.lineWidth = lineW;
      ctx.strokeStyle = stroke;
      ctx.stroke();
    };
    open(this._zone, '#2e7d32');
    open(this._street, '#c62828');

    const dots = (poly, stroke) => {
      for (const p of poly) {
        const q = this._refToPx(p);
        ctx.beginPath();
        ctx.arc(q.x, q.y, rad, 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
        ctx.lineWidth = Math.max(1.5, lineW * 0.6);
        ctx.strokeStyle = stroke;
        ctx.stroke();
      }
    };
    dots(this._zone, '#2e7d32');
    dots(this._street, '#c62828');
  }
}

customElements.define('oprit-zones-panel', OpritZonesPanel);
})();
