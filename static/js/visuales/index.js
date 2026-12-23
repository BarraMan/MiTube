// Animaciones detrás de la carátula: elección, carrusel, transiciones y ciclo de dibujo.
//
// Para agregar una animación: crear un módulo que exporte crear(opciones) y añadirlo a
// ESCENAS. crear recibe { azar, ligera, webgl } y devuelve:
//   tipo                 '2d' o 'webgl'
//   iniciar(lienzo)      opcional; prepara el shader. Puede lanzar un error
//   dibujar(ctx, f)      un cuadro; ctx es null en WebGL. f trae el ritmo (ver ritmo.js)
//                        y además w, h, caja (mitad del lado de la carátula) y paleta
//   liberar()            opcional
import { store } from '../ui.js';
import { COLORES_BASE, mezclar, paletaDe } from './color.js';
import * as doppler from './doppler.js';
import * as espectrografo from './espectrografo.js';
import * as fractal from './fractal.js';
import { hayWebGL } from './gl.js';
import * as nebulosa from './nebulosa.js';
import { Lector, pedirRitmo } from './ritmo.js';
import * as siluetas from './siluetas.js';

export const ESCENAS = [
  { id: 'espectrografo', nombre: 'Espectrógrafo', crear: espectrografo.crear },
  { id: 'doppler', nombre: 'Doppler', crear: doppler.crear },
  { id: 'fractal', nombre: 'Fractal', crear: fractal.crear },
  { id: 'nebulosa', nombre: 'Nebulosa', crear: nebulosa.crear },
  { id: 'siluetas', nombre: 'Siluetas bailando', crear: siluetas.crear },
];

const CLAVE = 'mitube_animacion';
const CADA = 45;            // segundos de reproducción entre cambios del carrusel
const TRANSICION = 1.4;
// Más píxeles no se notan detrás de la carátula y sí en la batería del teléfono
const PIXELES = { '2d': 900000, webgl: 230000 };

const quieto = matchMedia('(prefers-reduced-motion: reduce)');
const ligera = matchMedia('(pointer: coarse)').matches || (navigator.hardwareConcurrency || 8) <= 4;

let media, img, capa;
let eleccion = 'carrusel';
let tema = null;
let visible = false;        // hay carátula en pantalla (no video)
let enPantalla = true;      // el reproductor no quedó fuera al desplazar la página
let actual = null;          // { id, escena, lienzo, ctx, luz }
let saliente = null;
let cuadro = 0;
let antes = 0;
let reloj = 0;              // currentTime suavizado: algunos navegadores lo dan a saltos
let desdeCambio = 0;
let nuevoTema = false;
let peticion = null;
let ritmoDe = null;
let escala = 1;
let lentos = 0, medidos = 0;
let paleta = COLORES_BASE.map((c) => [...c]);
let meta = COLORES_BASE;
const lector = new Lector();

export function initVisuales({ mediaEl, elementos, coverImg, layer, select }) {
  media = mediaEl; img = coverImg; capa = layer;
  select.append(new Option('Carrusel', 'carrusel'), ...ESCENAS.map((e) => new Option(e.nombre, e.id)),
    new Option('Ninguna', 'ninguna'));
  const guardada = store.get(CLAVE);
  if ([...select.options].some((o) => o.value === guardada)) eleccion = guardada;
  select.value = eleccion;
  select.addEventListener('change', () => {
    eleccion = select.value;
    store.set(CLAVE, eleccion);
    if (eleccion === 'ninguna') quitarTodo();
    else if (eleccion !== 'carrusel') poner(eleccion);
    else if (!actual) poner(alAzar());
    desdeCambio = 0;
    revisar();
  });

  // El que suena puede cambiar de elemento: se atiende a todos y se lee el que esté en turno
  for (const m of elementos) {
    for (const e of ['playing', 'pause', 'ended', 'emptied']) m.addEventListener(e, revisar);
    m.addEventListener('seeked', () => { reloj = media().currentTime; if (!cuadro) unCuadro(); });
  }
  document.addEventListener('visibilitychange', revisar);
  quieto.addEventListener('change', revisar);
  img.addEventListener('load', () => { meta = paletaDe(img); if (!cuadro) { paleta = meta.map((c) => [...c]); unCuadro(); } });
  new ResizeObserver(() => { if (!cuadro) unCuadro(); }).observe(capa);
  new IntersectionObserver(([e]) => { enPantalla = e.isIntersecting; revisar(); }).observe(capa);
}

// Tema nuevo: el ritmo anterior ya no sirve y el carrusel cambia de animación
export function temaVisual(track) {
  peticion?.abort();
  peticion = null;
  tema = track.id;
  ritmoDe = null;
  lector.usar(null);
  reloj = 0;
  nuevoTema = true;
  revisar();
}

export function mostrarVisual(si) {
  visible = si;
  revisar();
}

const activa = () => visible && tema !== null && eleccion !== 'ninguna';

function revisar() {
  capa.classList.toggle('hidden', !activa());
  if (!activa()) { detener(); if (!visible) quitarTodo(); return; }
  if (!actual) { poner(eleccion === 'carrusel' ? alAzar() : eleccion); nuevoTema = false; }
  else if (nuevoTema && eleccion === 'carrusel') poner(alAzar());
  nuevoTema = false;
  if (quieto.matches) { detener(); unCuadro(); return; } // una sola imagen, sin movimiento
  if (media().paused || media().ended || document.hidden || !enPantalla) { detener(); return; }
  if (media().readyState >= 3) pedir();
  if (!cuadro) { antes = 0; cuadro = requestAnimationFrame(paso); }
}

