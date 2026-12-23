// Cuerpo humano articulado para las siluetas. El esqueleto es tridimensional: así una
// vuelta, un hombro que se adelanta o una rodilla doblada se proyectan como en una
// persona real. Los pies y las manos se colocan y las articulaciones se resuelven con
// cinemática inversa. Medidas en estaturas: 1 = altura de la persona de pie.

const MUSLO = 0.245, PIERNA = 0.245, TOBILLO = 0.042;
const BRAZO = 0.168, ANTEBRAZO = 0.145;
const TORSO = 0.3;
export const ALCANCE = BRAZO + ANTEBRAZO;

// Vectores [x, y, z]: x a la derecha de la pantalla, y hacia arriba, z hacia el público
const suma = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const punto = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const largo = (a) => Math.hypot(a[0], a[1], a[2]);
const unidad = (a) => { const l = largo(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const entre = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];

// Ejes [derecha, arriba, frente] tras girar (yaw), ladear (roll) e inclinar al frente (pitch)
function ejes(yaw, roll, pitch) {
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cr = Math.cos(roll), sr = Math.sin(roll);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  const giro = ([x, y, z]) => {
    const y1 = y * cp - z * sp, z1 = y * sp + z * cp;   // al frente
    const x2 = x * cr - y1 * sr, y2 = x * sr + y1 * cr; // de lado
    return [x2 * cy + z1 * sy, y2, -x2 * sy + z1 * cy]; // vuelta
  };
  return [giro([1, 0, 0]), giro([0, 1, 0]), giro([0, 0, 1])];
}
const local = (e, v) => suma(suma(suma([0, 0, 0], e[0], v[0]), e[1], v[1]), e[2], v[2]);

// Dos huesos entre `a` y `c`; la articulación apunta hacia `guia`. Devuelve [medio, final]
function dosHuesos(a, c, l1, l2, guia) {
  const hacia = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
  const d = Math.max(Math.abs(l1 - l2) + 0.02, Math.min((l1 + l2) * 0.992, largo(hacia)));
  const u = unidad(hacia);
  const cos = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d);
  const lado = unidad(suma(guia, u, -punto(guia, u)));
  return [suma(suma(a, u, l1 * cos), lado, l1 * Math.sqrt(Math.max(0, 1 - cos * cos))), suma(a, u, d)];
}

// Cámara con algo de perspectiva y un poco por encima del piso
const PUNTO = (p) => { const k = 1 / (1 - p[2] * 0.2); return [p[0] * k, -(p[1] * k) + p[2] * 0.2]; };

// ---------- Contornos ----------

// Curva cerrada y suave por los puntos medios. Todos los contornos giran en el mismo
// sentido: así, al rellenarlos juntos, se funden en una sola silueta sin huecos.
function contorno(camino, pts) {
  let area = 0;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) area += pts[j][0] * pts[i][1] - pts[i][0] * pts[j][1];
  if (area < 0) pts = pts.reverse();
  const n = pts.length;
  const medio = (i) => { const a = pts[i % n], b = pts[(i + 1) % n]; return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; };
  const m0 = medio(n - 1);
  camino.moveTo(m0[0], m0[1]);
  for (let i = 0; i < n; i++) { const m = medio(i); camino.quadraticCurveTo(pts[i][0], pts[i][1], m[0], m[1]); }
  camino.closePath();
}

// Miembro con grosor variable a lo largo de una línea de puntos [x, y, radio]
function tubo(camino, p, plano = false) {
  const a = [], b = [];
  const n = p.length;
  const dir = (i) => {
    const q = p[Math.max(0, i - 1)], r = p[Math.min(n - 1, i + 1)];
    const d = Math.hypot(r[0] - q[0], r[1] - q[1]) || 1e-6;
    return [(r[0] - q[0]) / d, (r[1] - q[1]) / d];
  };
  for (let i = 0; i < n; i++) {
    const [dx, dy] = dir(i);
    const [x, y, r] = p[i];
    if (i === 0) a.push([x - dx * r + dy * r * 0.55, y - dy * r - dx * r * 0.55]);
    a.push([x + dy * r, y - dx * r]);
    b.push([x - dy * r, y + dx * r]);
    if (i === 0) b.unshift([x - dx * r - dy * r * 0.55, y - dy * r + dx * r * 0.55]);
    if (i === n - 1 && !plano) {
      a.push([x + dx * r + dy * r * 0.55, y + dy * r - dx * r * 0.55]);
      b.push([x + dx * r - dy * r * 0.55, y + dy * r + dx * r * 0.55]);
    }
  }
  if (plano) { // esquinas marcadas: el dobladillo de un pantalón
    a.push(a.at(-1)); b.push(b.at(-1));
  }
  contorno(camino, [...a, ...b.reverse()]);
}

