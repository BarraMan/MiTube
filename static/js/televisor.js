// Transmitir al televisor: un solo botón para Google Cast (Chrome) y AirPlay (Safari), visible
// únicamente si hay dónde, y el aviso de lo que está pasando.
import { api } from './api.js';
import * as cast from './cast.js';
import { esperarEnlaces } from './enlaces.js';
import { toast } from './ui.js';

const GUARDADO = 'mitube_tv'; // la cola que se transmite, para retomarla si se recarga la página

const el = (id) => document.getElementById(id);

let boton, elementos, oyentes;
let estado = '';            // '', 'conectando', 'preparando', 'activo' o 'libre' (conectado sin nada que mostrar)

export const { conectado, remoto } = cast;

export const enTelevisor = () => conectado() || airplay.activo();

export function initTelevisor({ video, audio, ...funciones }) {
  boton = el('btn-tv');
  elementos = [video, audio];
  oyentes = funciones;
  boton.addEventListener('click', () => (conAirplay ? airplay.elegir() : tocarCast()));
  el('tv-salir').addEventListener('click', (e) => {
    e.stopPropagation();    // el resto de la ventana pausa y reanuda
    if (conectado()) cast.terminar();
    else airplay.elegir();
  });
  const conAirplay = 'WebKitPlaybackTargetAvailabilityEvent' in window;
  if (conAirplay) { airplay.vigilar(); return; }
  cast.initCast({
    ...funciones,
    estado: pintar,
    guardar,
    conectado: (medio) => {
      pintar('conectando');
      const id = medio?.media?.customData?.id;
      const previo = leer();
      if (id === undefined || !previo?.temas?.some((t) => t.id === id)) {
        if (!funciones.conectado()) pintar('libre');
        return;
      }
      funciones.retomar(previo, id);
      remoto.retomar(medio, previo);
      pintar('activo');
    },
    cargado: (enlace) => {
      guardar();
      pintar('activo');
      avisarAudio(enlace);
      funciones.cargado();
    },
    fallo: (err) => { pintar('libre'); funciones.fallo(err); },
    avance: (...datos) => { funciones.avance(...datos); guardar(); },
    terminado: (segundo) => {
      sessionStorage.removeItem(GUARDADO);
      pintar('');
      dejarDePreparar();
      funciones.terminado(segundo);
    },
  });
  cast.vigilarReceptores((hay) => boton.classList.toggle('hidden', !hay && !conectado()));
}

// Con la sesión iniciada: si la página se recargó a media transmisión, vuelve a tomar el mando.
// Espera a saber si el televisor sigue ahí
export async function retomarTelevisor() {
  if (!leer()) return;
  try { await cast.cargarSdk(); } catch { return; } // el televisor sigue por su cuenta
  for (let i = 0; i < 20 && !conectado(); i++) await new Promise((ok) => { setTimeout(ok, 250); });
}

async function tocarCast() {
  if (!conectado()) pintar('conectando');
  try {
    await cast.cargarSdk();
  } catch {
    pintar('');
    toast('No se pudo cargar Google Cast. Revisa la conexión o el bloqueador de anuncios.', true);
    return;
  }
  try {
    await cast.elegir();
  } catch (err) {
    if (!conectado()) pintar('');
    // También pasa si la descarga tardó: el navegador ya no reconoce el toque
    if ((err?.code ?? err) !== 'cancel') toast('No se pudo conectar con el televisor. Toca de nuevo el botón.', true);
  }
}

export function dejarTelevisor() {
  sessionStorage.removeItem(GUARDADO);
  cast.terminar();
}

const dejarDePreparar = () => api.tv([], 'video').catch(() => { /* el servidor lo descarta después */ });

function leer() {
  try { return JSON.parse(sessionStorage.getItem(GUARDADO)); } catch { return null; }
}

function guardar() {
  if (!conectado()) return;
  try { sessionStorage.setItem(GUARDADO, JSON.stringify({
    ...oyentes.resumen(), enviados: remoto.enviados, lugar: remoto.lugar, repetir: remoto.repetir,
  })); } catch { /* sin espacio */ }
}

