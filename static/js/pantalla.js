// Pantalla completa: los controles de siempre pasan encima del video y se ocultan solos.
// En iPhone esa función solo existe para el <video>, con los controles del sistema y sin
// carátula ni animaciones; ahí se simula cubriendo la ventana.
const VISIBLES = 3000; // ms sin actividad

const el = (id) => document.getElementById(id);

let shell, controles, boton, opciones;
let activa = false;
let simulada = false;
let reloj = 0;
let encima = false;        // el ratón está sobre los controles
let arrastrando = false;
let seVeian = false;       // al empezar el toque
let tactil = false;
let raton = '';
let inertes = [];

const actual = () => document.fullscreenElement || document.webkitFullscreenElement;

export const enPantalla = () => activa;

export function initPantalla({ alTocar, enPausa }) {
  shell = el('player-shell'); controles = el('controls'); boton = el('btn-fullscreen');
  opciones = { alTocar, enPausa };
  boton.addEventListener('click', alternar);
  for (const e of ['fullscreenchange', 'webkitfullscreenchange']) {
    document.addEventListener(e, () => { if (!simulada) aplicar(actual() === shell); });
  }

  shell.addEventListener('pointerdown', (e) => {
    tactil = e.pointerType !== 'mouse';
    seVeian = shell.classList.contains('con-controles');
    arrastrando = controles.contains(e.target);
    mostrar();
  });
  for (const e of ['pointerup', 'pointercancel']) {
    addEventListener(e, () => { if (arrastrando) { arrastrando = false; mostrar(); } }, true);
  }
  shell.addEventListener('pointermove', (e) => {
    // Al ocultar el cursor algunos navegadores avisan un movimiento que no ocurrió
    const punto = `${e.screenX},${e.screenY}`;
    if (punto === raton) return;
    raton = punto;
    encima = e.pointerType === 'mouse' && controles.contains(e.target);
    mostrar();
  });
  shell.addEventListener('pointerleave', () => { encima = false; mostrar(); });
  controles.addEventListener('focusin', mostrar);
  controles.addEventListener('focusout', mostrar);
  controles.addEventListener('input', mostrar);
  // Una lista abierta retiene los controles; al elegir los suelta
  el('visual-select').addEventListener('change', (e) => { if (activa) e.target.blur(); });

  // El primer toque solo muestra los controles, aunque caiga donde aparece un botón
  shell.addEventListener('click', (e) => {
    if (activa && tactil && !seVeian && e.detail) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  shell.addEventListener('click', (e) => { if (!controles.contains(e.target)) opciones.alTocar(); });

  document.addEventListener('keydown', (e) => {
    if (activa) mostrar();
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || document.querySelector('dialog[open]')) return;
    if (e.code === 'Escape' && simulada) { salir(); return; }
    const foco = document.activeElement;
    if (e.key.toLowerCase() !== 'f' || el('app-view').classList.contains('hidden')
      || foco?.matches('select, textarea, input:not([type=range])')) return;
    alternar();
  });
  document.addEventListener('keydown', (e) => {
    const paso = { ArrowUp: 5, ArrowDown: -5 }[e.code];
    if (!activa || !paso || document.activeElement?.matches('select, input[type=range]')) return;
    e.preventDefault();
    const vol = el('volume');
    vol.value = Number(vol.value) + paso;
    vol.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

// La reproducción empezó o se detuvo
export function avisarActividad() {
  if (activa) mostrar();
}

function mostrar() {
  if (!activa) return;
  shell.classList.add('con-controles');
  clearTimeout(reloj);
  reloj = setTimeout(ocultar, VISIBLES);
}

function ocultar() {
  // Mientras se usan no hay plazo: el siguiente evento lo pone de nuevo
  if (!activa || encima || arrastrando || opciones.enPausa() || document.activeElement === el('visual-select')) return;
  shell.classList.remove('con-controles');
}

function alternar() {
  if (activa) salir();
  else entrar();
}

async function entrar() {
  const pedir = shell.requestFullscreen || shell.webkitRequestFullscreen;
  try {
    if (!pedir) throw new Error('sin soporte');
    await pedir.call(shell);
  } catch {
    simulada = true;
    aplicar(true);
  }
}

function salir() {
  if (!simulada) { (document.exitFullscreen || document.webkitExitFullscreen)?.call(document); return; }
  aplicar(false);
  simulada = false;
}

function aplicar(si) {
  if (si === activa) return;
  activa = si;
  encima = arrastrando = false;
  const foco = document.activeElement;
  shell.classList.toggle('en-pantalla', si);
  shell.classList.toggle('simulada', si && simulada);
  boton.setAttribute('aria-label', si ? 'Salir de pantalla completa' : 'Pantalla completa');
  boton.title = si ? 'Salir de pantalla completa (F)' : 'Pantalla completa (F)';
  // En pantalla completa solo se ve lo que está dentro: controles y avisos
  if (si) shell.append(controles, el('toast'));
  else { shell.after(controles); document.body.append(el('toast')); }
  aislar(si && simulada);
  if (si) shell.tabIndex = -1;
  else shell.removeAttribute('tabindex');
  if (controles.contains(foco)) foco.focus({ preventScroll: true }); // mover un elemento le quita el foco
  else if (si) shell.focus({ preventScroll: true });
  if (si) mostrar();
  else { clearTimeout(reloj); shell.classList.remove('con-controles'); }
}

// Pantalla simulada: lo que queda debajo no recibe el foco ni lo lee un lector de pantalla
function aislar(si) {
  for (const n of inertes) n.inert = false;
  inertes = [];
  if (!si) return;
  for (let n = shell; n !== document.body; n = n.parentElement) {
    for (const h of n.parentElement.children) {
      if (h !== n && !h.inert && h.tagName !== 'SCRIPT') { h.inert = true; inertes.push(h); }
    }
  }
}