// Hueso con músculo: perfil = [[fracción, radio], …]
function hueso(camino, a, b, perfil, k = 1, plano = false) {
  tubo(camino, perfil.map(([t, r]) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, r * k]), plano);
}

const circulo = (camino, x, y, r) => {
  contorno(camino, Array.from({ length: 10 }, (_, i) => {
    const a = (i / 10) * Math.PI * 2;
    return [x + Math.cos(a) * r * 1.05, y + Math.sin(a) * r * 1.05];
  }));
};

// ---------- Figuras ----------

const HOMBRE = { hombro: 0.108, torax: 0.09, cintura: 0.071, cadera: 0.076, fondo: 0.056, brazo: 1, pierna: 1.02, busto: 0 };
const MUJER = { hombro: 0.089, torax: 0.071, cintura: 0.054, cadera: 0.087, fondo: 0.054, brazo: 0.78, pierna: 0.96, busto: 0.016 };

export const FIGURAS = [
  { ...MUJER, pelo: 'coleta', ropa: 'vestido', talla: 0.95 },
  { ...HOMBRE, pelo: 'afro', ropa: 'acampanado', talla: 1 },
  { ...MUJER, pelo: 'largo', ropa: 'acampanado', talla: 0.96 },
  { ...HOMBRE, pelo: 'sombrero', ropa: 'recto', talla: 1.01 },
  { ...HOMBRE, pelo: 'gorra', ropa: 'holgado', talla: 0.98 },
  { ...MUJER, pelo: 'chongo', ropa: 'falda', talla: 0.93 },
  { ...MUJER, pelo: 'rizado', ropa: 'ajustado', talla: 0.95 },
  { ...HOMBRE, pelo: 'corto', ropa: 'recto', talla: 1.02 },
];

const PERFIL_PIERNA = {
  ajustado: [[[0, 0.046], [0.22, 0.053], [0.5, 0.049], [0.82, 0.038], [1, 0.034]], [[0, 0.034], [0.14, 0.034], [0.34, 0.039], [0.65, 0.029], [1, 0.0195]]],
  recto: [[[0, 0.047], [0.22, 0.053], [0.5, 0.051], [0.82, 0.043], [1, 0.039]], [[0, 0.039], [0.3, 0.041], [0.7, 0.036], [1.02, 0.034]]],
  acampanado: [[[0, 0.046], [0.22, 0.052], [0.5, 0.048], [0.82, 0.039], [1, 0.036]], [[0, 0.036], [0.3, 0.038], [0.6, 0.042], [0.85, 0.052], [1.1, 0.062]]],
  holgado: [[[0, 0.052], [0.22, 0.06], [0.5, 0.06], [0.82, 0.054], [1, 0.05]], [[0, 0.05], [0.3, 0.051], [0.75, 0.047], [1.04, 0.043]]],
};
PERFIL_PIERNA.vestido = PERFIL_PIERNA.falda = PERFIL_PIERNA.ajustado;
const DESCUBIERTA = new Set(['ajustado', 'vestido', 'falda']);

// ---------- Tela y cabello: resortes que siguen al cuerpo con retraso ----------

function resorte(s, ancla, dt, k, c) {
  if (!s.p) { s.p = [...ancla]; s.v = [0, 0]; return; }
  for (let resta = Math.min(dt, 0.1); resta > 0; resta -= 1 / 90) {
    const h = Math.min(resta, 1 / 90);
    for (const i of [0, 1]) {
      s.v[i] += ((ancla[i] - s.p[i]) * k - s.v[i] * c) * h;
      s.p[i] += s.v[i] * h;
    }
  }
  const lejos = Math.hypot(s.p[0] - ancla[0], s.p[1] - ancla[1]);
  if (lejos > 0.13) for (const i of [0, 1]) s.p[i] = ancla[i] + ((s.p[i] - ancla[i]) * 0.13) / lejos;
}

// ---------- Silueta completa ----------

