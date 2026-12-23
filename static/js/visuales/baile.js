// Coreografías de las siluetas. Cada rutina recibe el pulso (b, continuo) y la
// intensidad (i) y devuelve una pose; algunas aceptan el lado (1 o -1) hacia el que van. Las poses se alcanzan justo en el pulso; entre
// un pulso y otro hay anticipación, peso que cambia de pie y contratiempo.
//
// Sufijos: I y D son los lados izquierdo y derecho de la pantalla. Manos en brazos de
// largo respecto al hombro: x hacia afuera, y hacia arriba, z al frente.

const { PI, sin, cos, floor, max, min } = Math;

export const NEUTRA = {
  x: 0, y: -0.012, z: 0, giro: 0,
  pelvisG: 0, pelvisR: 0, pelvisI: 0, toraxG: 0, toraxR: 0, toraxI: 0.02, cabezaG: 0, cabezaR: 0, cabezaI: 0,
  pieIx: -0.085, pieIy: 0, pieIz: 0, pieIg: -0.45, talonI: 0,
  pieDx: 0.085, pieDy: 0, pieDz: 0, pieDg: 0.45, talonD: 0,
  manoIx: 0.25, manoIy: -0.85, manoIz: 0.15, munecaI: 0, abreI: 0.3,
  manoDx: 0.25, manoDy: -0.85, manoDz: 0.15, munecaD: 0, abreD: 0.3,
};
export const CAMPOS = Object.keys(NEUTRA);

const mod = (a, n) => ((a % n) + n) % n;
const suave = (u) => u * u * (3 - 2 * u);
const rebasa = (u) => 1 + 2.4 * (u - 1) ** 3 + 1.4 * (u - 1) ** 2; // llega, se pasa un poco y vuelve

// Valor de una serie cíclica de n pulsos: claves [[pulso, valor], …]. Cada cambio dura
// `dura` pulsos y termina exactamente en su pulso.
function serie(b, n, claves, dura = 0.55, curva = suave) {
  const t = mod(b, n);
  let i = claves.findIndex((c) => c[0] > t);
  if (i < 0) i = claves.length;
  const [t1, v1] = i < claves.length ? claves[i] : [claves[0][0] + n, claves[0][1]];
  const v0 = claves[mod(i - 1, claves.length)][1];
  const u = 1 - (t1 - t) / dura;
  return u <= 0 ? v0 : v0 + (v1 - v0) * curva(min(1, u));
}

// Pie que se levanta para cambiar de lugar: claves [[pulso, x, z], …]
function paso(p, s, b, n, claves, alza = 0.045, dura = 0.6) {
  p[`pie${s}x`] = serie(b, n, claves.map((c) => [c[0], c[1]]), dura);
  p[`pie${s}z`] = serie(b, n, claves.map((c) => [c[0], c[2]]), dura);
  const t = mod(b, n);
  for (const [k] of claves) {
    const falta = mod(k - t, n);
    if (falta < dura) {
      p[`pie${s}y`] = max(p[`pie${s}y`], alza * sin((1 - falta / dura) * PI));
      p[`talon${s}`] = max(p[`talon${s}`], 0.7 * sin((1 - falta / dura) * PI) ** 0.7);
    }
  }
}

const mano = (p, s, x, y, z) => { p[`mano${s}x`] = x; p[`mano${s}y`] = y; p[`mano${s}z`] = z; };

// Caída en el pulso y subida en el contratiempo, común a todos
function rebote(p, b, i, hondo = 0.032) {
  const abajo = (0.5 + 0.5 * cos(b * 2 * PI)) ** 1.6;
  p.y -= hondo * i * abajo;
  p.toraxI += 0.07 * i * (0.5 + 0.5 * cos((b - 0.12) * 2 * PI));
  p.cabezaI += 0.13 * i * (0.5 + 0.5 * cos((b - 0.2) * 2 * PI)) - 0.04;
}

const nueva = () => ({ ...NEUTRA });

// ---------- Rutinas ----------

