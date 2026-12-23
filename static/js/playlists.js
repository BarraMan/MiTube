// Listas de reproducción: las del usuario y las de MiTube (compartidas, que solo modifica un
// administrador). Índice, detalle, orden y diálogos.
import { api, ApiError } from './api.js';
import { currentTrack, desdeActual, getQueue, playList, setShuffle, syncQueue } from './player.js';
import { markActive, trackRow } from './trackrow.js';
import { elFrom, formatTotal, plural, svgIcon, toast } from './ui.js';

const $ = (id) => document.getElementById(id);
const PLAY = 'M8 5v14l11-7z';
const MAX_TEMAS = 1000;  // por lista (server/listas.py)

let detail = null;      // lista abierta (con sus temas) o null en el índice
let lists = null;       // { own, shared }
let isAdmin = () => false;
let addTarget = null;   // tema del diálogo "Agregar a una lista"
let onNameSubmit = null;
let request = 0;        // descarta respuestas que llegan después de cambiar de vista

const errMsg = (err, fallback) => (err instanceof ApiError ? err.message : fallback);
const apiOf = (p) => (p.shared ? api.shared : api.playlists);
// Identifica la cola: los dos tipos de lista tienen numeración propia
const sourceOf = (p) => (p.shared ? `mitube-${p.id}` : p.id);
const editable = (p) => !p.shared || isAdmin();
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
  if (!lists) panel.replaceChildren(...Array.from({ length: 3 }, () => elFrom('div', 'skeleton')));
  try {
    const [own, shared] = await Promise.all([api.playlists.all(), api.shared.all()]);
    if (mine !== request) return;
    lists = { own: own.playlists, shared: shared.playlists.map((p) => ({ ...p, shared: true })) };
    paintIndex();
  } catch (err) {
    if (mine !== request) return;
    panel.replaceChildren(elFrom('div', 'list-empty', 'No se pudieron cargar las listas.'));
    toast(errMsg(err, 'No se pudieron cargar las listas.'), true);
  }
}

function paintIndex() {
  const tools = elFrom('div', 'lists-tools');
  tools.append(
    button('btn-primary', 'Nueva lista', () => askName('Nueva lista', '', 'Crear', createEmpty), 'M12 5v14M5 12h14'),
    button('btn-ghost', 'Guardar la cola actual', saveQueue),
  );
  const nodes = [elFrom('h2', 'list-section', 'Mis listas'), tools, lists.own.length ? indexRows(lists.own)
    : elFrom('div', 'list-empty', 'Aún no tienes listas. Crea una o agrega temas desde el menú de cada canción.')];
  if (lists.shared.length) {
    nodes.push(elFrom('h2', 'list-section', 'Listas de MiTube'),
      elFrom('p', 'hint list-section-note', 'Para todos. Copia una a tus listas para cambiarla a tu gusto.'),
      indexRows(lists.shared));
  }
  $('playlists-panel').replaceChildren(...nodes);
}

function indexRows(items) {
  const ul = elFrom('ul', 'list-index');
  for (const p of items) {
    const li = elFrom('li', 'list-row');
    const open = elFrom('button', 'list-open');
    open.type = 'button';
    const text = elFrom('span', 'pl-text');
    text.append(elFrom('span', 'pl-title', p.name), elFrom('span', 'pl-sub', summary(p.track_count, p.duration)));
    if (p.description) text.append(elFrom('span', 'list-desc', p.description));
    const thumb = elFrom('span', 'pl-thumb');
    thumb.appendChild(svgIcon('M4 6h16M4 12h10M4 18h10M18 12v7', 2));
    open.append(thumb, text);
    open.addEventListener('click', () => openPlaylist(p));
    const play = button('btn-icon', '', () => playFromIndex(p), PLAY);
    play.title = 'Reproducir lista';
    play.setAttribute('aria-label', `Reproducir la lista ${p.name}`);
    play.disabled = !p.track_count;
    li.append(open, play);
    ul.appendChild(li);
  }
  return ul;
}

