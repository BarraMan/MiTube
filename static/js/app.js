// Punto de entrada: autenticación, biblioteca, filtros, búsqueda y navegación.
import { api, ApiError } from './api.js';
import { initPlayer, playFromLibrary, prepararApertura, setLibraryQueue, currentTrack } from './player.js';
import { dejarTelevisor, retomarTelevisor } from './televisor.js';
import { initAdmin, showAdmin } from './admin.js';
import { initPwa } from './pwa.js';
import { initPlaylists, openAddDialog, showPlaylists } from './playlists.js';
import { fillDownloadMenu, initTrackRows, markActive, trackRow } from './trackrow.js';
import { bindGlobalDropdownClose, closeDropdowns, debounce, elFrom, plural, store, toast } from './ui.js';

const $ = (id) => document.getElementById(id);

const ui = {
  user: null,
  filter: 'all',       // all | genres | artists | albums | playlists
  subId: null,         // id de género/artista/álbum activo
  sort: 'recent',
  search: '',
  page: 1,             // página actual de la lista
  meta: { genres: [], artists: [], albums: [] },
  tracks: [],
  total: 0,            // nº total de temas (para paginación)
};

// ---------- Autenticación ----------

function showView(name) {
  $('offline-view').classList.toggle('hidden', name !== 'offline');
  $('auth-view').classList.toggle('hidden', name !== 'auth');
  $('app-view').classList.toggle('hidden', name !== 'app');
  $('admin-view').classList.toggle('hidden', name !== 'admin');
}

function authError(msg) { $('auth-error').textContent = msg || ''; }

function validateRegisterClientSide(f) {
  // Validación redundante en frontend (el backend re-valida siempre)
  const u = f.username.value.trim();
  if (!/^[a-zA-Z0-9_]{3,32}$/.test(u)) return 'Usuario: 3-32 letras, números o guion bajo.';
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(f.email.value.trim())) return 'Correo electrónico inválido.';
  const p = f.password.value;
  if (p.length < 10) return 'La contraseña debe tener al menos 10 caracteres.';
  if (!/[a-z]/.test(p) || !/[A-Z]/.test(p) || !/[0-9]/.test(p) || !/[^a-zA-Z0-9]/.test(p)) {
    return 'La contraseña necesita mayúscula, minúscula, dígito y símbolo.';
  }
  if (p !== f.password2.value) return 'Las contraseñas no coinciden.';
  return null;
}

function bindAuth() {
  $('tab-login').addEventListener('click', () => switchAuthTab(true));
  $('tab-register').addEventListener('click', () => switchAuthTab(false));

  $('login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    authError('');
    const f = e.target;
    try {
      const { user } = await api.login({ username: f.username.value.trim(), password: f.password.value });
      enterApp(user);
    } catch (err) {
      authError(err instanceof ApiError ? err.message : 'No se pudo conectar con el servidor.');
    }
  });

  $('register-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    authError('');
    const f = e.target;
    const clientErr = validateRegisterClientSide(f);
    if (clientErr) { authError(clientErr); return; }
    try {
      const { user } = await api.register({
        username: f.username.value.trim(), email: f.email.value.trim(), password: f.password.value,
      });
      enterApp(user);
    } catch (err) {
      authError(err instanceof ApiError ? err.message : 'No se pudo conectar con el servidor.');
    }
  });

  $('btn-logout').addEventListener('click', async () => {
    try {
      await api.logout();
    } catch (err) {
      // La cookie solo la puede borrar el servidor: no fingir que la sesión se cerró
      if (!(err instanceof ApiError && err.status === 401)) { toast('No se pudo cerrar la sesión.', true); return; }
    }
    dejarTelevisor();
    location.reload(); // detiene la reproducción y olvida los datos de esta cuenta
  });
}

function switchAuthTab(login) {
  $('tab-login').classList.toggle('active', login);
  $('tab-register').classList.toggle('active', !login);
  $('login-form').classList.toggle('hidden', !login);
  $('register-form').classList.toggle('hidden', login);
  authError('');
}

async function enterApp(user) {
  ui.user = user;
  $('user-name').textContent = user.username;
  $('btn-admin').classList.toggle('hidden', user.role !== 'admin');
  showView('app');
  retomarTelevisor().then(prepararApertura);
  await refreshMeta();
  await refreshTracks();
}

// ---------- Biblioteca / filtros ----------

