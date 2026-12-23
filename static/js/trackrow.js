// Fila de un tema y su menú de opciones; la comparten la biblioteca y las listas.
import { mediaStatus, mediaUrl } from './api.js';
import { closeDropdowns, elFrom, formatTime, svgIcon, toast } from './ui.js';

let onAddToPlaylist = () => {};

export function initTrackRows(opts) {
  onAddToPlaylist = opts.onAddToPlaylist;
}

async function triggerDownload(id, kind) {
  if (await mediaStatus(mediaUrl.stream(id, kind)) === 404) {
    toast('El archivo de este tema ya no está disponible.', true);
    return;
  }
  const a = document.createElement('a');
  a.href = mediaUrl.download(id, kind);
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
  toast('Descarga iniciada…');
}

function option(menu, label, onClick) {
  const b = elFrom('button', '', label);
  b.type = 'button';
  b.setAttribute('role', 'menuitem');
  if (onClick) b.addEventListener('click', () => { closeDropdowns(); onClick(); });
  else b.disabled = true;
  menu.appendChild(b);
}

export function fillDownloadMenu(menu, t) {
  menu.replaceChildren();
  option(menu, 'Descargar Audio (MP3/M4A)', () => triggerDownload(t.id, 'audio'));
  if (t.has_video) option(menu, 'Descargar Video (MP4)', () => triggerDownload(t.id, 'video'));
  else option(menu, 'Video no disponible');
}

// Marca el tema en reproducción sin volver a pintar las listas
export function markActive(track) {
  document.querySelectorAll('.pl-item').forEach((li) => {
    li.classList.toggle('active', !!track && li.dataset.id === String(track.id));
  });
}

export function trackRow(t, { onPlay, extra = [] }) {
  const li = elFrom('li', 'pl-item');
  li.dataset.id = String(t.id);
  li.tabIndex = 0;

  const thumb = elFrom('div', 'pl-thumb');
  if (t.has_cover) {
    const img = document.createElement('img');
    img.loading = 'lazy';
    img.alt = '';
    img.addEventListener('error', () => { thumb.textContent = '♪'; });
    img.src = mediaUrl.cover(t.id);
    thumb.appendChild(img);
  } else {
    thumb.textContent = '♪';
  }

  const text = elFrom('div', 'pl-text');
  text.appendChild(elFrom('div', 'pl-title', t.title));
  text.appendChild(elFrom('div', 'pl-sub', `${t.artist}${t.album ? ' · ' + t.album : ''}`));

  const right = elFrom('div', 'pl-right dropdown-host');
  if (t.has_video) right.appendChild(elFrom('span', 'pl-badge', 'VIDEO'));
  right.appendChild(elFrom('span', 'pl-dur', formatTime(t.duration)));

  // Menú de opciones: agregar a lista, descargas y lo que añada cada vista
  const btn = elFrom('button', 'pl-dl');
  btn.type = 'button';
  btn.title = 'Opciones';
  btn.setAttribute('aria-label', `Opciones de ${t.title}`);
  btn.setAttribute('aria-haspopup', 'menu');
  btn.setAttribute('aria-expanded', 'false');
  btn.appendChild(svgIcon('M12 5v.01M12 12v.01M12 19v.01', 3));
  let menu = null;
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const open = menu && !menu.classList.contains('hidden');
    closeDropdowns();
    if (open) return;
    if (!menu) {
      menu = elFrom('div', 'dropdown');
      menu.setAttribute('role', 'menu');
      fillDownloadMenu(menu, t);
      const downloads = [...menu.children];
      option(menu, 'Agregar a una lista…', () => onAddToPlaylist(t));
      for (const x of extra) option(menu, x.label, x.onClick);
      menu.append(...downloads); // las descargas quedan al final
      right.appendChild(menu);
    }
    menu.classList.remove('hidden');
    btn.setAttribute('aria-expanded', 'true');
    menu.scrollIntoView({ block: 'nearest' });
  });
  right.appendChild(btn);

  li.append(thumb, text, right);
  li.addEventListener('click', (e) => {
    if (!e.target.closest('.pl-dl, .pl-handle, .dropdown')) onPlay();
  });
  li.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target === li) onPlay(); });
  return li;
}
