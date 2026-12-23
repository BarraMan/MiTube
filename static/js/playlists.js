// Listas de reproducción del usuario: índice, detalle, orden y diálogos.
import { api, ApiError } from './api.js';
import { currentTrack, getQueue, playQueue, syncQueue } from './player.js';
import { markActive, trackRow } from './trackrow.js';
import { elFrom, formatTotal, plural, svgIcon, toast } from './ui.js';

const $ = (id) => document.getElementById(id);
const PLAY = 'M8 5v14l11-7z';

let detail = null;      // lista abierta (con sus temas) o null en el índice
let lists = [];
let addTarget = null;   // tema del diálogo "Agregar a una lista"
let onNameSubmit = null;
let request = 0;        // descarta respuestas que llegan después de cambiar de vista

const errMsg = (err, fallback) => (err instanceof ApiError ? err.message : fallback);
const summary = (n, seconds) => plural(n, 'tema', 'temas') + (n ? ` · ${formatTotal(seconds)}` : '');

function button(className, label, onClick, icon) {
  const b = elFrom('button', className);
  b.type = 'button';
  if (icon) b.appendChild(svgIcon(icon, 2, icon === PLAY));
  b.append(label);
  b.addEventListener('click', onClick);
  return b;
}

// ---------- Índice ----------

export async function showPlaylists() {
  detail = null;
  const mine = ++request;
  const panel = $('playlists-panel');
  if (!lists.length) panel.replaceChildren(...Array.from({ length: 3 }, () => elFrom('div', 'skeleton')));
  try {
    const res = await api.playlists.all();
    if (mine !== request) return;
    lists = res.playlists;
    paintIndex();
  } catch (err) {
    if (mine !== request) return;
    panel.replaceChildren(elFrom('div', 'list-empty', 'No se pudieron cargar tus listas.'));
    toast(errMsg(err, 'No se pudieron cargar tus listas.'), true);
  }
}

function paintIndex() {
  const tools = elFrom('div', 'lists-tools');
  tools.append(
    button('btn-primary', 'Nueva lista', () => askName('Nueva lista', '', 'Crear', createEmpty), 'M12 5v14M5 12h14'),
    button('btn-ghost', 'Guardar la cola actual', saveQueue),
  );
  const ul = elFrom('ul', 'playlist');
  for (const p of lists) {
    const li = elFrom('li', 'list-row');
    const open = elFrom('button', 'list-open');
    open.type = 'button';
    const text = elFrom('span', 'pl-text');
    text.append(elFrom('span', 'pl-title', p.name), elFrom('span', 'pl-sub', summary(p.track_count, p.duration)));
    const thumb = elFrom('span', 'pl-thumb');
    thumb.appendChild(svgIcon('M4 6h16M4 12h10M4 18h10M18 12v7', 2));
    open.append(thumb, text);
    open.addEventListener('click', () => openPlaylist(p.id));
    const play = button('btn-icon', '', () => playFromIndex(p.id), PLAY);
    play.title = 'Reproducir lista';
    play.setAttribute('aria-label', `Reproducir la lista ${p.name}`);
    play.disabled = !p.track_count;
    li.append(open, play);
    ul.appendChild(li);
  }
  $('playlists-panel').replaceChildren(tools, lists.length ? ul
    : elFrom('div', 'list-empty', 'Aún no tienes listas. Crea una o agrega temas desde el menú de cada canción.'));
}

async function createEmpty(name) {
  const res = await api.playlists.create({ name });
  toast(`Lista “${res.name}” creada.`);
  await openPlaylist(res.id);
}

function saveQueue() {
  const ids = getQueue().map((t) => t.id);
  if (!ids.length) { toast('La cola está vacía.', true); return; }
  askName('Guardar la cola actual', '', 'Guardar', async (name) => {
    const res = await api.playlists.create({ name, track_ids: ids });
    toast(`Lista “${res.name}” creada con ${plural(res.added, 'tema', 'temas')}.`);
    await openPlaylist(res.id);
  }, `Se guardarán ${plural(ids.length, 'tema', 'temas')} en su orden actual.`);
}

async function playFromIndex(id) {
  try {
    const p = await api.playlists.get(id);
    if (p.tracks.length) playQueue(p.tracks, 0, p.id);
  } catch (err) { toast(errMsg(err, 'No se pudo abrir la lista.'), true); }
}

// ---------- Detalle ----------

