// Reproductor: switch Audio/Video en tiempo real, cola, autoplay, modo cinema.
import { api, mediaStatus, mediaUrl } from './api.js';
import { store, toast, formatTime, plural } from './ui.js';
import { initVisuales, mostrarVisual, temaVisual } from './visuales/index.js';

const MAX_SKIPPED = 25; // más ausentes seguidos: falla el almacenamiento, no los temas

const el = (id) => document.getElementById(id);

const state = {
  queue: [],          // la cola: temas visibles de la biblioteca o una lista de reproducción
  source: null,       // id de la lista que originó la cola; null = biblioteca
  shuffled: false,
  index: -1,          // posición actual en la cola
  current: null,      // tema en reproducción (independiente de la cola filtrada)
  mode: 'video',      // 'video' | 'audio'
  playCounted: false,
  switching: false,
  lastToggle: 0,
  fallbackFrom: null, // modo elegido por el usuario mientras suena la otra modalidad
  skipped: 0,         // temas omitidos seguidos por falta de archivo
};

let media, coverPane, coverImg, emptyPane;

export function currentTrack() {
  return state.current;
}

export function getQueue() {
  return state.queue;
}

// Navegar por la biblioteca actualiza la cola, salvo que suene una lista de reproducción
export function setLibraryQueue(tracks) {
  if (state.source === null) setQueue(tracks);
}

export function playQueue(tracks, i, source = null, isShuffled = false) {
  state.source = source;
  state.shuffled = isShuffled;
  state.queue = tracks;
  playIndex(i);
}

// La lista que está sonando cambió (orden, altas o bajas)
export function syncQueue(source, tracks) {
  if (state.source !== source) return;
  const at = state.index;
  const wasQueued = state.queue[at]?.id === state.current?.id;
  if (state.shuffled) {
    const left = new Map(tracks.map((t) => [t.id, t]));
    const kept = state.queue.filter((t) => left.delete(t.id));
    setQueue([...kept, ...left.values()]);
  } else setQueue(tracks);
  // Si se quitó el tema actual, "siguiente" continúa donde iba
  if (state.index < 0) state.index = Math.max(-1, Math.min(wasQueued ? at - 1 : at, tracks.length - 1));
}

function setQueue(tracks) {
  state.queue = tracks;
  // Mantener el índice apuntando al tema actual si sigue en la lista;
  // si el filtro lo excluye, index=-1 y el autoplay continuará desde el inicio de la nueva cola.
  state.index = state.current ? tracks.findIndex((t) => t.id === state.current.id) : -1;
}

export function initPlayer({ onTrackChange }) {
  media = el('media-el');
  coverPane = el('cover-pane');
  coverImg = el('cover-img');
  emptyPane = el('player-empty');
  state.onTrackChange = onTrackChange;

  // Volumen con memoria
  const vol = el('volume');
  const savedVol = Number(store.get('mitube_vol') || 80);
  vol.value = Number.isFinite(savedVol) ? savedVol : 80;
  media.volume = vol.value / 100;
  paintRange(vol);
  vol.addEventListener('input', () => {
    media.volume = vol.value / 100;
    paintRange(vol);
    store.set('mitube_vol', vol.value);
  });

  // Seek
  const seek = el('seek');
  let seeking = false;
  seek.addEventListener('input', () => {
    seeking = true;
    paintRange(seek);
    el('time-cur').textContent = formatTime((seek.value / 1000) * (media.duration || 0));
  });
  seek.addEventListener('change', () => {
    if (media.duration) media.currentTime = (seek.value / 1000) * media.duration;
    seeking = false;
  });
  media.addEventListener('timeupdate', () => {
    if (!seeking && media.duration) {
      seek.value = Math.round((media.currentTime / media.duration) * 1000);
      paintRange(seek);
      el('time-cur').textContent = formatTime(media.currentTime);
    }
    maybeCountPlay();
  });
  media.addEventListener('loadedmetadata', () => {
    el('time-dur').textContent = formatTime(media.duration);
  });
  media.addEventListener('play', () => paintPlayState(true));
  media.addEventListener('pause', () => paintPlayState(false));
  media.addEventListener('ended', () => next());
  media.addEventListener('error', () => { if (!state.switching) onLoadError(); });
  coverImg.addEventListener('error', () => {
    if (!coverImg.src.startsWith('data:')) coverImg.src = fallbackCover();
  });

  el('btn-play').addEventListener('click', togglePlay);
  // Un clic o un toque en la ventana (video o carátula) pausa y reanuda
  el('player-shell').addEventListener('click', () => {
    if (!state.current) return;
    togglePlay();
    flash(!media.paused);
  });
  initVisuales({ mediaEl: media, coverImg, layer: el('visuales'), select: el('visual-select') });
  initMediaSession();
  el('btn-next').addEventListener('click', next);
  el('btn-prev').addEventListener('click', prev);
  el('av-toggle').addEventListener('click', toggleMode);
  el('btn-cinema').addEventListener('click', toggleCinema);
  el('btn-fullscreen').addEventListener('click', toggleFullscreen);
  document.addEventListener('fullscreenchange', onFullscreenChange);

  // Atajos de teclado (ignorando campos de texto)
  document.addEventListener('keydown', (e) => {
    const tag = document.activeElement && document.activeElement.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || document.querySelector('dialog[open]')) return;
    if (!document.getElementById('app-view') || document.getElementById('app-view').classList.contains('hidden')) return;
    if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
    else if (e.code === 'ArrowRight') media.currentTime = Math.min((media.currentTime || 0) + 5, media.duration || 0);
    else if (e.code === 'ArrowLeft') media.currentTime = Math.max((media.currentTime || 0) - 5, 0);
  });

  // Modo cinema recordado
  if (store.get('mitube_cinema') === '1') el('layout').classList.add('cinema');
}