// Paso lateral: abre, junta; los brazos se mecen y chasquean al juntar
function lateral(b, i) {
  const p = nueva();
  rebote(p, b, i);
  paso(p, 'D', b, 4, [[0, 0.25, 0], [3, 0.0, 0.02]]);
  paso(p, 'I', b, 4, [[1, 0.0, 0.02], [2, -0.25, 0]]);
  p.x = serie(b, 4, [[0, 0.12], [1, 0.13], [2, -0.12], [3, -0.13]], 0.75);
  const l = serie(b, 4, [[0, 0.3], [1, 1], [2, -0.3], [3, -1]], 0.7);
  p.pelvisR = 0.1 * l * i; p.toraxR = -0.13 * l * i; p.toraxG = 0.3 * l; p.cabezaG = 0.25 * l; p.cabezaR = 0.09 * l;
  const l2 = serie(b - 0.1, 4, [[0, 0], [1, 1], [2, 0], [3, -1]], 0.6, rebasa);
  mano(p, 'D', 0.42 + 0.22 * l2, -0.42 + 0.62 * max(0, l2) * i, 0.5);
  mano(p, 'I', 0.42 - 0.22 * l2, -0.42 + 0.62 * max(0, -l2) * i, 0.5);
  p.munecaD = 0.4 * l2; p.munecaI = -0.4 * l2;
  return p;
}

// Cumbia: un pie marca atrás, la cadera dibuja un ocho y los antebrazos giran
function cumbia(b, i) {
  const p = nueva();
  rebote(p, b, i, 0.02);
  p.y -= 0.02;
  paso(p, 'D', b, 4, [[0, 0.13, -0.17], [1, 0.08, 0.02]], 0.03);
  paso(p, 'I', b, 4, [[2, -0.13, -0.17], [3, -0.08, 0.02]], 0.03);
  p.talonD = max(p.talonD, 0.6 * serie(b, 4, [[0, 1], [1, 0]]));
  p.talonI = max(p.talonI, 0.6 * serie(b, 4, [[2, 1], [3, 0]]));
  const c = sin(b * PI), v = cos(b * PI);
  p.x = 0.05 * v * i; p.z = -0.03 * cos(b * PI / 2) ** 2;
  p.pelvisR = 0.2 * v * i; p.pelvisG = 0.3 * sin(b * PI / 2 + 0.6) * i;
  p.toraxR = -0.12 * v * i; p.toraxG = -0.42 * sin(b * PI / 2 + 0.5) * i; p.cabezaR = 0.1 * v; p.cabezaG = 0.2 * sin(b * PI / 2);
  mano(p, 'D', 0.42 + 0.16 * c, -0.32 + 0.17 * v, 0.6 + 0.12 * c);
  mano(p, 'I', 0.42 + 0.16 * c, -0.32 - 0.17 * v, 0.6 - 0.12 * c);
  p.munecaD = 0.35 * v; p.munecaI = -0.35 * v;
  return p;
}

// Brazos arriba: se mecen de lado a lado mientras los talones rebotan
function arriba(b, i) {
  const p = nueva();
  rebote(p, b, i, 0.05);
  const salto = max(0, sin((b - 0.12) * 2 * PI - PI / 2)) ** 1.5 * i;
  p.y += 0.045 * salto;
  p.talonI = p.talonD = 0.75 * salto;
  p.pieIx = -0.12; p.pieDx = 0.12;
  const l = sin(b * PI / 2), l2 = sin((b - 0.3) * PI / 2);
  p.x = 0.06 * l; p.pelvisR = -0.06 * l; p.toraxR = -0.13 * l2 * i; p.cabezaR = -0.12 * l2; p.cabezaI -= 0.18;
  const bombeo = 0.1 * i * cos((b - 0.08) * 2 * PI);
  mano(p, 'D', 0.34 + 0.4 * l2, 0.84 - bombeo - 0.12 * max(0, l2), 0.12);
  mano(p, 'I', 0.34 - 0.4 * l2, 0.84 - bombeo - 0.12 * max(0, -l2), 0.12);
  p.abreD = p.abreI = 0.95; p.munecaD = 0.3 * l2; p.munecaI = -0.3 * l2;
  return p;
}