// Añade a `camino` la silueta de `fig` en la pose `q`. `memoria` guarda los resortes.
export function trazar(camino, fig, q, memoria, dt) {
  // Pies: posición en el piso, talón levantado y punta orientada
  const raiz = ejes(q.giro, 0, 0);
  const pies = [-1, 1].map((l) => {
    const s = l < 0 ? 'I' : 'D';
    const sobre = local(raiz, [q[`pie${s}x`], 0, q[`pie${s}z`]]);
    const punta = q.giro + q[`pie${s}g`];
    const frente = [Math.sin(punta), 0, Math.cos(punta)];
    const talon = q[`talon${s}`];
    const alto = q[`pie${s}y`];
    // Al levantar el talón, el pie gira sobre los dedos
    const tobillo = suma([sobre[0], TOBILLO + alto + talon * 0.085, sobre[2]], frente, talon * 0.05 - 0.02);
    return { l, frente, tobillo, talon, alto, sobre };
  });

  // Pelvis: tan alta como lo permitan las piernas; abrir el paso baja el cuerpo
  const pel = ejes(q.giro + q.pelvisG, q.pelvisR, q.pelvisI);
  const centro = local(raiz, [q.x, 0, q.z]);
  let alto = MUSLO + PIERNA + TOBILLO - 0.008 + q.y;
  const articulacion = fig.cadera * 0.52;
  for (const p of pies) {
    const c = suma(centro, pel[0], p.l * articulacion);
    const plano = Math.hypot(c[0] - p.tobillo[0], c[2] - p.tobillo[2]);
    const max = (MUSLO + PIERNA) * 0.985;
    alto = Math.min(alto, p.tobillo[1] + Math.sqrt(Math.max(0.05, max * max - plano * plano)) - p.l * pel[0][1] * articulacion);
  }
  const P = [centro[0], alto, centro[2]];

  // Columna curva: la pelvis y el tórax se orientan por separado
  const tor = ejes(q.giro + q.pelvisG + q.toraxG, q.toraxR, q.toraxI);
  const M = suma(P, unidad(entre(pel[1], tor[1], 0.35)), TORSO * 0.5);
  const C = suma(M, tor[1], TORSO * 0.5);
  const columna = (s) => (s <= 0 ? suma(P, pel[1], s * TORSO)
    : s >= 1 ? suma(C, tor[1], (s - 1) * TORSO) : entre(entre(P, M, s), entre(M, C, s), s));

  const izq = [], der = [];
  const cortes = [
    [-0.12, fig.cadera * 0.74, 0.052, -0.012], [0.02, fig.cadera, fig.fondo * 1.18, -0.014],
    [0.2, fig.cadera * 0.93, fig.fondo * 1.06, -0.008], [0.42, fig.cintura, fig.fondo * 0.86, 0.002],
    [0.64, fig.torax, fig.fondo * 1.02, 0.004 + fig.busto * 0.6], [0.8, (fig.torax + fig.hombro) * 0.51, fig.fondo + fig.busto, 0.004 + fig.busto],
    [0.93, fig.hombro * 0.94, 0.044, -0.002], [1.0, fig.hombro * 0.62, 0.036, -0.002], [1.07, 0.031, 0.03, 0],
  ];
  for (const [s, ancho, fondo, z] of cortes) {
    const e = Math.max(0, Math.min(1, s));
    const X = entre(pel[0], tor[0], e), Z = entre(pel[2], tor[2], e);
    const c = PUNTO(suma(columna(s), Z, z));
    const a = PUNTO(columna(s - 0.05)), b = PUNTO(columna(s + 0.05));
    const d = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const nx = -(b[1] - a[1]) / d, ny = (b[0] - a[0]) / d;
    const r = Math.hypot(ancho * X[0], fondo * Z[0]);
    izq.push([c[0] - nx * r, c[1] - ny * r]);
    der.push([c[0] + nx * r, c[1] + ny * r]);
  }
  contorno(camino, [...izq, ...der.reverse()]);

  // Piernas y pies
  const [muslo, pierna] = PERFIL_PIERNA[fig.ropa];
  const rodillas = [];
  for (const p of pies) {
    const cadera = suma(P, pel[0], p.l * articulacion);
    const guia = suma(suma([0, 0.15, 0], p.frente, 1), raiz[0], p.l * 0.08);
    const [rodilla, tobillo] = dosHuesos(cadera, p.tobillo, MUSLO, PIERNA, guia);
    rodillas.push(rodilla);
    const a = PUNTO(cadera), b = PUNTO(rodilla), c = PUNTO(tobillo);
    hueso(camino, a, b, muslo, fig.pierna);
    hueso(camino, b, c, pierna, fig.pierna, !DESCUBIERTA.has(fig.ropa));
    // Pie: talón, empeine y dedos. En el aire, la punta cae un poco
    const cae = p.talon + Math.min(0.6, p.alto * 3);
    const talon = PUNTO(suma(suma(tobillo, p.frente, -0.022), [0, -0.022, 0]));
    const base = PUNTO(suma(suma(tobillo, p.frente, 0.07), [0, -0.022 - 0.055 * cae, 0]));
    const dedos = PUNTO(suma(suma(tobillo, p.frente, 0.112), [0, -0.026 - 0.05 * cae, 0]));
    tubo(camino, [[c[0], c[1], 0.022 * fig.pierna], [(c[0] + base[0]) / 2, (c[1] + base[1]) / 2 - 0.002, 0.021], [...base, 0.022], [...dedos, 0.0165]]);
    tubo(camino, [[...talon, 0.021], [...base, 0.018]]);
  }

  // Brazos y manos
  for (const l of [-1, 1]) {
    const s = l < 0 ? 'I' : 'D';
    const hombro = suma(suma(suma(C, tor[0], l * fig.hombro * 0.93), tor[1], -0.037), tor[1], 0.026 * Math.max(0, q[`mano${s}y`]));
    const m = [q[`mano${s}x`] * l, q[`mano${s}y`], q[`mano${s}z`]];
    const meta = suma(hombro, local(tor, m), ALCANCE);
    const sube = Math.max(0, Math.min(1, m[1] * 1.2 + 0.1));
    const guia = local(tor, [l * (0.55 + 0.75 * sube), -1 + 1.1 * sube, -0.45]);
    const [codo, muneca] = dosHuesos(hombro, meta, BRAZO, ANTEBRAZO, guia);
    const a = PUNTO(hombro), b = PUNTO(codo), c = PUNTO(muneca);
    const k = fig.brazo;
    hueso(camino, a, b, [[-0.04, 0.036], [0.22, 0.036], [0.6, 0.03], [1, 0.024]], k);
    hueso(camino, b, c, [[0, 0.025], [0.25, 0.028], [0.65, 0.021], [1, 0.0155]], k);
    // Axila: el costado y el hombro se estiran juntos al levantar el brazo
    const costado = PUNTO(suma(columna(0.72), tor[0], l * fig.torax * 0.72));
    const alta = [a[0] + (b[0] - a[0]) * 0.36, a[1] + (b[1] - a[1]) * 0.36];
    tubo(camino, [[...costado, 0.026], [(costado[0] + a[0]) / 2, (costado[1] + a[1]) / 2, 0.034], [...alta, 0.026 * k]]);
    // La mano sigue al antebrazo y se quiebra un poco en la muñeca
    const f = unidad([muneca[0] - codo[0], muneca[1] - codo[1], muneca[2] - codo[2]]);
    const quiebre = q[`muneca${s}`];
    const cara = unidad(suma([f[1] * l, -f[0] * l, 0], tor[0], 0.001));
    const d = unidad(suma(f, cara, quiebre));
    const palma = PUNTO(suma(muneca, d, 0.03));
    const abre = q[`abre${s}`];
    tubo(camino, [[...c, 0.0155 * k], [...palma, 0.021 * k]]);
    const dedo = (ang, l2, r) => {
      const v = unidad(suma(d, cara, ang));
      const x = PUNTO(suma(suma(muneca, d, 0.034), cara, ang * 0.022));
      const y = PUNTO(suma(suma(suma(muneca, d, 0.034), cara, ang * 0.022), v, l2));
      tubo(camino, [[...x, r * k * 1.15], [...y, r * k * 0.8]]);
    };
    if (abre > 0.5) for (const [g, z] of [[-0.42, 0.034], [-0.14, 0.041], [0.14, 0.042], [0.42, 0.036]]) dedo(g * abre, z, 0.0066);
    else for (const g of [-0.35, 0, 0.35]) dedo(g * 0.5, 0.017 + 0.02 * abre, 0.0095);
    const pulgar = unidad(suma(d, cara, -1.1));
    tubo(camino, [[...PUNTO(suma(muneca, d, 0.014)), 0.009 * k], [...PUNTO(suma(suma(muneca, d, 0.018), pulgar, 0.034)), 0.0068 * k]]);
  }

  // Cuello y cabeza
  const cab = ejes(q.giro + q.pelvisG + q.toraxG + q.cabezaG, q.toraxR * 0.4 + q.cabezaR, q.toraxI * 0.4 + q.cabezaI);
  const nuca = suma(C, tor[1], 0.012);
  const K = suma(suma(suma(nuca, unidad(entre(tor[1], cab[1], 0.5)), 0.04), cab[1], 0.05), cab[2], 0.008);
  const n0 = PUNTO(nuca), k0 = PUNTO(K);
  tubo(camino, [[...n0, 0.034 * (0.6 + 0.4 * fig.brazo)], [n0[0] + (k0[0] - n0[0]) * 0.5, n0[1] + (k0[1] - n0[1]) * 0.5, 0.0285 * (0.6 + 0.4 * fig.brazo)], [...k0, 0.03]]);

  const perfil = Math.max(-1, Math.min(1, cab[2][0]));  // -1 mira a la izquierda, 1 a la derecha
  const arriba = (() => { const t = PUNTO(suma(K, cab[1], 0.05)); const v = [t[0] - k0[0], t[1] - k0[1]]; const d = Math.hypot(...v) || 1; return [v[0] / d, v[1] / d]; })();
  const enCabeza = (u, v) => [k0[0] + -arriba[1] * u + arriba[0] * v, k0[1] + arriba[0] * u + arriba[1] * v];
  const lados = [-1, 1].map((l) => {
    const cara = Math.max(0, l * perfil), detras = Math.max(0, -l * perfil);
    return [[0.028, 0.066], [0.048 + 0.006 * detras, 0.04], [0.052 + 0.01 * detras, 0.008], [0.05 + 0.02 * cara, -0.006],
      [0.044 + 0.011 * cara - 0.008 * detras, -0.032], [0.033 + 0.018 * cara - 0.016 * detras, -0.056], [0.012 + 0.02 * cara, -0.071]]
      .map(([u, v]) => enCabeza(u * l, v));
  });
  contorno(camino, [enCabeza(0, 0.073), ...lados[1], ...lados[0].reverse()]);
  peinar(camino, fig, memoria, dt, { enCabeza, perfil, n0 });

  if (fig.ropa === 'vestido' || fig.ropa === 'falda') vestir(camino, fig, q, memoria, dt, { P, pel, rodillas });
}