async function createEmpty(name) {
  const res = await api.playlists.create({ name });
  toast(`Lista “${res.name}” creada.`);
  await openPlaylist(res);
}

function saveQueue() {
  const cola = getQueue();
  const ids = cola.length > MAX_TEMAS ? desdeActual(MAX_TEMAS) : [...cola];
  if (!ids.length) { toast('La cola está vacía.', true); return; }
  askName('Guardar la cola actual', '', 'Guardar', async (name) => {
    const res = await api.playlists.create({ name, track_ids: ids });
    toast(`Lista “${res.name}” creada con ${plural(res.added, 'tema', 'temas')}.`);
    await openPlaylist(res);
  }, ids.length < cola.length ? `Una lista admite ${plural(MAX_TEMAS, 'tema', 'temas')}: se guardarán el actual y los que siguen.`
    : `Se guardarán ${plural(ids.length, 'tema', 'temas')} en el orden de la cola.`);
}

async function playFromIndex(item) {
  try {
    const p = await load(item);
    playList(sourceOf(p), p.tracks);
  } catch (err) { toast(errMsg(err, 'No se pudo abrir la lista.'), true); }
}

// ---------- Detalle ----------

const load = async (item) => ({ ...await apiOf(item).get(item.id), shared: !!item.shared });

async function openPlaylist(item) {
  const mine = ++request;
  try {
    const p = await load(item);
    if (mine !== request) return;
    detail = p;
    paintDetail();
  } catch (err) {
    toast(errMsg(err, 'No se pudo abrir la lista.'), true);
    if (mine === request) await showPlaylists();
  }
}

function paintDetail() {
  const p = detail;
  const back = button('btn-ghost list-back', '← Listas', showPlaylists);
  const title = elFrom('h2', 'list-title', p.name);
  const count = elFrom('p', 'muted small', summary(p.tracks.length, p.tracks.reduce((s, t) => s + (t.duration || 0), 0)));
  const desc = elFrom('p', 'list-detail-desc', p.description || '');
  const tools = elFrom('div', 'lists-tools');
  const play = button('btn-primary', 'Reproducir', () => playList(sourceOf(p), p.tracks), PLAY);
  const shuffle = button('btn-ghost', 'Aleatorio', () => { setShuffle(true); playList(sourceOf(p), p.tracks); });
  const copy = button('btn-ghost', p.shared ? 'Copiar a mis listas' : 'Duplicar', () => copyList(p, copy));
  play.disabled = shuffle.disabled = !p.tracks.length;
  tools.append(play, shuffle, copy);
  if (p.shared && isAdmin()) tools.append(
    button('btn-ghost', 'Editar', () => askName('Editar lista de MiTube', p.name, 'Guardar', async (name, description) => {
      const res = await api.shared.rename(p.id, { name, description });
      title.textContent = p.name = res.name;
      desc.textContent = p.description = res.description;
      toast('Lista actualizada.');
    }, 'El cambio lo verán todos los usuarios.', p.description)),
    button('btn-ghost danger', 'Eliminar', () => removeList(p)));
  if (!p.shared) tools.append(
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
      onPlay: () => playList(sourceOf(p), p.tracks, t.id),
      extra: !editable(p) ? [] : [{ label: 'Quitar de esta lista', onClick: () => removeTrack(p, t) }],
    });
    if (editable(p)) {
      li.classList.add('sortable');
      li.prepend(dragHandle(p, t, li, ul));
    }
    ul.appendChild(li);
  });
  $('playlists-panel').replaceChildren(back, title, desc, count, tools, p.tracks.length ? ul
    : elFrom('div', 'list-empty', 'La lista está vacía. Agrega temas desde el menú de cada canción.'));
  markActive(currentTrack());
}

async function copyList(p, copy) {
  copy.disabled = true;
  try {
    const res = await apiOf(p).copy(p.id);
    toast(`Lista “${res.name}” creada en Mis listas.`);
    if (detail === p) await openPlaylist(res);
  } catch (err) { toast(errMsg(err, 'No se pudo copiar la lista.'), true); }
  finally { copy.disabled = false; }
}