// Disco: el brazo cruza abajo y señala arriba; el otro descansa en la cadera
function disco(b, i, lado = 1) {
  const p = nueva();
  const [A, O] = lado > 0 ? ['D', 'I'] : ['I', 'D'];
  rebote(p, b, i, 0.022);
  p[`pie${A}x`] = 0.16 * lado; p[`pie${O}x`] = -0.13 * lado;
  const arr = serie(b, 2, [[0, 1], [1, 0]], 0.5, rebasa);
  p.x = lado * (0.055 - 0.11 * arr) * i;
  p.pelvisR = lado * (0.1 - 0.24 * arr) * i; p.toraxR = lado * (-0.14 + 0.28 * arr) * i;
  p.toraxG = lado * (-0.55 + 0.75 * arr); p.cabezaG = lado * (-0.2 + 0.65 * arr); p.cabezaI -= 0.16 * arr;
  p[`talon${A}`] = 0.65 * arr; p[`pie${A}g`] = lado * (0.35 + 0.3 * arr);
  mano(p, A, -0.35 + 1.05 * arr, -0.58 + 1.28 * arr, 0.5 - 0.45 * arr);
  mano(p, O, 0.24, -0.6, 0.12);
  p[`abre${A}`] = 0.2 + 0.2 * arr; p[`muneca${O}`] = -0.6;
  return p;
}

// Vuelta: dos pasos de preparación, giro completo recogido y cierre abierto
function vuelta(b, i) {
  const p = nueva();
  const t = mod(b, 8);
  rebote(p, b, i, 0.026);
  const u = suave(max(0, min(1, (t - 3.6) / 2.2)));
  p.giro = u * 2 * PI;
  const girando = sin(u * PI);
  const l = serie(b, 8, [[0, 1], [1, -1], [2, 1], [3, -1], [4, 0.2], [6, 1], [7, 0.8]], 0.7);
  paso(p, 'D', b, 8, [[0, 0.17, 0.02], [4, 0.07, 0.02], [6, 0.2, 0.05]], 0.035);
  paso(p, 'I', b, 8, [[1, -0.17, 0.02], [4.5, -0.06, 0], [7, -0.15, -0.05]], 0.035);
  p.talonD = max(p.talonD, 0.7 * girando); p.talonI = max(p.talonI, 0.7 * girando);
  p.x = 0.075 * l * (1 - girando); p.y += 0.02 * girando;
  p.pelvisR = 0.12 * l * i * (1 - girando); p.toraxR = -0.12 * l * i * (1 - girando); p.toraxG = 0.22 * l * (1 - girando);
  p.cabezaG = 0.5 * (serie(b, 8, [[4.6, 1], [5.4, -1], [6, 0]], 0.5)) * girando;
  const abre = serie(b, 8, [[0, 0.35], [2, 0.35], [3.6, 1], [4.6, -0.2], [6, 1.15], [7.4, 0.35]], 0.8, suave);
  mano(p, 'D', 0.25 + 0.66 * abre, -0.36 + 0.5 * abre + 0.1 * l * (1 - girando), 0.5 - 0.36 * abre);
  mano(p, 'I', 0.25 + 0.66 * abre, -0.36 + 0.36 * abre - 0.1 * l * (1 - girando), 0.5 - 0.36 * abre);
  p.abreD = p.abreI = 0.3 + 0.6 * max(0, abre);
  return p;
}

// Corredor: rodilla arriba en cada pulso mientras el otro pie resbala hacia atrás
function corredor(b, i, lado = 1) {
  const p = nueva();
  const f = 0.5 + 0.5 * cos((b) * PI);             // 1 = rodilla derecha arriba, 0 = izquierda
  const k = suave(f);
  p.giro = 0.75 * lado;
  rebote(p, b + 0.5, i, 0.035);
  p.y -= 0.018; p.toraxI += 0.14; p.toraxG = 0.4 * (k - 0.5) * 2 * i; p.pelvisG = -0.2 * (k - 0.5) * 2;
  const alza = 0.2 * i;
  p.pieDy = alza * max(0, k * 1.25 - 0.25); p.pieIy = alza * max(0, (1 - k) * 1.25 - 0.25);
  p.pieDz = -0.13 + 0.26 * k; p.pieIz = 0.13 - 0.26 * k;
  p.pieDx = 0.07; p.pieIx = -0.07; p.pieDg = 0.12; p.pieIg = -0.12;
  p.talonD = 0.5 * (1 - k); p.talonI = 0.5 * k;
  mano(p, 'D', 0.28, -0.3 - 0.22 * (k - 0.5) * 2, 0.45 - 0.5 * (k - 0.5) * 2 * i);
  mano(p, 'I', 0.28, -0.3 + 0.22 * (k - 0.5) * 2, 0.45 + 0.5 * (k - 0.5) * 2 * i);
  p.abreD = p.abreI = 0.05;
  return p;
}