function peinar(camino, fig, memoria, dt, { enCabeza, perfil, n0 }) {
  const s = memoria.pelo ||= {};
  const casco = (r, cae) => contorno(camino, [[-0.056 - 0.006 * perfil, cae], [-0.06 - 0.004 * perfil, 0.03], [-0.038, 0.074], [0, 0.084],
    [0.038, 0.074], [0.06 - 0.004 * perfil, 0.03], [0.056 - 0.006 * perfil, cae], [0, 0.03]].map(([u, v]) => enCabeza(u * r, v * r)));
  switch (fig.pelo) {
    case 'afro':
    case 'rizado': {
      const rizado = fig.pelo === 'rizado';
      const [cx, cy] = enCabeza(-0.012 * perfil, rizado ? 0.012 : 0.028);
      resorte(s, [cx, cy], dt, 160, 13);
      contorno(camino, Array.from({ length: 26 }, (_, i) => {
        const a = (i / 26) * Math.PI * 2, bajo = Math.max(0, Math.sin(a));
        const r = (rizado ? 0.087 + 0.018 * bajo : 0.096 - 0.024 * bajo ** 2) + (i % 2 ? 0.0055 : -0.0045);
        const m = rizado ? 0.75 * bajo : 0.2; // las puntas se mueven más que la raíz
        return [cx + (s.p[0] - cx) * m + Math.cos(a) * r, cy + (s.p[1] - cy) * m + Math.sin(a) * r];
      }));
      break;
    }
    case 'corto': casco(1.0, 0.0); break;
    case 'gorra': {
      casco(1.02, 0.012);
      const f = 0.25 + 0.75 * Math.abs(perfil), l = perfil < 0 ? -1 : 1;
      tubo(camino, [[...enCabeza(-0.03 * l, 0.03), 0.012], [...enCabeza((0.055 + 0.045 * f) * l * (Math.abs(perfil) > 0.15 ? 1 : 0.8), 0.022), 0.008]]);
      if (Math.abs(perfil) < 0.5) tubo(camino, [[...enCabeza(-0.055, 0.02), 0.009], [...enCabeza(0.055, 0.02), 0.009]]);
      break;
    }
    case 'sombrero': {
      casco(0.98, 0.0);
      tubo(camino, [[...enCabeza(-0.128, 0.05), 0.006], [...enCabeza(-0.07, 0.034), 0.0105], [...enCabeza(0, 0.03), 0.012], [...enCabeza(0.07, 0.034), 0.0105], [...enCabeza(0.128, 0.05), 0.006]]);
      contorno(camino, [[-0.064, 0.03], [-0.062, 0.075], [-0.05, 0.112], [-0.018, 0.108], [0, 0.1], [0.018, 0.108], [0.05, 0.112], [0.062, 0.075], [0.064, 0.03]].map(([u, v]) => enCabeza(u, v)));
      break;
    }
    case 'chongo':
      casco(1.0, 0.0);
      circulo(camino, ...enCabeza(-0.022 * perfil, 0.102), 0.034);
      break;
    case 'coleta': {
      casco(1.0, 0.004);
      const [x, y] = enCabeza(-0.05 * perfil + 0.012, 0.062);
      const atras = -0.07 * perfil;
      resorte(s, [x + atras * 1.3 + 0.03, y + 0.17], dt, 75, 6.5);
      const [px, py] = s.p;
      tubo(camino, [[x, y, 0.02], [x + (px - x) * 0.3 + atras * 0.6 + 0.012, y + 0.018, 0.028], [x + (px - x) * 0.75 + atras * 0.3, y + (py - y) * 0.55, 0.027], [px, py, 0.007]]);
      break;
    }
    case 'largo': {
      casco(1.04, -0.02);
      resorte(s, [n0[0] - 0.035 * perfil, n0[1] + 0.1], dt, 90, 8);
      const [px, py] = s.p;
      const izq = enCabeza(-0.058, 0.03), der = enCabeza(0.058, 0.03), top = enCabeza(0, 0.085);
      const lado = (l, borde) => [borde, [(borde[0] + px) / 2 + l * 0.05, (borde[1] + py) / 2], [px + l * 0.055, py - 0.03], [px + l * 0.034, py + 0.014]];
      contorno(camino, [top, ...lado(1, der), [px, py + 0.002], ...lado(-1, izq).reverse()]);
      break;
    }
    default:
  }
}