function paintRange(input) {
  const pct = ((input.value - input.min) / (input.max - input.min)) * 100;
  input.style.setProperty('--fill', `${pct}%`);
}

function paintPlayState(playing) {
  el('ic-play').classList.toggle('hidden', playing);
  el('ic-pause').classList.toggle('hidden', !playing);
}

function togglePlay() {
  if (!state.current) return;
  if (media.error) loadRendition(state.current, state.mode, 0, true); // falló la carga: otro intento
  else if (media.paused) media.play().catch(() => { /* interacción requerida */ });
  else media.pause();
}

function flash(playing) {
  el('flash-play').classList.toggle('hidden', !playing);
  el('flash-pause').classList.toggle('hidden', playing);
  const f = el('play-flash');
  f.classList.remove('on');
  void f.offsetWidth; // reinicia la animación si se toca varias veces
  f.classList.add('on');
}

// ---------- Pantalla bloqueada, audífonos y teclas multimedia ----------

function initMediaSession() {
  if (!('mediaSession' in navigator)) return;
  const actions = {
    play: () => { if (media.paused) togglePlay(); },
    pause: () => media.pause(),
    previoustrack: prev,
    nexttrack: next,
    seekto: (d) => { if (media.duration) media.currentTime = Math.min(d.seekTime, media.duration); },
  };
  for (const [name, fn] of Object.entries(actions)) {
    try { navigator.mediaSession.setActionHandler(name, fn); } catch { /* acción no admitida aquí */ }
  }
  for (const e of ['loadedmetadata', 'play', 'pause', 'seeked', 'ratechange']) media.addEventListener(e, paintPosition);
}

function paintPosition() {
  if (!('mediaSession' in navigator)) return;
  navigator.mediaSession.playbackState = media.paused ? 'paused' : 'playing';
  if (!Number.isFinite(media.duration) || !media.duration) return;
  try {
    navigator.mediaSession.setPositionState({
      duration: media.duration, playbackRate: media.playbackRate, position: Math.min(media.currentTime, media.duration),
    });
  } catch { /* opcional */ }
}

function paintMediaSession(t) {
  if (!('mediaSession' in navigator)) return;
  const icon = document.querySelector('link[rel="apple-touch-icon"]').href;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: t.title, artist: t.artist, album: t.album || '',
    artwork: [{ src: t.has_cover ? new URL(mediaUrl.cover(t.id), location.href).href : icon }],
  });
}

function toggleCinema() {
  const on = el('layout').classList.toggle('cinema');
  store.set('mitube_cinema', on ? '1' : '0');
}

// ---------- Pantalla completa (sin afectar el modo cinema) ----------

async function toggleFullscreen() {
  try {
    if (!document.fullscreenElement) {
      await (el('player-shell').requestFullscreen?.() ?? document.body.requestFullscreen());
    } else {
      await document.exitFullscreen();
    }
  } catch { /* soporte opcional: no es crítico */ }
}

