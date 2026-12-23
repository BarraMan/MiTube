// Google Cast con el receptor predeterminado. Es lo único de terceros en MiTube y se descarga
// hasta que se toca el botón de transmitir. El televisor pide los archivos por su cuenta y
// guarda la cola: sigue de un tema a otro aunque el teléfono se bloquee.
//
// `remoto` imita a un <video>: mientras se transmite, el reproductor lo usa en su lugar y la
// posición, la pausa, el volumen y el conteo de reproducciones funcionan igual.
import { esperarEnlaces, pedirEnlaces } from './enlaces.js';

const SDK = 'https://www.gstatic.com/cv/js/sender/v1/cast_sender.js?loadCastFramework=1';
const RECEPTOR = 'CC1AD845';
export const COLA = 20;            // temas que se dejan en el televisor
const REVISAR_COLA = 10000;
const RELOJ = 500;

let sdk = null;             // promesa de la descarga
let sesion = null;
let medio = null;           // lo que está cargado en el televisor
let oyentes = {};           // funciones del reproductor y del botón

export const conectado = () => !!sesion;
export const nombreTv = () => sesion?.getCastDevice().friendlyName || 'el televisor';

// ---------- El televisor como si fuera un elemento más ----------

class Remoto extends EventTarget {
  paused = true;
  ended = false;
  error = null;
  playbackRate = 1;
  readyState = 4;
  id = null;                // tema que muestra el televisor
  enviados = [];            // los ids de su cola, en orden; puede repetir temas
  lugar = 0;                // en cuál va
  #segundo = 0;             // cuando no hay nada cargado o hay un salto en camino
  #saltando = false;
  #duracion = 0;
  #turno = null;            // cambia con cada carga: las respuestas de una anterior se ignoran
  #volumen = 0;
  #repetir = 'no';
  #pedido = null;           // último ajuste de la cola que falta aplicar
  #ajustando = false;

