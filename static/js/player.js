// Reproductor: switch Audio/Video en tiempo real, cola, autoplay, modo cinema.
//
// Hay dos elementos: <video> para lo que se ve y <audio> para todo lo demás. Los navegadores
// móviles pausan el <video> al apagar la pantalla o cambiar de app; ahí el sonido pasa al
// <audio> en el mismo segundo y al volver regresa al video. Nada de esto depende de
// temporizadores ni de cuadros de animación, que se congelan con la página oculta.
//
// En Android hay un segundo <audio> que se turna con el primero cuando la página está oculta.
// Chrome quita los controles de la pantalla bloqueada si pasa medio segundo sin ningún
// reproductor en la sesión: el tema anterior no se suelta hasta que suena el siguiente, que
// ya tiene cargado el inicio.
//
// Con Google Cast manda `remoto` (cast.js), que se comporta como un elemento más.
import { api, fondoListo, mediaStatus, mediaUrl } from './api.js';
import { avisarActividad, initPantalla } from './pantalla.js';
import { airplay, conectado, dejarTelevisor, enTelevisor, initTelevisor, remoto } from './televisor.js';
import { esIOS, store, toast, formatTime, plural } from './ui.js';
import { initVisuales, mostrarVisual, temaVisual } from './visuales/index.js';

const MAX_SKIPPED = 25; // más ausentes seguidos: falla el almacenamiento, no los temas

const MAX_SALTOS_TV = 3; // seguidos: el que falla es el televisor o la red
const RECIENTE = 1200;  // ms: a veces el navegador pausa el video justo antes de ocultar la página
const ESPERA_CAMBIO = 5000;
const ANTICIPO = 30;     // segundos antes del final en que se carga el tema siguiente
const SIN_IMAGEN = 3;    // segundos de video sin mostrar un solo cuadro

const esMovil = esIOS || /Android/.test(navigator.userAgent) || matchMedia('(hover: none) and (pointer: coarse)').matches;

const el = (id) => document.getElementById(id);

const state = {
  queue: [],          // la cola: temas visibles de la biblioteca o una lista de reproducción
  source: null,       // id de la lista que originó la cola; null = biblioteca
  shuffled: false,
  index: -1,          // posición actual en la cola
  current: null,      // tema en reproducción (independiente de la cola filtrada)
  mode: 'video',      // 'video' | 'audio'
  playCounted: false,
  quiere: false,      // el usuario quiere que suene; una pausa del navegador no lo cambia
  fondo: false,       // en modo video, pero suena el <audio> porque la página está oculta
  traspaso: null,     // cambio en curso de un elemento al otro
  pausaAjena: 0,      // cuándo pausó el video algo que no fue el usuario
  salioDePip: 0,
  pistaFondo: null,   // { id, url } lista para la pantalla apagada
  ultimo: 0,          // último instante visto, para notar la vuelta al inicio
  lastToggle: 0,
  avisoFormato: false,
  fallbackFrom: null, // modo elegido por el usuario mientras suena la otra modalidad
  cuadros: null,      // vigilancia de que el video sí muestre su imagen
  skipped: 0,         // temas omitidos seguidos por falta de archivo
};

let video, audio;
let reserva;          // el <audio> que no está en turno (solo Android)
let media;            // el elemento que manda: uno de los anteriores o el televisor
let coverPane, coverImg, emptyPane;
let pintarVolumen;

export function currentTrack() {
  return state.current;
}

