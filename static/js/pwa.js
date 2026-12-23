// App instalable: service worker, aviso de versión nueva e instalación.
import { enPantalla } from './pantalla.js';
import { suena } from './player.js';
import { esIOS, store } from './ui.js';

const $ = (id) => document.getElementById(id);
const DIA = 86400000;
const PLAZO = 14 * DIA;            // tras descartar la sugerencia
const CLAVE = 'mitube_instalar';   // hasta cuándo no se vuelve a sugerir
const YA = 'mitube_instalada';
const CALMA = 6000;                // ms sin reproducir antes de sugerir
const VERSION = /\/v\/([^/]+)\//.exec(import.meta.url)?.[1];

const abiertaComoApp = () => ['standalone', 'minimal-ui', 'fullscreen'].some((m) => matchMedia(`(display-mode: ${m})`).matches
  && !document.fullscreenElement) || navigator.standalone === true;

let invitacion = null;   // evento beforeinstallprompt pendiente de usar
let espera = 0;
let sugerida = false;    // una vez por visita

const oculto = (id) => $(id).classList.contains('hidden');

function conviene() {
  return !sugerida && !abiertaComoApp() && !store.get(YA) && !(Number(store.get(CLAVE)) > Date.now())
    && (invitacion || esIOS) && !suena() && !document.hidden && !enPantalla()
    && !oculto('app-view') && oculto('update-bar') && !document.querySelector('dialog[open]');
}

// Se sugiere en un momento de calma: ya se entró y no suena nada
function programar() {
  clearTimeout(espera);
  if (sugerida) return;
  espera = setTimeout(() => {
    if (!conviene()) return;
    sugerida = true;
    $('install-ok').classList.toggle('hidden', !invitacion);
    $('ios-steps').classList.toggle('hidden', !!invitacion);
    $('install-have').classList.toggle('hidden', !!invitacion); // el iPhone no dice si ya está instalada
    $('install-card').classList.remove('hidden');
  }, CALMA);
}

const cerrar = () => $('install-card').classList.add('hidden');

function posponer() {
  store.set(CLAVE, String(Date.now() + PLAZO));
  cerrar();
}

function yaInstalada() {
  store.set(YA, '1');
  invitacion = null;
  cerrar();
}

async function instalar() {
  const evento = invitacion;
  invitacion = null;       // solo se puede usar una vez
  cerrar();
  if (!evento) return;
  evento.prompt();
  const { outcome } = await evento.userChoice;
  if (outcome === 'dismissed') posponer();
}

function initInstalar() {
  addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    invitacion = e;
    store.remove(YA);      // el navegador solo invita si no está instalada (o si se desinstaló)
    programar();
  });
  addEventListener('appinstalled', yaInstalada);
  $('install-ok').addEventListener('click', instalar);
  $('install-later').addEventListener('click', posponer);
  $('install-have').addEventListener('click', yaInstalada);
  // Los eventos de los medios no suben por el documento, pero sí se capturan
  document.addEventListener('play', cerrar, true);
  document.addEventListener('pause', programar, true);
  document.addEventListener('visibilitychange', programar);
  new MutationObserver(programar).observe($('app-view'), { attributeFilter: ['class'] });
  programar();
}

async function registrar() {
  if (!('serviceWorker' in navigator)) return; // solo existe con HTTPS o en localhost
  navigator.serviceWorker.addEventListener('message', (e) => {
    // Se avisa en lugar de recargar: puede estar sonando un tema
    if (VERSION && e.data?.version && e.data.version !== VERSION) $('update-bar').classList.remove('hidden');
  });
  try {
    const reg = await navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' });
    let revisado = Date.now();
    const revisar = () => {
      if (document.hidden || Date.now() - revisado < 60000) return;
      revisado = Date.now();
      reg.update().catch(() => { /* sin conexión: será en otro momento */ });
    };
    document.addEventListener('visibilitychange', revisar);
    setInterval(revisar, 3600000);
  } catch (err) { console.warn('[MiTube] No se pudo preparar el uso sin conexión.', err); }
}

export function initPwa() {
  initInstalar();
  $('btn-update').addEventListener('click', () => location.reload());

  const conexion = () => $('offline-bar').classList.toggle('hidden', navigator.onLine);
  addEventListener('online', conexion);
  addEventListener('offline', conexion);
  conexion();
  registrar();
}