async function removeList(p) {
  if (!confirm(p.shared ? `¿Eliminar “${p.name}” para todos los usuarios? Las copias que hayan hecho se conservan.`
    : `¿Eliminar la lista “${p.name}”? Los temas seguirán en la biblioteca.`)) return;
  try {
    await apiOf(p).remove(p.id);
    toast('Lista eliminada.');
    await showPlaylists();
  } catch (err) { toast(errMsg(err, 'No se pudo eliminar la lista.'), true); }
}

async function removeTrack(p, t) {
  try {
    await apiOf(p).removeTrack(p.id, t.id);
    p.tracks = p.tracks.filter((x) => x.id !== t.id);
    syncQueue(sourceOf(p), p.tracks);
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
  syncQueue(sourceOf(p), tracks);
  const ids = tracks.map((t) => t.id);
  // En serie: varios movimientos seguidos se guardan en el orden en que se hicieron
  saving = saving.then(() => apiOf(p).reorder(p.id, ids)).catch(async (err) => {
    toast(errMsg(err, 'No se pudo guardar el orden.'), true);
    if (detail === p) await openPlaylist(p);
  });
}

// ---------- Diálogos ----------

// Con `description` (texto) el diálogo pide también la descripción
function askName(title, value, action, onSubmit, note = '', description = null) {
  const f = $('list-name-form');
  $('list-name-title').textContent = title;
  $('list-name-note').textContent = note;
  $('list-name-ok').textContent = action;
  $('list-name-error').textContent = '';
  f.elements.name.value = value;
  $('list-desc-field').classList.toggle('hidden', description === null);
  f.elements.description.value = description || '';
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
  box.replaceChildren(elFrom('p', 'muted small', 'Cargando las listas…'));
  $('list-add-dialog').showModal();
  try {
    const [own, shared] = await Promise.all([
      api.playlists.all({ track_id: track.id }), isAdmin() ? api.shared.all({ track_id: track.id }) : { playlists: [] }]);
    if (addTarget !== track) return;
    const option = (p) => {
      const b = button('list-option', '', () => addTo(p));
      b.append(elFrom('span', 'pl-title', p.name),
        elFrom('span', 'pl-sub', p.contains ? 'Ya está en la lista' : plural(p.track_count, 'tema', 'temas')));
      b.disabled = p.contains;
      return b;
    };
    box.replaceChildren(...(own.playlists.length ? own.playlists.map(option)
      : [elFrom('p', 'muted small', 'Aún no tienes listas: crea la primera aquí abajo.')]));
    if (shared.playlists.length) box.append(elFrom('p', 'muted small list-group', 'Listas de MiTube (para todos)'),
      ...shared.playlists.map((p) => option({ ...p, shared: true })));
  } catch (err) {
    box.replaceChildren();
    $('list-add-error').textContent = errMsg(err, 'No se pudieron cargar las listas.');
  }
}

async function addTo(p) {
  try {
    const res = await apiOf(p).addTracks(p.id, [addTarget.id]);
    $('list-add-dialog').close();
    toast(res.added ? `Agregado a “${p.name}”.` : `Ya estaba en “${p.name}”.`);
    await refreshAfterAdd(p);
  } catch (err) { $('list-add-error').textContent = errMsg(err, 'No se pudo agregar el tema.'); }
}

async function refreshAfterAdd(p) {
  if ($('playlists-panel').classList.contains('hidden')) return;
  if (!detail) await showPlaylists();
  else if (sourceOf(detail) === sourceOf(p)) {
    await openPlaylist(p);
    if (detail) syncQueue(sourceOf(p), detail.tracks);
  }
}

export function initPlaylists(opts) {
  isAdmin = opts.isAdmin;
  $('list-name-cancel').addEventListener('click', () => $('list-name-dialog').close());
  $('list-name-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const f = e.target;
    submitDialog(f, $('list-name-error'), async () => {
      await onNameSubmit(f.elements.name.value.trim(), f.elements.description.value.trim());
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
      await refreshAfterAdd(res);
    });
  });
}