export function suena() {
  return state.quiere;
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
  media = video = el('media-el');
  audio = el('audio-el');
  reserva = el('audio-2');
  coverPane = el('cover-pane');
  coverImg = el('cover-img');
  emptyPane = el('player-empty');
  state.onTrackChange = onTrackChange;

  // Volumen con memoria
  const vol = el('volume');
  const guardado = () => {
    const v = Number(store.get('mitube_vol') || 80);
    return Number.isFinite(v) ? v : 80;
  };
  vol.value = guardado();
  const ponerVolumen = () => { video.volume = audio.volume = reserva.volume = vol.value / 100; };
  ponerVolumen();
  paintRange(vol);
  vol.addEventListener('input', () => {
    if (media === remoto) { remoto.volume = vol.value / 100; paintRange(vol); return; } // el del televisor
    ponerVolumen();
    paintRange(vol);
    store.set('mitube_vol', vol.value);
  });

  pintarVolumen = () => {
    vol.value = media === remoto ? Math.round(remoto.volume * 100) : guardado();
    paintRange(vol);
  };
  oir('volumechange', () => { if (media === remoto) pintarVolumen(); });

  // Seek
  const seek = el('seek');
  let seeking = false;
  seek.addEventListener('input', () => {
    seeking = true;
    paintRange(seek);
    el('time-cur').textContent = formatTime((seek.value / 1000) * (media.duration || 0));
  });
  seek.addEventListener('change', () => {
    if (media.duration) irA((seek.value / 1000) * media.duration);
    seeking = false;
  });
  oir('timeupdate', () => {
    if (!seeking && media.duration) {
      seek.value = Math.round((media.currentTime / media.duration) * 1000);
      paintRange(seek);
      el('time-cur').textContent = formatTime(media.currentTime);
    }
    maybeCountPlay();
    enlazarSiguiente();
    soltarAnterior();
    cargarSiguiente();
    if (media === video) revisarImagen();
  });
  oir('loadedmetadata', () => { state.skipped = 0; paintDuration(); });
  oir('play', () => { state.quiere = true; paintPlayState(true); });
  oir('playing', () => { initActions(); prepararFondo(); vigilarImagen(); });
  oir('pause', onPause);
  oir('ended', () => next());
  oir('error', () => { if (!airplay.preparando()) onLoadError(); }); // aún con la dirección anterior
  // Hay equipos que abren el archivo pero no pueden mostrar su imagen (AV1 o VP9 en algunos iPhone)
  oir('loadeddata', () => { if (media === video && !video.videoWidth && !airplay.activo()) sinImagen(); });
  video.addEventListener('leavepictureinpicture', () => { state.salioDePip = Date.now(); });
  document.addEventListener('visibilitychange', onVisibility);
  // iPhone solo deja reproducir después sin un toque a los elementos cargados durante uno
  for (const e of ['click', 'keydown']) {
    document.addEventListener(e, () => { for (const m of [video, audio]) if (!m.src) m.load(); }, { capture: true, once: true });
  }
  coverImg.addEventListener('error', () => {
    if (!coverImg.src.startsWith('data:')) coverImg.src = fallbackCover();
  });

  el('btn-play').addEventListener('click', togglePlay);
  // Un clic o un toque en la ventana (video o carátula) pausa y reanuda
  initPantalla({
    alTocar: () => {
      if (!state.current) return;
      togglePlay();
      flash(state.quiere);
    },
    enPausa: () => !state.quiere,
  });
  initVisuales({ mediaEl: () => audio, elementos: [audio, reserva], coverImg, layer: el('visuales'), select: el('visual-select') });
  initMediaSession();
  initTelevisor({
    video, audio,
    elemento: () => media,
    cola: () => ({ cola: colaTv(), modo: state.mode }),
    resumen: () => ({ cola: state.queue, index: state.index, source: state.source, shuffled: state.shuffled, modo: state.mode }),
    recargar: (segundo) => { if (state.current) loadRendition(state.current, state.mode, state.quiere, segundo); },
    conectado: alConectar, cargado: alCargarTv, avance: avanzoTv, terminado: volverDeTv, fallo: falloTv, retomar: retomarTv,
  });
  el('btn-next').addEventListener('click', next);
  el('btn-prev').addEventListener('click', prev);
  el('av-toggle').addEventListener('click', toggleMode);
  el('btn-cinema').addEventListener('click', toggleCinema);

  // Atajos de teclado: los campos de texto y las listas usan sus propias teclas
  let conTab = false; // los botones responden a la barra espaciadora solo si se llegó a ellos con Tab
  document.addEventListener('pointerdown', () => { conTab = false; }, true);
  document.addEventListener('keydown', (e) => {
    if (e.code === 'Tab') conTab = true;
    if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]') || el('app-view').classList.contains('hidden')) return;
    const foco = document.activeElement;
    const tag = foco?.tagName;
    if (tag === 'SELECT' || tag === 'TEXTAREA' || (tag === 'INPUT' && foco.type !== 'range')) return;
    const lado = { ArrowRight: 5, ArrowLeft: -5 }[e.code];
    if (e.code === 'Space') {
      if (conTab && (tag === 'BUTTON' || tag === 'A')) return;
      e.preventDefault();
      if (!e.repeat) togglePlay();
    } else if (lado && foco !== vol) {
      e.preventDefault();
      irA(Math.max(0, Math.min((media.currentTime || 0) + lado, media.duration || 0)));
    }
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
  avisarActividad(); // en pantalla completa los controles se quedan mientras está en pausa
}

function paintDuration() {
  el('time-dur').textContent = formatTime(media.duration);
}

// Eventos del elemento que manda; los del otro (al prepararse o al ceder el turno) no cuentan
function oir(evento, fn) {
  for (const m of [video, audio, reserva, remoto]) m.addEventListener(evento, (e) => { if (m === media) fn(e); });
}

function irA(segundo) {
  state.ultimo = segundo;
  media.currentTime = segundo;
}

function togglePlay() {
  if (state.quiere) pausar();
  else reproducir();
}

function reproducir() {
  const t = state.current;
  if (!t) return;
  state.quiere = true;
  if (media.error) { loadRendition(t, state.mode, true, media === remoto ? media.currentTime : 0); return; } // falló la carga: otro intento
  if (airplay.preparando()) { paintPlayState(true); return; } // sonará al estar listo
  if (media === video && seOcultara()) { aFondo(); return; }       // se reanudó desde la pantalla bloqueada
  arrancar(media);
}

function pausar() {
  state.quiere = false;
  media.pause();
  paintPlayState(false);
}

function arrancar(m) {
  // Sin declararlo, el iPhone puede cerrar el audio de la app instalada entre un tema y otro
  try { if (navigator.audioSession) navigator.audioSession.type = 'playback'; } catch { /* opcional */ }
  m.play().catch((err) => {
    // AbortError: otra carga tomó su lugar. NotAllowedError: hace falta un toque
    if (m !== media || err.name !== 'NotAllowedError') return;
    state.quiere = false;
    paintPlayState(false);
  });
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
  initActions();
  for (const e of ['loadedmetadata', 'play', 'pause', 'seeked', 'ratechange']) oir(e, paintPosition);
}

// Se repite cada vez que algo empieza a sonar: el iPhone las olvida al cambiar de elemento
function initActions() {
  if (!('mediaSession' in navigator)) return;
  const actions = {
    play: reproducir,
    pause: pausar,
    previoustrack: prev,
    nexttrack: next,
    seekto: (d) => { if (media.duration) irA(Math.min(d.seekTime, media.duration)); },
    // Con estas dos, el iPhone cambia los botones de tema por saltos de segundos
    seekbackward: null,
    seekforward: null,
  };
  for (const [name, fn] of Object.entries(actions)) {
    try { navigator.mediaSession.setActionHandler(name, fn); } catch { /* acción no admitida aquí */ }
  }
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

// ---------- Pantalla apagada u otra app ----------

// En ventana flotante o en la televisión el video sigue: no hay nada que relevar
const videoFuera = () => document.pictureInPictureElement === video || video.webkitPresentationMode === 'picture-in-picture'
  || video.webkitCurrentPlaybackTargetIsWireless || video.remote?.state === 'connected';

const seOcultara = () => document.hidden && esMovil && !videoFuera();

function onPause() {
  if (airplay.preparando()) return; // se calló el tema anterior mientras llega el siguiente
  // Al terminar el tema también hay un evento de pausa, justo antes de "ended"
  if (!state.quiere || media.ended) { paintPlayState(false); return; }
  const cerroPip = Date.now() - state.salioDePip < RECIENTE;
  if (media === video && document.hidden && !videoFuera() && !cerroPip) { aFondo(); return; } // la hizo el navegador
  // Una llamada, los audífonos u otra app: se respeta. Si es la antesala de ocultarse, lo dirá onVisibility
  state.quiere = false;
  state.pausaAjena = media === video && !cerroPip ? Date.now() : 0;
  paintPlayState(false);
}

function onVisibility() {
  audio.loop = false;
  if (!document.hidden) { alFrente(); return; }
  if (esMovil && Date.now() - state.pausaAjena < RECIENTE) state.quiere = true;
  state.pausaAjena = 0;
  if (state.traspaso && media === audio && state.mode === 'video') { // iba hacia el video: ya no
    cancelarTraspaso();
    state.fondo = true;
  }
  if (media === video && state.quiere && seOcultara()) aFondo();
  enlazarSiguiente();
}

// El sonido pasa del video al <audio> sin esperar nada: ocultas, las páginas solo siguen vivas si suenan
function aFondo() {
  const t = state.current;
  const segundo = video.ended ? 0 : video.currentTime || 0;
  cancelarTraspaso();
  state.fondo = state.mode === 'video';
  media = audio;
  const lista = state.pistaFondo?.id === t.id ? state.pistaFondo.url : mediaUrl.stream(t.id, 'audio');
  cargar(audio, lista, segundo);
  audio.playbackRate = video.playbackRate;
  arrancar(audio);  // antes de pausar el video: el iPhone no debe quedarse sin nada sonando
  video.pause();
}

function alFrente() {
  if (!state.fondo) return;
  const t = state.current;
  traspasar(video, mediaUrl.stream(t.id, 'video'), {
    listo: () => { state.fondo = false; setPane('video', t); },
    // Sin video se sigue escuchando
    fallo: () => {
      state.fondo = false;
      state.fallbackFrom = 'video';
      state.mode = 'audio';
      paintToggle();
      setPane('audio', t);
      toast('No se pudo volver al video; continúa el audio.', true);
    },
  });
}

// En el teléfono, deja listo el inicio de la pista que sonará con la pantalla apagada
async function prepararFondo() {
  const t = state.current;
  if (!esMovil || media !== video || state.pistaFondo?.id === t.id) return;
  const pista = state.pistaFondo = { id: t.id, url: mediaUrl.stream(t.id, 'audio') };
  // Un audio que no salió del video puede durar otra cosa: se usa la pista del propio video.
  // Mientras no esté lista, el relevo sería el audio del tema en el mismo segundo
  if (!t.audio_extracted) {
    const url = mediaUrl.stream(t.id, 'fondo');
    if (!await fondoListo(url, () => state.pistaFondo === pista)) return;
    pista.url = url;
  }
  if (state.pistaFondo !== pista || media !== video || state.traspaso) return;
  cargar(audio, pista.url);
}

// iPhone, app instalada: si un tema termina con la pantalla bloqueada, el sistema cierra el
// audio y el siguiente no suena (WebKit 261858). Se evita que termine: queda en repetición y
// se cambia de tema una fracción de segundo antes del final, o al notar que volvió al inicio.
function enlazarSiguiente() {
  const antes = state.ultimo;
  const ahora = state.ultimo = media.currentTime;
  if (!esIOS || media !== audio) return;
  audio.loop = document.hidden && state.quiere && state.index + 1 < state.queue.length;
  if (!audio.loop || !(audio.duration > 2)) return;
  if (audio.duration - ahora < 0.35 || (ahora < 1.5 && antes > audio.duration - 1.5)) next();
}

// ---------- Android: el tema siguiente, listo antes de que termine el actual ----------

const usaReserva = () => media === audio && esMovil && !esIOS && document.hidden;

function cargarSiguiente() {
  if (!usaReserva() || !(audio.duration - audio.currentTime < ANTICIPO)) return;
  const t = state.queue[state.index + 1];
  if (!t) return;
  const url = new URL(mediaUrl.stream(t.id, 'audio'), location.href).href;
  if (reserva.src !== url) cargar(reserva, url);
}

// El tema que sale conserva su lugar en la sesión hasta que suene el que entra
function turnar() {
  if (!usaReserva() || !audio.readyState || !audio.played.length) return; // el actual aún no contaba: el anterior sigue de guardia
  audio.pause();
  [audio, reserva] = [reserva, audio];
}

function soltarAnterior() {
  if (media !== audio || !audio.played.length) return; // el que entra todavía no suena
  if (!reserva.src || !reserva.played.length) return;  // sin sonar aún: es el siguiente
  reserva.removeAttribute('src');
  reserva.load();
}

// ---------- Video sin imagen ----------

// Un iPhone sin decodificador para AV1 o VP9 puede reproducir el sonido y dejar la imagen en
// negro sin dar ningún error: se comprueba que se haya mostrado al menos un cuadro.
function vigilarImagen() {
  if (media !== video || !video.requestVideoFrameCallback || state.cuadros?.src === video.src) return;
  const vigilia = state.cuadros = { src: video.src, visto: false, desde: video.currentTime };
  video.requestVideoFrameCallback(() => { vigilia.visto = true; });
}

function revisarImagen() {
  const v = state.cuadros;
  if (!v || v.visto || v.src !== video.src) return;
  // Oculto o recién adelantado no hay cuadros que contar
  if (document.hidden || video.seeking || videoFuera() || video.currentTime < v.desde) { v.desde = video.currentTime; return; }
  if (video.currentTime - v.desde > SIN_IMAGEN) sinImagen();
}

// El tema sigue en el mismo segundo, solo con su audio
function sinImagen() {
  const t = state.current;
  if (!t || state.traspaso) return;
  state.triedOther = true;
  state.fallbackFrom = 'video';
  state.mode = 'audio';
  paintToggle();
  setPane('audio', t);
  avisarFormato();
  traspasar(audio, mediaUrl.stream(t.id, 'audio'), {
    listo: () => {},
    fallo: () => toast('Tampoco se pudo reproducir el audio de este tema.', true),
  });
}

function avisarFormato() {
  if (state.avisoFormato) return; // una vez por visita, o cada vez que se pida el video
  state.avisoFormato = true;
  toast('Este dispositivo no puede mostrar la imagen de este video; se escucha solo el audio.');
}

// ---------- Relevo entre los dos elementos ----------

// Carga (si hace falta) y se coloca en un segundo del tema
function cargar(m, url, segundo = 0) {
  m.colocar?.abort();
  if (m.src !== new URL(url, location.href).href || m.error || !m.networkState) {
    m.src = url;
    m.load();
  }
  if (!segundo && !m.currentTime) return; // un salto, aunque sea al mismo punto, vuelve a pedir datos
  if (m.readyState >= 1) { m.currentTime = segundo; return; }
  m.colocar = new AbortController();
  m.addEventListener('loadedmetadata', () => {
    m.currentTime = Math.min(segundo, Math.max(0, (m.duration || segundo) - 0.5));
  }, { once: true, signal: m.colocar.signal });
}

function cancelarTraspaso() {
  state.traspaso?.abort();
  state.traspaso = null;
}

// Prepara `destino` en silencio mientras el otro sigue sonando y luego cambia: sin huecos y
// sin que suenen los dos
function traspasar(destino, url, { listo, fallo }) {
  cancelarTraspaso();
  const origen = media;
  const control = state.traspaso = new AbortController();
  const { signal } = control;
  let vueltas = 0;
  const desfase = () => Math.abs(destino.currentTime - origen.currentTime);

  const cambiar = () => {
    if (signal.aborted) return;
    cancelarTraspaso();
    if (desfase() > 0.3) destino.currentTime = origen.currentTime;
    destino.playbackRate = origen.playbackRate;
    media = destino;
    origen.pause();
    listo();
    paintDuration();
    if (!state.quiere) { paintPlayState(false); return; }
    destino.play().catch((err) => {
      if (media !== destino || err.name !== 'NotAllowedError' || destino !== video) return;
      media = origen; // sin permiso para el video: que no se corte la música
      state.fondo = true;
      setPane('audio', state.current);
      arrancar(origen);
    });
  };
  const revisar = () => {
    // Lo que tardó en colocarse, el otro lo avanzó: se afina
    if (!origen.paused && desfase() > 0.3 && (vueltas += 1) < 4) destino.currentTime = origen.currentTime + 0.1;
    else cambiar();
  };
  destino.addEventListener('error', () => { cancelarTraspaso(); fallo(); }, { signal });
  destino.addEventListener('seeked', revisar, { signal });
  cargar(destino, url, origen.currentTime || 0.001);
  // Hay navegadores que no completan un salto en pausa hasta que se reproduce
  setTimeout(() => { if (destino.readyState >= 1) cambiar(); }, ESPERA_CAMBIO);
}

// ---------- Televisor ----------

// El tema actual aunque el filtro lo haya sacado de la cola, y lo que sigue
const colaTv = () => (state.current ? [state.current, ...state.queue.slice(state.index + 1)] : []);

// Aquí se calla y manda el televisor
function mandarTv() {
  if (media === remoto) return;
  cancelarTraspaso();
  media = remoto;
  state.fondo = false;
  state.pistaFondo = null;
  audio.loop = false;
  for (const m of [video, audio, reserva]) m.pause();
  pintarVolumen();
}

// Lo que sonaba aquí sigue hasta que el televisor lo tenga listo
function alConectar() {
  if (!state.current) return;
  if (media === remoto) { loadRendition(state.current, state.mode, state.quiere, remoto.currentTime); return; }
  remoto.abrir(colaTv(), state.mode, {
    segundo: () => (media.ended ? 0 : media.currentTime), sonar: () => state.quiere, inicio: media.currentTime || 0,
  });
}

function alCargarTv() {
  state.skipped = 0;
  mandarTv();
  setPane('audio', state.current);
  paintPlayState(state.quiere);
  paintDuration();
}

// El televisor pasó por su cuenta a otro tema. `previsto` es el que tenía en su cola (null
// si retrocedió): si la de aquí cambió desde entonces, se carga el que sigue ahora
function avanzoTv(id, previsto) {
  const siguiente = state.queue[state.index + 1]?.id;
  let i = state.queue.findIndex((t, j) => j > state.index && t.id === id);
  if (i < 0) i = state.queue.findIndex((t) => t.id === id);
  if (i >= 0 && (previsto === null || previsto === siguiente)) { playIndex(i, { cargado: true }); return; }
  if (siguiente === undefined) pausar();
  next();
}

function retomarTv({ cola, source, shuffled, modo }, id) {
  Object.assign(state, { source, shuffled, mode: modo, queue: cola, quiere: true });
  mandarTv();
  playIndex(cola.findIndex((t) => t.id === id), { cargado: true });
  state.playCounted = true; // se contó antes de recargar la página
}

// Se dejó de transmitir: el tema queda aquí, en pausa y en el mismo segundo
function volverDeTv(segundo) {
  if (media !== remoto) return;
  media = video;
  pintarVolumen();
  if (state.current) loadRendition(state.current, state.mode, false, segundo);
  paintPlayState(false);
}

function falloTv(err) {
  const t = state.current;
  if (media !== remoto && !airplay.activo()) { // todavía sonaba aquí
    toast(`“${t.title}” no se pudo transmitir; continúa en este dispositivo.`, true);
    dejarTelevisor();
    return;
  }
  if (err.status) {
    toast(err.status === 401 ? 'Tu sesión terminó. Vuelve a iniciar sesión.' : 'El servidor no responde; no se pudo transmitir.', true);
    pausar();
    return;
  }
  const i = state.index + 1;
  const sigue = i < state.queue.length && (state.skipped += 1) < MAX_SALTOS_TV;
  toast(`“${t.title}” no se pudo transmitir${sigue ? '; se omite.' : '.'}`, true);
  if (sigue) playIndex(i, { autoplay: state.quiere });
  else pausar();
}

// ---------- Núcleo: carga y switch Audio/Video ----------

export function playIndex(i, { autoplay = true, step = 1, cargado = false } = {}) {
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
  if (!t.has_video) state.mode = 'audio';
  el('av-toggle').toggleAttribute('disabled', !t.has_video);
  paintToggle();

  temaVisual(t);
  if (cargado) setPane('audio', t); // el televisor ya lo está reproduciendo
  else loadRendition(t, state.mode, autoplay);
  paintTrackInfo(t);
  paintMediaSession(t);
  if (state.onTrackChange) state.onTrackChange(t);
}

function paintToggle() {
  el('av-toggle').setAttribute('aria-checked', state.mode === 'video' ? 'true' : 'false');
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
    pausar();
    return;
  }
  if (t.has_video && !state.triedOther) {
    state.triedOther = true;
    if (status !== 404 && state.mode === 'video') avisarFormato();
    if (state.fondo) { // sin su audio, queda el archivo de video en el <audio>
      cargar(audio, mediaUrl.stream(t.id, 'video'), state.ultimo);
      arrancar(audio);
      return;
    }
    state.fallbackFrom = state.mode;
    state.mode = state.mode === 'video' ? 'audio' : 'video';
    paintToggle();
    loadRendition(t, state.mode, state.autoplay);
    return;
  }
  const back = state.step < 0 && state.index > 0;
  const i = state.index + (back ? -1 : 1);
  state.skipped += 1;
  if (state.skipped >= MAX_SKIPPED) {
    state.skipped = 0;
    toast('Faltan demasiados archivos seguidos; revisa el almacenamiento.', true);
    pausar();
    return;
  }
  const more = i < state.queue.length;
  toast(`“${t.title}” no está disponible${more ? '; se omite.' : '.'}`, true);
  if (more) playIndex(i, { step: back ? -1 : 1, autoplay: state.autoplay });
  else pausar();
}

function loadRendition(track, mode, autoplay, segundo = 0) {
  const kind = mode === 'video' && track.has_video ? 'video' : 'audio';
  cancelarTraspaso();
  if (conectado()) {
    mandarTv();
    state.quiere = autoplay;
    remoto.paused = !autoplay;
    paintPlayState(autoplay);
    setPane('audio', track);
    remoto.abrir(colaTv(), mode, { inicio: segundo });
    paintDuration();
    remoto.avisar('timeupdate'); // la barra, en el segundo en que va a empezar
    return;
  }
  turnar();
  // Con la página oculta el video no puede sonar: el tema empieza en el <audio> y pasa al volver
  state.fondo = kind === 'video' && seOcultara();
  const destino = kind === 'video' && !state.fondo ? video : audio;
  const otro = destino === video ? audio : video;
  media = destino;
  otro.pause();
  state.quiere = autoplay;
  state.pistaFondo = null;
  state.cuadros = null;
  state.ultimo = segundo;
  audio.loop = false;
  if (airplay.activo()) {
    setPane(destino === video ? 'video' : 'audio', track);
    if (!segundo) destino.pause();
    paintPlayState(autoplay);
    airplay.abrir(colaTv(), mode, (url) => {
      if (media !== destino) return;
      cargar(destino, url, segundo);
      if (state.quiere) arrancar(destino);
    });
    return;
  }
  cargar(destino, mediaUrl.stream(track.id, destino === video ? 'video' : 'audio'), segundo);
  // Sin esperar a los metadatos: con la pantalla bloqueada el teléfono suspende la página
  // entre un tema y otro si no queda una reproducción pendiente
  if (autoplay) arrancar(destino);
  setPane(destino === video ? 'video' : 'audio', track);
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
  mostrarVisual(showCover && media !== remoto);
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
  if (now - state.lastToggle < 300) return;
  state.lastToggle = now;
  state.fallbackFrom = null;
  state.fondo = false;
  state.avisoFormato = false;
  state.cuadros = null;

  const prevMode = state.mode;
  state.mode = prevMode === 'video' ? 'audio' : 'video';
  paintToggle();
  if (enTelevisor()) { loadRendition(t, state.mode, state.quiere, media.currentTime || 0); return; }
  const destino = state.mode === 'video' ? video : audio;
  if (media === destino) { // se arrepintió antes de que terminara el cambio
    cancelarTraspaso();
    setPane(state.mode, t);
    return;
  }
  if (media.error) { loadRendition(t, state.mode, true); return; }
  if (destino === audio) setPane('audio', t);
  traspasar(destino, mediaUrl.stream(t.id, state.mode), {
    listo: () => setPane(state.mode, t),
    fallo: () => { // el anterior no dejó de sonar
      state.mode = prevMode;
      paintToggle();
      setPane(prevMode, t);
      toast('No se pudo cambiar de modo; se restauró el anterior.', true);
    },
  });
}

function next() {
  if (!state.queue.length) return;
  const i = state.index + 1;
  if (i < state.queue.length) playIndex(i);
  else { state.quiere = false; paintPlayState(false); } // fin de la cola
}

function prev() {
  if (!state.queue.length) return;
  if (media.currentTime > 3) { irA(0); return; }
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
