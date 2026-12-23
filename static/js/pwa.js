// App instalable: service worker, aviso de versión nueva e instalación.
import { store } from './ui.js';

const $ = (id) => document.getElementById(id);
const DIA = 86400000;
const CLAVE = 'mitube_instalar';   // hasta cuándo no se vuelve a ofrecer
const VERSION = /\/v\/([^/]+)\//.exec(import.meta.url)?.[1];

const instalada = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
// iPadOS se presenta como Mac, pero con pantalla táctil
const esIOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

let invitacion = null;   // evento beforeinstallprompt pendiente de usar

function pintarBarra() {
  const pospuesta = Number(store.get(CLAVE)) > Date.now();
  $('install-bar').classList.toggle('hidden', instalada() || pospuesta || !(invitacion || esIOS));
}

function posponer() {
  store.set(CLAVE, String(Date.now() + 30 * DIA));
  pintarBarra();
}

async function instalar() {
  if (!invitacion) { $('ios-dialog').showModal(); return; }
  const evento = invitacion;
  invitacion = null;       // solo se puede usar una vez
  evento.prompt();
  const { outcome } = await evento.userChoice;
  if (outcome === 'dismissed') posponer();
  else pintarBarra();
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
  addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); invitacion = e; pintarBarra(); });
  addEventListener('appinstalled', () => { invitacion = null; $('install-bar').classList.add('hidden'); });
  $('btn-install').addEventListener('click', instalar);
  $('btn-install-later').addEventListener('click', posponer);
  $('ios-close').addEventListener('click', () => $('ios-dialog').close());
  $('btn-update').addEventListener('click', () => location.reload());

  const conexion = () => $('offline-bar').classList.toggle('hidden', navigator.onLine);
  addEventListener('online', conexion);
  addEventListener('offline', conexion);
  conexion();
  pintarBarra();
  registrar();
}