async function refreshMeta() {
  try { ui.meta = await api.meta(); } catch { toast('No se pudieron cargar los filtros.', true); }
  paintSubfilter();
}

function currentParams() {
  const p = { sort: ui.sort };
  if (ui.search) p.q = ui.search;
  if (ui.subId != null) {
    if (ui.filter === 'genres') p.genre_id = ui.subId;
    if (ui.filter === 'artists') p.artist_id = ui.subId;
    if (ui.filter === 'albums') p.album_id = ui.subId;
  }
  return p;
}

async function refreshTracks() {
  const inPlaylists = ui.filter === 'playlists';
  $('library-panel').classList.toggle('hidden', inPlaylists);
  $('playlists-panel').classList.toggle('hidden', !inPlaylists);
  if (inPlaylists) { await showPlaylists(); return; }
  const list = $('playlist');
  list.replaceChildren(...Array.from({ length: 6 }, () => elFrom('li', 'skeleton')));
  try {
    const params = currentParams();
    const { tracks, total, page, has_next, has_prev } = await api.tracks({ ...params, page: ui.page, per_page: 100 });
    ui.tracks = tracks;
    ui.total = total || 0;
    ui.page = page || 1;
    ui.has_next = has_next;
    ui.has_prev = has_prev;
    setLibraryQueue({ clave: JSON.stringify(params), pagina: tracks, total: ui.total, pedirIds: () => api.trackIds(params) });
    paintList();
    paintPagination();
  } catch (err) {
    list.replaceChildren();
    if (err instanceof ApiError && err.status === 401) { showView('auth'); return; }
    toast('Error al cargar la biblioteca.', true);
  }
}

function paintSubfilter() {
  const box = $('subfilter');
  box.replaceChildren();
  if (ui.filter === 'all' || ui.filter === 'playlists') { box.classList.add('hidden'); return; }
  const items = ui.filter === 'genres' ? ui.meta.genres
    : ui.filter === 'artists' ? ui.meta.artists
    : ui.meta.albums;
  for (const item of items) {
    const label = ui.filter === 'albums' ? `${item.title}${item.artist ? ' · ' + item.artist : ''}` : item.name;
    const b = elFrom('button', ui.subId === item.id ? 'active' : '', label);
    b.addEventListener('click', () => {
      ui.subId = ui.subId === item.id ? null : item.id;
      ui.page = 1;
      paintSubfilter();
      refreshTracks();
    });
    box.appendChild(b);
  }
  box.classList.remove('hidden');
}

function paintList() {
  $('list-empty').classList.toggle('hidden', ui.tracks.length > 0);
  $('list-count').textContent = plural(ui.tracks.length, 'tema', 'temas');
  $('playlist').replaceChildren(...ui.tracks.map((t) => trackRow(t, { onPlay: () => playFromLibrary(t.id) })));
  markActive(currentTrack());
}

// ---------- Eventos globales ----------

function bindLibraryControls() {
  document.querySelectorAll('.filter-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.filter-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      ui.filter = btn.dataset.filter;
      ui.subId = null;
      ui.page = 1;
      paintSubfilter();
      refreshTracks();
    });
  });

  $('sort-select').addEventListener('change', (e) => {
    ui.sort = e.target.value;
    ui.page = 1;
    refreshTracks();
  });

  $('search-input').addEventListener('input', debounce((e) => {
    ui.search = e.target.value.trim();
    ui.page = 1;
    // Buscar desde "Listas" lleva a la biblioteca, que es donde se muestran los resultados
    if (ui.filter === 'playlists') document.querySelector('.filter-btn[data-filter="all"]').click();
    else refreshTracks();
  }, 300));

  // Descargar tema actual (dropdown)
  $('btn-download-current').addEventListener('click', (e) => {
    e.stopPropagation();
    const t = currentTrack();
    if (!t) { toast('No hay ningún tema en reproducción.', true); return; }
    const host = $('dl-current-menu');
    const wasHidden = host.classList.contains('hidden');
    closeDropdowns();
    fillDownloadMenu(host, t);
    host.classList.toggle('hidden', !wasHidden);
  });
  $('btn-add-current').addEventListener('click', () => {
    const t = currentTrack();
    if (t) openAddDialog(t);
  });

  // Cambiar la propia contraseña (diálogo)
  bindChangePassword();

  $('btn-admin').addEventListener('click', () => { showView('admin'); showAdmin(); });
  $('btn-change-pw').addEventListener('click', () => openChangePw());

  // Paginación: botones "anteriores/siguientes 100"
  $('page-prev').addEventListener('click', () => {
    if (ui.page > 1) { ui.page -= 1; refreshTracks(); }
  });
  $('page-next').addEventListener('click', () => {
    if (ui.has_next) { ui.page += 1; refreshTracks(); }
  });

  $('btn-back-app').addEventListener('click', async () => {
    showView('app');
    await refreshMeta();
    await refreshTracks();
  });
}