function avisarAudio({ motivo }) {
  if (motivo) toast(`${motivo === 'sin_espacio' ? 'No hay espacio para preparar' : 'No se pudo preparar'} este video; se transmite su audio.`);
}

// ---------- Botón y aviso ----------

function pintar(nuevo, progreso = 0) {
  estado = nuevo;
  const nombre = conectado() ? cast.nombreTv() : 'AirPlay';
  const texto = {
    '': 'Transmitir al televisor',
    conectando: enTelevisor() ? `Conectando con ${nombre}…` : 'Buscando televisores…',
    preparando: 'Preparando para el televisor',
    activo: conectado() ? `Transmitiendo en ${nombre}` : 'Transmitiendo por AirPlay',
    libre: `Conectado a ${nombre}`,
  }[estado];
  if (estado) boton.classList.remove('hidden');
  boton.dataset.estado = estado;
  boton.title = texto;
  boton.setAttribute('aria-label', texto);
  document.body.classList.toggle('en-televisor', enTelevisor());
  el('tv-aviso').classList.toggle('hidden', !estado || !enTelevisor());
  if (el('tv-texto').textContent !== texto) el('tv-texto').textContent = texto; // un lector de pantalla lo anuncia una vez
  const barra = el('tv-progreso');
  barra.classList.toggle('hidden', estado !== 'preparando');
  if (progreso) barra.value = progreso;
  else barra.removeAttribute('value');
}

// ---------- AirPlay ----------

// Safari sigue usando el mismo <video> o <audio>: solo hay que darle direcciones que el
// televisor pueda abrir sin la cookie
export const airplay = {
  turno: null,
  puesto: null,             // { id, modo, url } del enlace que está en uso

  activo: () => !!elementos?.some((m) => m.webkitCurrentPlaybackTargetIsWireless),
  preparando: () => airplay.activo() && !!airplay.turno,
  elegir() { oyentes.elemento().webkitShowPlaybackTargetPicker(); },

  vigilar() {
    let hay = false;
    for (const m of elementos) {
      m.addEventListener('webkitplaybacktargetavailabilitychanged', (e) => {
        hay = e.availability === 'available';
        boton.classList.toggle('hidden', !hay && !airplay.activo());
      });
      m.addEventListener('webkitcurrentplaybacktargetiswirelesschanged', () => {
        if (airplay.activo()) { airplay.entrar(); return; }
        // Al cambiar de archivo puede avisar que salió y volver enseguida
        setTimeout(() => { if (!airplay.activo()) airplay.salir(); }, 1500);
      });
    }
  },

  entrar() {
    const { cola, modo } = oyentes.cola();
    if (!cola.length || airplay.turno || (airplay.puesto?.id === cola[0].id && airplay.puesto.modo === modo)) return;
    oyentes.recargar(oyentes.elemento().currentTime || 0);
  },

  salir() {
    if (!estado) return;
    airplay.turno = airplay.puesto = null;
    pintar('');
    dejarDePreparar();
  },

  // Llama a `usar(url)` cuando el enlace esté listo
  async abrir(cola, modo, usar) {
    const turno = airplay.turno = {};
    const vigente = () => airplay.turno === turno && airplay.activo();
    pintar('conectando');
    try {
      const temas = await esperarEnlaces(cola.slice(0, 2), modo, vigente, (p) => pintar('preparando', p));
      if (!temas) return;
      if (temas[0].estado !== 'listo') throw Object.assign(new Error('sin copia'), { motivo: temas[0].estado });
      airplay.turno = null;
      airplay.puesto = { id: cola[0].id, modo, url: temas[0].url };
      pintar('activo');
      avisarAudio(temas[0]);
      usar(temas[0].url);
    } catch (err) {
      if (!vigente()) return;
      airplay.turno = null;
      pintar('libre');
      oyentes.fallo(err);
    }
  },
};