  get currentTime() { return medio && !this.#saltando ? medio.getEstimatedTime() : this.#segundo; }

  set currentTime(segundo) {
    this.#segundo = segundo;
    if (!medio) return;     // se aplicará al cargar
    const peticion = new chrome.cast.media.SeekRequest();
    peticion.currentTime = segundo;
    this.#saltando = true;
    const fin = () => { this.#saltando = false; this.avisar('seeked'); };
    medio.seek(peticion, fin, fin);
  }

  get duration() { return medio?.media?.duration || this.#duracion; }

  get volume() { return sesion?.getVolume() ?? 1; }

  // Al arrastrar la barra llegan decenas de valores por segundo: se envía el último
  set volume(v) {
    clearTimeout(this.#volumen);
    this.#volumen = setTimeout(() => sesion?.setVolume(v)?.catch(() => { /* hay equipos de volumen fijo */ }), 120);
  }

  avisar(evento) { this.dispatchEvent(new Event(evento)); }

  async play() {
    this.paused = false;
    this.avisar('play');
    if (medio) medio.play(null, () => {}, () => {});
    else if (!this.#turno) oyentes.recargar(this.#segundo); // el televisor ya lo había soltado
  }

  pause() {
    this.paused = true;
    if (medio) medio.pause(null, () => {}, () => {});
    this.avisar('pause');
  }

  // Lleva un tema al televisor, y con él los siguientes que ya estén listos. `segundo` y
  // `sonar` son funciones: mientras se prepara la copia puede cambiar cualquiera de los dos
  async abrir(cola, modo, { segundo = () => this.#segundo, sonar = () => !this.paused, inicio = 0, repetir = 'no', reintento = false } = {}) {
    const turno = this.#turno = {};
    const [tema] = cola;
    if (medio?.playerState === 'PLAYING') medio.pause(null, () => {}, () => {}); // el anterior no sigue mientras tanto
    medio = null;
    this.id = tema.id;
    this.#segundo = inicio;
    this.#duracion = tema.duration || 0;
    this.error = null;
    this.ended = this.#saltando = false;
    const vigente = () => this.#turno === turno && sesion;
    oyentes.estado('conectando');
    try {
      const temas = await esperarEnlaces(cola.slice(0, COLA), modo, vigente, (p) => oyentes.estado('preparando', p));
      if (!temas) return;
      if (temas[0].estado !== 'listo') throw Object.assign(new Error('sin copia'), { motivo: temas[0].estado });
      oyentes.estado('conectando');
      const listos = seguidos(temas, cola.slice(0, COLA));
      const peticion = new chrome.cast.media.LoadRequest(listos[0].media);
      peticion.autoplay = sonar();
      peticion.currentTime = segundo() || 0;
      peticion.queueData = new chrome.cast.media.QueueData(
        undefined, 'MiTube', undefined, repeticion(repetir), listos, 0, peticion.currentTime);
      await sesion.loadMedia(peticion);
      if (!vigente()) return;
      this.paused = !sonar();
      this.enviados = listos.map((i) => i.media.customData.id);
      this.lugar = 0;
      this.#repetir = repetir;
      this.tomar(sesion.getMediaSession());
      if (medio && this.paused === peticion.autoplay) this[this.paused ? 'pause' : 'play'](); // cambió en el camino
      oyentes.cargado(temas[0]);
    } catch (err) {
      if (!vigente()) return;
      this.#turno = null;
      if (!reintento && !err.motivo && !err.status) { // un tropiezo de la red o un enlace vencido
        this.abrir(cola, modo, { segundo, sonar, inicio, repetir, reintento: true });
        return;
      }
      this.fallar(err);
    }
  }

  fallar(err) {
    medio = null;
    this.#turno = null;
    this.error = err;
    oyentes.fallo(err);
  }

  // Sigue lo que pasa en el televisor, venga de aquí, de su control remoto o de otro teléfono
  tomar(m) {
    medio = m;
    this.#turno = null;
    if (!m) return;
    m.addUpdateListener((vivo) => { if (m === medio) this.actualizar(m, vivo); });
    this.id = m.media?.customData?.id ?? this.id;
    this.avisar('loadedmetadata');
    this.avisar('playing');
    this.actualizar(m, true);
  }

  actualizar(m, vivo) {
    const { IDLE, PAUSED, PLAYING } = chrome.cast.media.PlayerState;
    const { FINISHED, ERROR } = chrome.cast.media.IdleReason;
    if (!vivo || m.playerState === IDLE) {
      if (vivo && (m.loadingItemId != null || !m.idleReason)) return; // va al siguiente de su cola
      if (m.idleReason === ERROR) { this.fallar(new Error('el televisor no pudo reproducirlo')); return; }
      medio = null;
      if (m.idleReason === FINISHED) { this.ended = true; this.avisar('ended'); return; }
      this.paused = true;   // lo detuvieron o el televisor pasó a otra cosa
      this.avisar('pause');
      return;
    }
    if (!this.#saltando) this.#segundo = m.getEstimatedTime();
    const id = m.media?.customData?.id;
    if (id !== undefined && id !== this.id) {
      const adelante = this.enviados.indexOf(id, this.lugar + 1);
      const previsto = adelante < 0 ? null : this.enviados[this.lugar + 1];
      this.lugar = adelante < 0 ? Math.max(0, this.enviados.indexOf(id)) : adelante;
      this.id = id;
      this.paused = m.playerState === PAUSED;
      oyentes.avance(id, previsto);
      if (m !== medio) return; // el reproductor pidió otro tema
      this.avisar('loadedmetadata');
    }
    const pausado = m.playerState === PAUSED;
    if (pausado !== this.paused && (pausado || m.playerState === PLAYING)) {
      this.paused = pausado;
      this.avisar(pausado ? 'pause' : 'play');
    }
  }

  // Deja la cola y la repetición del televisor como las de aquí: quita lo que ya no sigue y
  // agrega lo que falta, conforme se termina de preparar. No interrumpe lo que suena
  async ajustar(cola, modo, repetir, yaMismo = false) {
    this.#pedido = { cola: cola.slice(0, COLA), modo, repetir, yaMismo: yaMismo || this.#pedido?.yaMismo };
    if (this.#ajustando) return;
    this.#ajustando = true;
    try {
      while (this.#pedido) {
        const pedido = this.#pedido;
        this.#pedido = null;
        await this.#ajustar(medio, pedido);
      }
    } catch { /* sin conexión o cambió el tema: en la próxima vuelta */ } finally { this.#ajustando = false; }
  }

  async #ajustar(m, { cola, modo, repetir, yaMismo }) {
    const id = this.id;
    if (!m || cola[0]?.id !== id) return;
    const vigente = () => m === medio && this.id === id;
    if (repetir !== this.#repetir) {
      await orden((bien, mal) => m.queueSetRepeatMode(repeticion(repetir), bien, mal));
      this.#repetir = repetir;
    }
    const tiene = this.enviados.slice(this.lugar);
    const distinto = tiene.findIndex((x, i) => x !== cola[i]?.id);
    const iguales = distinto < 0 ? tiene.length : distinto;
    if (iguales < tiene.length) {
      const actual = m.items?.findIndex((i) => i.itemId === m.currentItemId) ?? -1;
      const siguen = actual < 0 ? [] : m.items.slice(actual + 1);
      if (siguen.length !== tiene.length - 1) {
        // El televisor no dio su cola completa: se le envía otra vez en el mismo segundo o, si no
        // se cambió de modo, se corrige al terminar el tema (oyentes.avance)
        if (yaMismo && vigente()) oyentes.recargar(this.currentTime);
        return;
      }
      for (const item of siguen.slice(iguales - 1).reverse()) {
        await orden((bien, mal) => m.queueRemoveItem(item.itemId, bien, mal));
        if (!vigente()) return;
        this.enviados.pop();
      }
      oyentes.guardar();
    }
    if (iguales >= cola.length) return;
    const nuevos = seguidos(await pedirEnlaces(cola, modo), cola).slice(iguales);
    if (!vigente() || !nuevos.length) return;
    await orden((bien, mal) => m.queueInsertItems(new chrome.cast.media.QueueInsertItemsRequest(nuevos), bien, mal));
    if (m !== medio) return;
    this.enviados.push(...nuevos.map((i) => i.media.customData.id));
    oyentes.guardar();
  }

  // La página se recargó a media transmisión
  retomar(m, { enviados, lugar, repetir }) {
    const id = m.media.customData.id;
    this.enviados = enviados;
    this.lugar = Math.max(0, enviados.indexOf(id, lugar), enviados.indexOf(id));
    this.#repetir = repetir;
    this.tomar(m);
  }

  // El modo que el televisor tiene puesto
  get repetir() { return this.#repetir; }

  // Alguien ya está reproduciendo algo en el televisor
  ocupado() {
    const m = sesion?.getMediaSession();
    return !!m && m.playerState !== chrome.cast.media.PlayerState.IDLE;
  }

  soltar() {
    this.#segundo = this.currentTime;
    this.#turno = medio = null;
    this.paused = true;
    this.enviados = [];
    this.lugar = 0;
    return this.#segundo;
  }
}

export const remoto = new Remoto();

const orden = (pedir) => new Promise(pedir);

function repeticion(modo) {
  const { OFF, ALL, SINGLE } = chrome.cast.media.RepeatMode;
  return { no: OFF, todo: ALL, uno: SINGLE }[modo];
}

// Los primeros temas listos sin saltarse ninguno, como los espera el receptor
function seguidos(temas, cola) {
  const enlaces = new Map(temas.map((t) => [t.id, t]));
  const fin = cola.findIndex((t) => enlaces.get(t.id)?.estado !== 'listo');
  return cola.slice(0, fin < 0 ? undefined : fin).map((tema) => {
    const enlace = enlaces.get(tema.id);
    const medios = chrome.cast.media;
    const info = new medios.MediaInfo(new URL(enlace.url, location.href).href, enlace.mime);
    info.streamType = medios.StreamType.BUFFERED;
    info.metadata = new medios.MusicTrackMediaMetadata();
    info.metadata.title = tema.title;
    info.metadata.artist = tema.artist;
    if (tema.album) info.metadata.albumName = tema.album;
    if (enlace.caratula) info.metadata.images = [new chrome.cast.Image(new URL(enlace.caratula, location.href).href)];
    info.customData = { id: tema.id };
    const item = new medios.QueueItem(info);
    item.autoplay = true;
    return item;
  });
}

// ---------- SDK y sesión ----------

export function cargarSdk() {
  sdk ??= new Promise((listo, fallo) => {
    const guion = document.createElement('script');
    window.__onGCastApiAvailable = (disponible) => {
      if (!disponible) { fallo(new Error('sin Cast')); return; }
      try { preparar(); listo(); } catch (err) { fallo(err); }
    };
    guion.src = SDK;
    guion.onerror = () => { guion.remove(); fallo(new Error('sin SDK')); };
    document.head.append(guion);
  }).catch((err) => { sdk = null; throw err; }); // se puede volver a tocar el botón
  return sdk;
}

function preparar() {
  const { CastContext, CastContextEventType } = cast.framework;
  const contexto = CastContext.getInstance();
  contexto.setOptions({ receiverApplicationId: RECEPTOR, autoJoinPolicy: chrome.cast.AutoJoinPolicy.ORIGIN_SCOPED });
  contexto.addEventListener(CastContextEventType.SESSION_STATE_CHANGED, alCambiarSesion);
  let vueltas = 0;
  setInterval(() => {
    if (!medio) return;
    if (!remoto.paused) remoto.avisar('timeupdate');
    if ((vueltas += RELOJ) % REVISAR_COLA === 0) {
      const { cola, modo, repetir } = oyentes.cola();
      remoto.ajustar(cola, modo, repetir);
    }
  }, RELOJ);
}

function alCambiarSesion({ sessionState, session }) {
  const S = cast.framework.SessionState;
  if (sessionState === S.SESSION_STARTED || sessionState === S.SESSION_RESUMED) {
    const nueva = sesion !== session;
    sesion = session;
    if (nueva) {
      session.addEventListener(cast.framework.SessionEventType.VOLUME_CHANGED, () => remoto.avisar('volumechange'));
    }
    oyentes.conectado(sessionState === S.SESSION_RESUMED ? session.getMediaSession() : null);
  } else if (sessionState === S.SESSION_ENDED && sesion) {
    const segundo = remoto.soltar();
    sesion = null;
    oyentes.terminado(segundo);
  }
}

export function initCast(funciones) {
  oyentes = funciones;
}

// Abre la ventana del navegador para elegir televisor o, si ya hay uno, para dejarlo
export const elegir = () => cast.framework.CastContext.getInstance().requestSession();

export function terminar() {
  if (sesion) cast.framework.CastContext.getInstance().endCurrentSession(true);
}

// Avisa si hay algún televisor en la red sin descargar nada de Google
export async function vigilarReceptores(avisar) {
  if (!('PresentationRequest' in window) || !isSecureContext) return;
  try {
    const hay = await new PresentationRequest([`cast:${RECEPTOR}`]).getAvailability();
    hay.onchange = () => avisar(hay.value);
    avisar(hay.value);
  } catch (err) {
    if (err.name === 'NotSupportedError') avisar(true); // no puede buscar en segundo plano: se sabrá al tocar
  }
}
