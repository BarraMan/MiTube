// Utilidades de interfaz compartidas (sin innerHTML con datos: solo textContent/createElement).

// iPadOS se presenta como Mac, pero con pantalla táctil
export const esIOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

// Preferencias de este navegador (volumen, modo cinema, animación): localStorage con respaldo
// en memoria. Las cookies de versiones anteriores se siguen leyendo. La sesión no pasa por aquí.
const _mem = new Map();

export const store = {
  get(key) {
    try {
      const v = localStorage.getItem(key);
      if (v !== null) return v;
    } catch { /* almacenamiento bloqueado */ }
    try {
      const m = document.cookie.match(new RegExp('(?:^|; )' + key + '=([^;]*)'));
      if (m) return decodeURIComponent(m[1]);
    } catch { /* sin cookies */ }
    return _mem.has(key) ? _mem.get(key) : null;
  },
  set(key, value) {
    _mem.set(key, value);
    try { localStorage.setItem(key, value); } catch { /* almacenamiento bloqueado */ }
  },
  remove(key) {
    _mem.delete(key);
    try { localStorage.removeItem(key); } catch { /* almacenamiento bloqueado */ }
    try { document.cookie = `${key}=; path=/; max-age=0`; } catch { /* sin cookies */ }
  },
};

let toastTimer = null;

export function toast(msg, isError = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.toggle('error', isError);
  t.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), 3500);
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

export function elFrom(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Ícono de trazo (o relleno) en una rejilla de 24×24
export function svgIcon(d, width = 2, filled = false) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('width', '16');
  svg.setAttribute('height', '16');
  svg.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS(ns, 'path');
  p.setAttribute('d', d);
  p.setAttribute('fill', filled ? 'currentColor' : 'none');
  if (!filled) {
    p.setAttribute('stroke', 'currentColor');
    p.setAttribute('stroke-width', String(width));
    p.setAttribute('stroke-linecap', 'round');
  }
  svg.appendChild(p);
  return svg;
}

export function plural(n, one, many) {
  return `${n.toLocaleString('es-MX')} ${n === 1 ? one : many}`;
}

// Duración total de una lista: "48 min" o "3 h 05 min"
export function formatTotal(seconds) {
  const min = Math.max(1, Math.round(seconds / 60));
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, '0')} min`;
}

export function closeDropdowns() {
  document.querySelectorAll('.dropdown').forEach((d) => d.classList.add('hidden'));
  document.querySelectorAll('.pl-dl[aria-expanded="true"]').forEach((b) => b.setAttribute('aria-expanded', 'false'));
}

// Cierra dropdowns al hacer clic fuera o con Escape
export function bindGlobalDropdownClose() {
  const closeAll = closeDropdowns;
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.dropdown-host') && !e.target.closest('.pl-dl')) closeAll();
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeAll(); });
}

export function debounce(fn, ms) {
  let t = null;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}