// Falda: cuelga de la cintura, la abren las rodillas y las vueltas, y se mece con retraso
function vestir(camino, fig, q, memoria, dt, { P, pel, rodillas }) {
  const s = memoria.falda ||= {};
  const larga = fig.ropa === 'falda';
  const caida = larga ? 0.33 : 0.2;
  const a = PUNTO(suma(P, pel[1], 0.09));
  const k = rodillas.map(PUNTO);
  resorte(s, [(a[0] + k[0][0] + k[1][0]) / 3, a[1] + caida], dt, 85, 7);
  const vueltas = dt > 0 && memoria.giro !== undefined ? Math.min(8, Math.abs(q.giro + q.pelvisG - memoria.giro) / dt) : 0;
  memoria.giro = q.giro + q.pelvisG;
  memoria.vuelo = (memoria.vuelo || 0) + (vueltas - (memoria.vuelo || 0)) * (1 - Math.exp(-dt * 6));
  const vuelo = memoria.vuelo * 0.016;
  const [hx, hy0] = s.p;
  const hy = hy0 - vuelo * 0.7;
  const base = (larga ? 0.125 : 0.108) + vuelo;
  const xi = Math.max(hx - base - 0.06, Math.min(hx - base, k[0][0] - 0.05, k[1][0] - 0.05));
  const xd = Math.min(hx + base + 0.06, Math.max(hx + base, k[0][0] + 0.05, k[1][0] + 0.05));
  const c = fig.cintura * 0.95, cad = fig.cadera * 1.04;
  const onda = (i) => 0.007 * Math.sin(i * 2.1 + hx * 30);
  const pts = [[a[0] - c, a[1]], [a[0] - cad, a[1] + 0.085]];
  pts.push([xi, hy - 0.02], [xi + 0.012, hy + 0.012]);
  for (let i = 1; i < 6; i++) pts.push([xi + ((xd - xi) * i) / 6, hy + 0.012 + onda(i)]);
  pts.push([xd - 0.012, hy + 0.012], [xd, hy - 0.02], [a[0] + cad, a[1] + 0.085], [a[0] + c, a[1]]);
  contorno(camino, pts);
}