async function openPlaylist(id) {
  const mine = ++request;
  try {
    const p = await api.playlists.get(id);
    if (mine !== request) return;
    detail = p;
    paintDetail();
  } catch (err) {
    toast(errMsg(err, 'No se pudo abrir la lista.'), true);
    if (mine === request) await showPlaylists();
  }
}

function shuffled(tracks) {
  const a = [...tracks];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function paintDetail() {
  const p = detail;
  const back = button('btn-ghost list-back', '← Mis listas', showPlaylists);
  const title = elFrom('h2', 'list-title', p.name);
  const count = elFrom('p', 'muted small', summary(p.tracks.length, p.tracks.reduce((s, t) => s + (t.duration || 0), 0)));
  const tools = elFrom('div', 'lists-tools');
  const play = button('btn-primary', 'Reproducir', () => playQueue(p.tracks, 0, p.id), PLAY);
  const shuffle = button('btn-ghost', 'Aleatorio', () => playQueue(shuffled(p.tracks), 0, p.id, true));
  play.disabled = shuffle.disabled = !p.tracks.length;
  tools.append(play, shuffle,
    button('btn-ghost', 'Renombrar', () => askName('Renombrar lista', p.name, 'Guardar', async (name) => {
      const res = await api.playlists.rename(p.id, { name });
      p.name = res.name;
      title.textContent = res.name;
      toast('Lista renombrada.');
    })),
    button('btn-ghost danger', 'Eliminar', () => removeList(p)));

  const ul = elFrom('ul', 'playlist');
  p.tracks.forEach((t) => {
    const li = trackRow(t, {
      onPlay: () => playQueue(p.tracks, p.tracks.indexOf(t), p.id),
      extra: [{ label: 'Quitar de esta lista', onClick: () => removeTrack(p, t) }],
    });
    li.classList.add('sortable');
    li.prepend(dragHandle(p, t, li, ul));
    ul.appendChild(li);
  });
  $('playlists-panel').replaceChildren(back, title, count, tools, p.tracks.length ? ul
    : elFrom('div', 'list-empty', 'La lista está vacía. Agrega temas desde el menú de cada canción.'));
  markActive(currentTrack());
}

async function removeList(p) {
  if (!confirm(`¿Eliminar la lista “${p.name}”? Los temas seguirán en la biblioteca.`)) return;
  try {
    await api.playlists.remove(p.id);
    toast('Lista eliminada.');
    await showPlaylists();
  } catch (err) { toast(errMsg(err, 'No se pudo eliminar la lista.'), true); }
}

async function removeTrack(p, t) {
  try {
    await api.playlists.removeTrack(p.id, t.id);
    p.tracks = p.tracks.filter((x) => x.id !== t.id);
    syncQueue(p.id, p.tracks);
    if (detail === p) paintDetail();
    toast('Tema quitado de la lista.');
  } catch (err) { toast(errMsg(err, 'No se pudo quitar el tema.'), true); }
}

// ---------- Orden: arrastrar el asidero (mouse o dedo) o flechas del teclado ----------

function dragHandle(p, t, li, ul) {
  const h = elFrom('button', 'pl-handle');
  h.type = 'button';
  h.title = 'Arrastra para ordenar';
  h.setAttribute('aria-label', `Mover ${t.title}; usa las flechas arriba y abajo`);
  h.appendChild(svgIcon('M5 9h14M5 15h14', 2));

  h.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    e.preventDefault();
    h.setPointerCapture(e.pointerId);
    li.classList.add('dragging');
    const move = (ev) => {
      const y = ev.clientY;
      const prev = li.previousElementSibling;
      const next = li.nextElementSibling;
      if (prev && y < middle(prev)) ul.insertBefore(li, prev);
      else if (next && y > middle(next)) ul.insertBefore(next, li);
      // Desplazar al acercarse al borde (la lista en escritorio, la página en móvil)
      const inner = ul.scrollHeight > ul.clientHeight + 1;
      const box = inner ? ul.getBoundingClientRect() : { top: 70, bottom: innerHeight };
      const step = y < box.top + 40 ? -12 : y > box.bottom - 40 ? 12 : 0;
      if (step) (inner ? ul : window).scrollBy(0, step);
    };
    const end = () => {
      h.removeEventListener('pointermove', move);
      h.removeEventListener('pointerup', end);
      h.removeEventListener('pointercancel', end);
      li.classList.remove('dragging');
      saveOrder(p, ul);
    };
    h.addEventListener('pointermove', move);
    h.addEventListener('pointerup', end);
    h.addEventListener('pointercancel', end);
  });

  h.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    e.preventDefault();
    if (e.key === 'ArrowUp' && li.previousElementSibling) ul.insertBefore(li, li.previousElementSibling);
    else if (e.key === 'ArrowDown' && li.nextElementSibling) ul.insertBefore(li.nextElementSibling, li);
    else return;
    h.focus();
    saveOrder(p, ul);
  });
  return h;
}