function onFullscreenChange() {
  const on = !!document.fullscreenElement;
  el('btn-fullscreen').classList.toggle('active', on);
  el('layout').classList.toggle('fullscreen', on);
}

// ---------- Núcleo: carga y switch Audio/Video ----------

export function playIndex(i, { autoplay = true, step = 1 } = {}) {
  if (i < 0 || i >= state.queue.length) return;
  state.index = i;
  state.playCounted = false;
  state.step = step;
  state.triedOther = false;
  state.autoplay = autoplay;
  if (state.fallbackFrom) state.mode = state.fallbackFrom;
  state.fallbackFrom = null;
  const t = state.queue[i];
  state.current = t;
  emptyPane.classList.add('hidden');

  // Si el tema no tiene video, forzar modo audio
  const toggle = el('av-toggle');
  if (!t.has_video) {
    state.mode = 'audio';
    toggle.setAttribute('disabled', '');
    toggle.setAttribute('aria-checked', 'false');
  } else {
    toggle.removeAttribute('disabled');
    toggle.setAttribute('aria-checked', state.mode === 'video' ? 'true' : 'false');
  }

  temaVisual(t);
  loadRendition(t, state.mode, 0, autoplay);
  paintTrackInfo(t);
  paintMediaSession(t);
  if (state.onTrackChange) state.onTrackChange(t);
}

// Falta un archivo: probar la otra modalidad del tema y, si tampoco está, seguir con el
// siguiente. Ante una falla del servidor o de la red no se avanza: fallarían todos.
async function onLoadError() {
  const t = state.current;
  const src = media.src;
  if (!t) return;
  const status = await mediaStatus(src);
  if (state.current !== t || media.src !== src) return; // el usuario ya eligió otra cosa
  if (status !== 404 && !(status >= 200 && status < 300)) {
    toast(status === 401 ? 'Tu sesión terminó. Vuelve a iniciar sesión.'
      : 'El servidor no responde; no se pudo reproducir el tema.', true);
    media.pause();
    return;
  }
  if (t.has_video && !state.triedOther) {
    state.triedOther = true;
    state.fallbackFrom = state.mode;
    state.mode = state.mode === 'video' ? 'audio' : 'video';
    el('av-toggle').setAttribute('aria-checked', state.mode === 'video' ? 'true' : 'false');
    loadRendition(t, state.mode, 0, state.autoplay);
    return;
  }
  const back = state.step < 0 && state.index > 0;
  const i = state.index + (back ? -1 : 1);
  state.skipped += 1;
  if (state.skipped >= MAX_SKIPPED) {
    state.skipped = 0;
    toast('Faltan demasiados archivos seguidos; revisa el almacenamiento.', true);
    media.pause();
    return;
  }
  const more = i < state.queue.length;
  toast(`“${t.title}” no está disponible${more ? '; se omite.' : '.'}`, true);
  if (more) playIndex(i, { step: back ? -1 : 1, autoplay: state.autoplay });
  else media.pause();
}

function loadRendition(track, mode, startAt, autoplay) {
  const kind = mode === 'video' && track.has_video ? 'video' : 'audio';
  media.src = mediaUrl.stream(track.id, kind);
  media.load();
  if (state.onMeta) media.removeEventListener('loadedmetadata', state.onMeta); // de una carga fallida
  const onMeta = state.onMeta = () => {
    media.removeEventListener('loadedmetadata', onMeta);
    state.skipped = 0;
    if (startAt > 0) restorePosition(startAt);
  };
  media.addEventListener('loadedmetadata', onMeta);
  // Sin esperar a los metadatos: con la pantalla bloqueada el teléfono suspende la página
  // entre un tema y otro si no queda una reproducción pendiente
  if (autoplay) media.play().catch(() => { /* autoplay bloqueado hasta interacción */ });
  setPane(kind === 'video' ? 'video' : 'audio', track);
}

// Chequeo redundante de sincronía: reintenta el seek una vez si el desvío supera 0.5 s
function restorePosition(target) {
  media.currentTime = target;
  const verify = () => {
    media.removeEventListener('seeked', verify);
    const drift = Math.abs(media.currentTime - target);
    if (drift > 0.5) {
      console.warn(`[MiTube] Desvío de sincronía ${drift.toFixed(2)}s; reintentando seek.`);
      media.currentTime = target;
    }
  };
  media.addEventListener('seeked', verify);
}