// Onda: el movimiento sube de la cadera al pecho y sale por los brazos
function onda(b, i) {
  const p = nueva();
  const a = b * PI / 2;
  rebote(p, b, i, 0.014);
  p.y -= 0.03 + 0.025 * sin(a * 2);
  p.pieIx = -0.15; p.pieDx = 0.15;
  p.x = 0.085 * sin(a); p.z = 0.03 * sin(a * 2);
  p.pelvisR = 0.15 * sin(a) * i; p.pelvisI = 0.14 * sin(a * 2); p.pelvisG = 0.2 * sin(a + 0.4);
  p.toraxR = -0.19 * sin(a - 0.5) * i; p.toraxI += 0.16 * sin(a * 2 - 1); p.toraxG = -0.18 * sin(a - 0.4);
  p.cabezaR = 0.17 * sin(a - 1); p.cabezaI += 0.12 * sin(a * 2 - 1.7) - 0.05;
  const d = sin(a - 0.9), z = sin(a - 0.9 + PI);
  mano(p, 'D', 0.68 + 0.16 * cos(a - 0.9), 0.12 + 0.52 * d * i, 0.28);
  mano(p, 'I', 0.68 + 0.16 * cos(a - 0.9 + PI), 0.12 + 0.52 * z * i, 0.28);
  p.munecaD = -0.75 * cos(a - 1.3); p.munecaI = -0.75 * cos(a - 1.3 + PI); p.abreD = p.abreI = 0.6;
  p.talonI = 0.55 * max(0, sin(a)) ** 2; p.talonD = 0.55 * max(0, -sin(a)) ** 2;
  return p;
}

// Twist: puntas y cadera contra hombros, bajando y volviendo a subir
function twist(b, i) {
  const p = nueva();
  const g = sin(b * PI), h = sin((b - 0.13) * PI);
  const baja = 0.5 - 0.5 * cos(b * PI / 4);
  rebote(p, b * 2, i, 0.01);
  p.y -= 0.025 + 0.11 * baja;
  p.pieIg = -0.15 + 0.62 * g; p.pieDg = 0.15 + 0.62 * g; p.pieIx = -0.095; p.pieDx = 0.095;
  p.talonI = 0.3 + 0.25 * max(0, g); p.talonD = 0.3 + 0.25 * max(0, -g);
  p.x = 0.035 * g; p.pelvisG = 0.62 * g * i; p.pelvisR = 0.07 * g;
  p.toraxG = -1.05 * h * i; p.toraxR = -0.08 * h; p.toraxI += 0.06 + 0.1 * baja; p.cabezaG = 0.5 * h * i;
  mano(p, 'D', 0.46 + 0.1 * h, -0.28 + 0.24 * h, 0.5 + 0.12 * h);
  mano(p, 'I', 0.46 - 0.1 * h, -0.28 - 0.24 * h, 0.5 - 0.12 * h);
  p.abreD = p.abreI = 0.15;
  return p;
}