// Se pide cuando el tema ya suena: nunca compite con el inicio de la reproducción
async function pedir() {
  if (ritmoDe === tema) return;
  const id = ritmoDe = tema;
  const control = peticion = new AbortController();
  const ritmo = await pedirRitmo(id, control.signal);
  if (tema === id && !control.signal.aborted && ritmo) lector.usar(ritmo);
}

function detener() {
  cancelAnimationFrame(cuadro);
  cuadro = 0;
  if (saliente) { cerrar(saliente); saliente = null; if (actual) luz(actual, 1); }
}

function alAzar() {
  const otras = ESCENAS.filter((e) => e.id !== actual?.id);
  return otras[Math.floor(Math.random() * otras.length)].id;
}

function poner(id) {
  desdeCambio = 0;
  if (actual?.id === id) return;
  const nueva = abrir(id);
  if (saliente) cerrar(saliente);
  saliente = actual;
  actual = nueva;
  capa.appendChild(nueva.lienzo);
  luz(nueva, saliente ? 0 : 1);
  capa.dataset.animacion = id;
  // Sin ciclo de dibujo no hay transición que esperar
  if (!cuadro) { if (saliente) cerrar(saliente); saliente = null; luz(nueva, 1); unCuadro(); }
}

function abrir(id, webgl = hayWebGL()) {
  const lienzo = document.createElement('canvas');
  const escena = ESCENAS.find((e) => e.id === id).crear({ azar: Math.random, ligera, webgl });
  try {
    escena.iniciar?.(lienzo);
  } catch (err) {
    console.warn(`[MiTube] ${id}: se usa la versión sin WebGL.`, err);
    return abrir(id, false);
  }
  const v = { id, escena, lienzo, ctx: escena.tipo === '2d' ? lienzo.getContext('2d', { alpha: false }) : null, luz: 1 };
  if (escena.tipo === 'webgl') {
    lienzo.addEventListener('webglcontextlost', () => { // el sistema recuperó la memoria de video
      if (actual !== v) return;
      actual = abrir(id, false);
      lienzo.replaceWith(actual.lienzo);
      if (!cuadro) unCuadro();
    });
  }
  return v;
}

function cerrar(v) {
  v.lienzo.remove();
  v.escena.liberar?.();
}

function quitarTodo() {
  detener();
  if (actual) cerrar(actual);
  actual = null;
  delete capa.dataset.animacion;
}

function luz(v, x) {
  v.luz = x;
  v.lienzo.style.opacity = x;
}

function ajustar(v) {
  const w = capa.clientWidth, h = capa.clientHeight;
  const tope = PIXELES[v.escena.tipo] * (ligera ? 0.6 : 1);
  const s = Math.min(devicePixelRatio || 1, 2, Math.sqrt(tope / (w * h || 1))) * escala;
  const cw = Math.max(2, Math.round(w * s)), ch = Math.max(2, Math.round(h * s));
  if (v.lienzo.width !== cw || v.lienzo.height !== ch) { v.lienzo.width = cw; v.lienzo.height = ch; }
  return cw / (w || 1);
}

function dibujar(v, f) {
  const s = ajustar(v);
  v.escena.dibujar(v.ctx, { ...f, w: v.lienzo.width, h: v.lienzo.height, caja: (img.offsetWidth / 2) * s, paleta });
}

// Imagen fija: en pausa, al cambiar de tamaño o con movimiento reducido
function unCuadro() {
  if (!actual || !activa() || !capa.clientWidth) return;
  const t = quieto.matches ? 20 : media().currentTime || 0;
  dibujar(actual, lector.leer(t, 1 / 60));
}

function paso(ahora) {
  cuadro = requestAnimationFrame(paso);
  if (!antes) { antes = ahora; reloj = media().currentTime; return; }
  if (ahora - antes < 14) return; // 60 cuadros por segundo bastan en pantallas de 120 Hz
  const dt = Math.min(0.1, (ahora - antes) / 1000);
  medirFluidez(ahora - antes);
  antes = ahora;

  // Mientras se carga más audio el tiempo no avanza
  if (media().readyState >= 3) reloj += dt * media().playbackRate;
  const desfase = media().currentTime - reloj;
  reloj += Math.abs(desfase) > 0.15 ? desfase : desfase * 0.06;

  const k = 1 - Math.exp(-dt * 2.5);
  paleta = paleta.map((c, i) => mezclar(c, meta[i], k));

  desdeCambio += dt;
  if (eleccion === 'carrusel' && desdeCambio > CADA && !saliente) poner(alAzar());

  const f = lector.leer(Math.max(0, reloj), dt);
  if (saliente) {
    luz(actual, Math.min(1, actual.luz + dt / TRANSICION));
    dibujar(saliente, f);
    if (actual.luz >= 1) { cerrar(saliente); saliente = null; }
  }
  dibujar(actual, f);
}

// Si el equipo no alcanza unos 40 cuadros por segundo, baja la resolución
function medirFluidez(ms) {
  if (saliente || ms > 250) return;
  medidos += 1;
  if (ms > 25) lentos += 1;
  if (medidos < 60) return;
  if (lentos > 30 && escala > 0.45) escala *= 0.8;
  medidos = lentos = 0;
}