// ---------- Paginación (100 por página) ----------

function paintPagination() {
  const box = $('pagination');
  const info = $('page-info');
  const per = 100;
  const start = (ui.page - 1) * per + 1;
  const end = Math.min(ui.page * per, ui.total);
  info.textContent = ui.total > 0
    ? `${start}–${end} de ${ui.total}`
    : `${ui.total} temas`;
  $('page-prev').disabled = !ui.has_prev;
  $('page-next').disabled = !ui.has_next;
  box.classList.toggle('hidden', ui.total <= per); // se oculta si caben en una página
}

// ---------- Cambio de la propia contraseña ----------

function openChangePw() {
  const f = $('change-pw-form');
  f.current.value = '';
  f.new.value = '';
  f.confirm.value = '';
  $('change-pw-error').textContent = '';
  $('change-pw-dialog').showModal();
}

function validateChangePwClientSide(f) {
  if (f.new.value.length < 10) return 'La nueva contraseña debe tener al menos 10 caracteres.';
  if (!/[a-z]/.test(f.new.value) || !/[A-Z]/.test(f.new.value) || !/[0-9]/.test(f.new.value) || !/[^a-zA-Z0-9]/.test(f.new.value)) {
    return 'La contraseña necesita mayúscula, minúscula, dígito y símbolo.';
  }
  if (f.new.value !== f.confirm.value) return 'Las contraseñas no coinciden.';
  return null;
}

function bindChangePassword() {
  $('change-pw-cancel').addEventListener('click', () => $('change-pw-dialog').close());
  $('change-pw-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('change-pw-error').textContent = '';
    const f = e.target;
    const clientErr = validateChangePwClientSide(f);
    if (clientErr) { $('change-pw-error').textContent = clientErr; return; }
    try {
      await api.changePassword({ current: f.current.value, new: f.new.value });
      $('change-pw-dialog').close();
      toast('Contraseña cambiada correctamente.');
    } catch (err) {
      $('change-pw-error').textContent = err instanceof ApiError ? err.message : 'No se pudo cambiar la contraseña.';
    }
  });
}

// ---------- Arranque ----------

async function applyPublicConfig() {
  try {
    const cfg = await api.config();
    const allowed = !!cfg.public_registration;
    $('tab-register').classList.toggle('hidden', !allowed);
    if (!allowed) switchAuthTab(true); // forzar pestaña de login
  } catch { /* si falla, se deja el comportamiento por defecto */ }
}

async function boot() {
  bindAuth();
  bindLibraryControls();
  bindGlobalDropdownClose();
  initPlayer({ onTrackChange: markActive });
  initTrackRows({ onAddToPlaylist: openAddDialog });
  initPlaylists({ isAdmin: () => ui.user?.role === 'admin' });
  initPwa();
  store.remove('mitube_token'); // cookie de versiones anteriores, legible por JavaScript
  initAdmin({ notifyLibraryChanged: refreshMeta, onSettingsChanged: applyPublicConfig });
  $('btn-retry').addEventListener('click', start);
  addEventListener('online', () => { if (!$('offline-view').classList.contains('hidden')) start(); });
  await start();
}

async function start() {
  let user;
  try { user = await api.me(); } catch (err) {
    applyPublicConfig();
    // Sin respuesta del servidor no se sabe si hay sesión: no pedir la contraseña
    if (err instanceof ApiError && err.status < 500) showView('auth');
    else showOffline();
    return;
  }
  applyPublicConfig();
  await enterApp(user);
}

function showOffline() {
  $('offline-title').textContent = navigator.onLine ? 'MiTube no responde' : 'Sin conexión';
  $('offline-text').textContent = navigator.onLine
    ? 'El servidor no está disponible en este momento. Intenta de nuevo en unos minutos.'
    : 'Tu música y tus videos están en el servidor. Conéctate a internet para escucharlos.';
  showView('offline');
}

boot();