function setPane(mode, track) {
  const showCover = mode === 'audio';
  el('player-shell').classList.toggle('with-cover', showCover);
  if (showCover) {
    coverImg.src = track.has_cover ? mediaUrl.cover(track.id) : fallbackCover();
    coverPane.classList.remove('hidden');
  } else {
    coverPane.classList.add('hidden');
  }
  mostrarVisual(showCover);
}

function fallbackCover() {
  return 'data:image/svg+xml,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300"><rect width="300" height="300" rx="16" fill="#1b1b22"/><path d="M120 90v120l90-60z" fill="#ff3d6e"/></svg>`);
}

function toggleMode() {
  const t = currentTrack();
  if (!t || !t.has_video) return;
  // Debounce: evita conmutaciones repetidas demasiado rápidas
  const now = Date.now();
  if (now - state.lastToggle < 300 || state.switching) return;
  state.lastToggle = now;
  state.fallbackFrom = null;
  state.switching = true;

  const prevMode = state.mode;
  const newMode = prevMode === 'video' ? 'audio' : 'video';
  const pos = media.currentTime || 0;
  const wasPlaying = !media.paused && !media.ended;
  const rate = media.playbackRate;

  el('av-toggle').setAttribute('aria-checked', newMode === 'video' ? 'true' : 'false');
  state.mode = newMode;

  const kind = newMode === 'video' ? 'video' : 'audio';
  const onMeta = () => {
    media.removeEventListener('loadedmetadata', onMeta);
    media.removeEventListener('error', onErr);
    restorePosition(pos);
    media.playbackRate = rate;
    if (wasPlaying) media.play().catch(() => { /* requiere interacción */ });
    state.switching = false;
  };
  const onErr = () => {
    media.removeEventListener('loadedmetadata', onMeta);
    media.removeEventListener('error', onErr);
    // Revertir al modo anterior sin detener la experiencia
    toast('No se pudo cambiar de modo; se restauró el anterior.', true);
    state.mode = prevMode;
    el('av-toggle').setAttribute('aria-checked', prevMode === 'video' ? 'true' : 'false');
    media.src = mediaUrl.stream(t.id, prevMode === 'video' ? 'video' : 'audio');
    media.load();
    const back = state.onMeta = () => {
      media.removeEventListener('loadedmetadata', back);
      restorePosition(pos);
      if (wasPlaying) media.play().catch(() => { /* requiere interacción */ });
    };
    media.addEventListener('loadedmetadata', back);
    state.switching = false; // si tampoco carga el anterior, lo resuelve onLoadError
    setPane(prevMode, t);
  };
  media.addEventListener('loadedmetadata', onMeta);
  media.addEventListener('error', onErr);
  media.src = mediaUrl.stream(t.id, kind);
  media.load();
  setPane(newMode, t);
}

function next() {
  if (!state.queue.length) return;
  const i = state.index + 1;
  if (i < state.queue.length) playIndex(i);
  else paintPlayState(false); // fin de la cola
}

function prev() {
  if (!state.queue.length) return;
  if (media.currentTime > 3) { media.currentTime = 0; return; }
  playIndex(Math.max(0, state.index - 1), { step: -1 });
}

function maybeCountPlay() {
  const t = currentTrack();
  if (!t || state.playCounted || !media.duration) return;
  const threshold = Math.min(10, media.duration * 0.25);
  if (media.currentTime >= threshold) {
    state.playCounted = true;
    api.registerPlay(t.id)
      .then(() => { t.play_count += 1; paintTrackInfo(t); })
      .catch(() => { /* silencioso: no es crítico */ });
  }
}

function paintTrackInfo(t) {
  document.getElementById('track-info').classList.remove('hidden');
  document.getElementById('ti-title').textContent = t.title;
  document.getElementById('ti-artist').textContent = t.artist;
  document.getElementById('ti-album').textContent = t.album || '';
  document.getElementById('ti-year').textContent = t.year ? String(t.year) : '';
  document.getElementById('ti-genre').textContent = t.genre || '';
  document.getElementById('ti-plays').textContent = plural(t.play_count, 'reproducción', 'reproducciones');
}