function middle(node) {
  const r = node.getBoundingClientRect();
  return r.top + r.height / 2;
}

let saving = Promise.resolve();

function saveOrder(p, ul) {
  const byId = new Map(p.tracks.map((t) => [String(t.id), t]));
  const tracks = [...ul.children].map((li) => byId.get(li.dataset.id));
  if (tracks.every((t, i) => t === p.tracks[i])) return;
  p.tracks = tracks;
  syncQueue(p.id, tracks);
  const ids = tracks.map((t) => t.id);
  // En serie: varios movimientos seguidos se guardan en el orden en que se hicieron
  saving = saving.then(() => api.playlists.reorder(p.id, ids)).catch(async (err) => {
    toast(errMsg(err, 'No se pudo guardar el orden.'), true);
    if (detail === p) await openPlaylist(p.id);
  });
}

// ---------- Diálogos ----------

function askName(title, value, action, onSubmit, note = '') {
  const f = $('list-name-form');
  $('list-name-title').textContent = title;
  $('list-name-note').textContent = note;
  $('list-name-ok').textContent = action;
  $('list-name-error').textContent = '';
  f.elements.name.value = value;
  onNameSubmit = onSubmit;
  $('list-name-dialog').showModal();
  f.elements.name.select();
}

async function submitDialog(form, errorNode, fn) {
  const ok = form.querySelector('[type=submit]');
  errorNode.textContent = '';
  ok.disabled = true;
  try { await fn(); }
  catch (err) { errorNode.textContent = errMsg(err, 'No se pudo guardar la lista.'); }
  finally { ok.disabled = false; }
}

export async function openAddDialog(track) {
  addTarget = track;
  $('list-add-track').textContent = `${track.title} · ${track.artist}`;
  $('list-add-error').textContent = '';
  $('list-add-form').reset();
  const box = $('list-add-options');
  box.replaceChildren(elFrom('p', 'muted small', 'Cargando tus listas…'));
  $('list-add-dialog').showModal();
  try {
    const { playlists } = await api.playlists.all({ track_id: track.id });
    if (addTarget !== track) return;
    box.replaceChildren(...playlists.map((p) => {
      const b = button('list-option', '', () => addTo(p));
      b.append(elFrom('span', 'pl-title', p.name),
        elFrom('span', 'pl-sub', p.contains ? 'Ya está en la lista' : plural(p.track_count, 'tema', 'temas')));
      b.disabled = p.contains;
      return b;
    }));
    if (!playlists.length) box.replaceChildren(elFrom('p', 'muted small', 'Aún no tienes listas: crea la primera aquí abajo.'));
  } catch (err) {
    box.replaceChildren();
    $('list-add-error').textContent = errMsg(err, 'No se pudieron cargar tus listas.');
  }
}

async function addTo(p) {
  try {
    const res = await api.playlists.addTracks(p.id, [addTarget.id]);
    $('list-add-dialog').close();
    toast(res.added ? `Agregado a “${p.name}”.` : `Ya estaba en “${p.name}”.`);
    await refreshAfterAdd(p.id);
  } catch (err) { $('list-add-error').textContent = errMsg(err, 'No se pudo agregar el tema.'); }
}

async function refreshAfterAdd(id) {
  if ($('playlists-panel').classList.contains('hidden')) return;
  if (!detail) await showPlaylists();
  else if (detail.id === id) {
    await openPlaylist(id);
    if (detail) syncQueue(id, detail.tracks);
  }
}

export function initPlaylists() {
  $('list-name-cancel').addEventListener('click', () => $('list-name-dialog').close());
  $('list-name-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.target;
    submitDialog(f, $('list-name-error'), async () => {
      await onNameSubmit(f.elements.name.value.trim());
      $('list-name-dialog').close();
    });
  });
  $('list-add-cancel').addEventListener('click', () => $('list-add-dialog').close());
  $('list-add-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.target;
    submitDialog(f, $('list-add-error'), async () => {
      const res = await api.playlists.create({ name: f.elements.name.value.trim(), track_ids: [addTarget.id] });
      $('list-add-dialog').close();
      toast(`Agregado a la lista nueva “${res.name}”.`);
      await refreshAfterAdd(res.id);
    });
  });
}