// Palmas: aplauso arriba en los pulsos pares y brazos que caen abiertos en los nones
function palmas(b, i) {
  const p = nueva();
  rebote(p, b, i, 0.03);
  const l = serie(b, 4, [[0, 1], [2, -1]], 0.9);
  p.x = 0.075 * l; p.pelvisR = 0.12 * l * i; p.toraxR = -0.1 * l * i; p.cabezaR = 0.1 * l;
  p.pieIx = -0.14; p.pieDx = 0.14;
  p.talonI = 0.6 * max(0, l); p.talonD = 0.6 * max(0, -l);
  const j = serie(b, 2, [[0, 0], [1, 1]], 0.5);        // 1 = manos juntas
  mano(p, 'D', 0.78 - 1.07 * j, 0.32 + 0.3 * j, 0.22 + 0.3 * j);
  mano(p, 'I', 0.78 - 1.07 * j, 0.32 + 0.3 * j, 0.22 + 0.3 * j);
  p.abreD = p.abreI = 0.7 - 0.35 * j; p.cabezaI -= 0.12 * j;
  return p;
}

export const RUTINAS = { lateral, cumbia, arriba, disco, vuelta, corredor, onda, twist, palmas };
const TRANQUILAS = ['lateral', 'cumbia', 'onda', 'vuelta', 'disco'];
const INTENSAS = ['arriba', 'corredor', 'twist', 'disco', 'palmas', 'vuelta', 'lateral', 'cumbia'];

const FRASE = 8; // pulsos por rutina

// Elige rutinas y las enlaza. Todas las personas comparten el pulso, no los movimientos.
export class Bailarin {
  constructor(azar, espejo) {
    this.azar = azar;
    this.espejo = espejo;
    this.desfase = (azar() - 0.5) * 0.09; // nadie se mueve exactamente igual
    this.garbo = 0.88 + azar() * 0.26;
    this.frase = null;
    this.lado = this.ladoPrevio = 1;
    this.ahora = this.previa = null;
    this.pose = null;
  }

  // `coro`: rutina común a todas las personas durante esta frase, o null
  mover(compas, i, dt, coro) {
    const b = compas + this.desfase;
    const frase = floor(b / FRASE);
    if (frase !== this.frase) {
      this.previa = this.ahora;
      this.ladoPrevio = this.lado;
      const lista = (i > 0.92 ? INTENSAS : TRANQUILAS).filter((r) => r !== this.previa);
      this.ahora = coro || lista[floor(this.azar() * lista.length)];
      // Si repite la rutina la continúa hacia el mismo lado
      if (this.ahora !== this.previa) this.lado = this.azar() < 0.5 ? 1 : -1;
      this.frase = frase;
    }
    const f = i * this.garbo;
    let q = RUTINAS[this.ahora](b, f, this.lado);
    const u = mod(b, FRASE) / 1.2;
    if (u < 1 && this.previa && this.previa !== this.ahora) {
      const antes = RUTINAS[this.previa](b, f, this.ladoPrevio);
      if (this.previa === 'vuelta') antes.giro = 0;
      for (const c of CAMPOS) q[c] = antes[c] + (q[c] - antes[c]) * suave(u);
    }
    if (this.espejo) q = reflejar(q);
    // Inercia: las articulaciones no cambian de golpe ni al saltar a otra parte del tema
    if (!this.pose || dt <= 0) this.pose = q;
    else {
      const k = 1 - Math.exp(-dt * 24);
      for (const c of CAMPOS) {
        if (c === 'giro' && Math.abs(q.giro - this.pose.giro) > PI) this.pose.giro += Math.round((q.giro - this.pose.giro) / (2 * PI)) * 2 * PI;
        this.pose[c] += (q[c] - this.pose[c]) * k;
      }
    }
    return this.pose;
  }
}

const OPUESTOS = new Set(['x', 'giro', 'pelvisG', 'pelvisR', 'toraxG', 'toraxR', 'cabezaG', 'cabezaR']);

export function reflejar(q) {
  const r = {};
  for (const c of CAMPOS) {
    if (OPUESTOS.has(c)) r[c] = -q[c];
    else {
      const m = /^(pie|talon|mano|muneca|abre)([ID])(.?)$/.exec(c);
      if (!m) { r[c] = q[c]; continue; }
      const otro = `${m[1]}${m[2] === 'I' ? 'D' : 'I'}${m[3]}`;
      r[c] = m[1] === 'pie' && (m[3] === 'x' || m[3] === 'g') ? -q[otro] : q[otro];
    }
  }
  return r;
}
