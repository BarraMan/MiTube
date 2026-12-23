// Ritmo del tema que suena: envolvente calculada por el servidor (server/ritmo.py),
// localización de los golpes y lectura en cualquier instante. No usa AudioContext:
// en iPhone, conectarlo al reproductor corta el audio con la pantalla bloqueada.
import { ritmoUrl } from '../api.js';

const RETRASO = 0.05;   // el suavizado del servidor retrasa la envolvente
const ESPERAS = [1, 1.5, 2, 3, 5, 5, 8, 8, 12, 12, 15, 15];
const PULSO_LIBRE = 0.6; // segundos por pulso mientras no hay datos

export const N_BANDAS = 7;

const pausa = (s, signal) => new Promise((ok, mal) => {
  const id = setTimeout(ok, s * 1000);
  signal.addEventListener('abort', () => { clearTimeout(id); mal(new Error('cancelado')); }, { once: true });
});

// Devuelve un Ritmo o null si no se puede obtener. Nunca lanza errores.
export async function pedirRitmo(id, signal) {
  try {
    for (const espera of ESPERAS) {
      const res = await fetch(ritmoUrl(id), { signal });
      if (res.status === 200) return new Ritmo(new Uint8Array(await res.arrayBuffer()));
      if (res.status !== 202) return null;
      await pausa(espera, signal);
    }
  } catch { /* tema cambiado o sin conexión */ }
  return null;
}

export class Ritmo {
  constructor(bytes) {
    this.bandas = bytes[0];
    this.hz = bytes[1];
    this.datos = bytes.subarray(2);
    this.n = Math.floor(this.datos.length / this.bandas);
    if (this.bandas !== N_BANDAS || this.hz < 1 || this.n < 4) throw new Error('ritmo no válido');
    this.buscarGolpes();
  }

  get duracion() { return this.n / this.hz; }

  // Valor de una banda (0-1) en el segundo t, interpolado
  banda(b, t) {
    const x = Math.max(0, Math.min(this.n - 1.001, (t + RETRASO) * this.hz));
    const i = Math.floor(x);
    const f = x - i;
    const k = this.bandas;
    return (this.datos[i * k + b] * (1 - f) + this.datos[(i + 1) * k + b] * f) / 255;
  }

  // Golpes: subidas repentinas de energía. Pulso: rejilla regular que mejor las sigue.
  buscarGolpes() {
    const { n, hz, bandas: k, datos: d } = this;
    const PESOS = [1.2, 1.2, 0.7, 0.5, 0.4, 0.35, 0.35];
    const subida = new Float32Array(n);
    let suma = 0;
    for (let i = 1; i < n; i++) {
      let s = 0;
      for (let b = 0; b < k; b++) s += PESOS[b] * Math.max(0, d[i * k + b] - d[(i - 1) * k + b]);
      subida[i] = s / 255;
      suma += subida[i];
    }
    const media = suma / n || 1;
    for (let i = 0; i < n; i++) subida[i] = Math.min(6, subida[i] / media);

    // Tempo: autocorrelación entre 65 y 170 pulsos por minuto, con preferencia por 110
    let periodo = hz * PULSO_LIBRE;
    let mejor = -1;
    const aire = [];
    const min = Math.floor(hz * 60 / 170), max = Math.ceil(hz * 60 / 65);
    const hasta = Math.min(n, hz * 600);
    for (let p = min - 1; p <= max + 1; p++) {
      let s = 0;
      for (let i = p; i < hasta; i++) s += subida[i] * subida[i - p];
      aire[p] = s;
    }
    for (let p = min; p <= max; p++) {
      const preferencia = Math.exp(-0.5 * (Math.log2((p * 110) / (60 * hz)) / 0.8) ** 2);
      const v = (aire[p] + 0.5 * (aire[p - 1] + aire[p + 1])) * preferencia;
      if (v > mejor) {
        mejor = v;
        // Ajuste fino entre muestras
        const den = aire[p - 1] - 2 * aire[p] + aire[p + 1];
        periodo = p + (den < 0 ? Math.max(-0.5, Math.min(0.5, 0.5 * (aire[p - 1] - aire[p + 1]) / den)) : 0);
      }
    }

    // Pulsos: la cadena de instantes con más energía cuya separación se aleja menos del periodo
    const puntos = new Float32Array(n);
    const previo = new Int32Array(n).fill(-1);
    const a = Math.round(periodo * 0.6), z = Math.round(periodo * 1.6);
    const costo = [];
    for (let s = a; s <= z; s++) costo[s] = 60 * Math.log(s / periodo) ** 2;
    for (let i = 0; i < n; i++) {
      let top = 0;
      for (let s = a; s <= z && s <= i; s++) {
        const v = puntos[i - s] - costo[s];
        if (v > top) { top = v; previo[i] = i - s; }
      }
      puntos[i] = subida[i] + top;
    }
    let fin = n - 1;
    for (let i = Math.max(0, n - z); i < n; i++) if (puntos[i] > puntos[fin]) fin = i;
    const pulsos = [];
    for (let i = fin; i >= 0; i = previo[i]) pulsos.push(i / hz - RETRASO);
    this.pulsos = pulsos.reverse();
    this.periodo = periodo / hz;

    this.golpes = [];
    this.fuerzas = [];
    for (let i = 1; i < n - 1; i++) {
      const v = subida[i] + subida[i - 1];
      if (v < 3 || subida[i] < subida[i - 1] || subida[i] < subida[i + 1]) continue;
      const t = i / hz - RETRASO;
      if (this.golpes.length && t - this.golpes.at(-1) < 0.16) continue;
      this.golpes.push(t);
      this.fuerzas.push(Math.min(1, 0.35 + v / 12));
    }
  }

  // Pulso continuo: 12.5 = a la mitad entre los pulsos 12 y 13
  compas(t) {
    const p = this.pulsos;
    if (p.length < 2) return t / this.periodo;
    if (t <= p[0]) return (t - p[0]) / this.periodo;
    if (t >= p.at(-1)) return p.length - 1 + (t - p.at(-1)) / this.periodo;
    const i = buscar(p, t);
    return i + (t - p[i]) / (p[i + 1] - p[i]);
  }

  golpe(t) {
    const i = buscar(this.golpes, t);
    if (i < 0) return 0;
    return this.fuerzas[i] * Math.exp(-(t - this.golpes[i]) * 5.5);
  }
}

// Índice del último elemento <= t, o -1
function buscar(lista, t) {
  let a = 0, b = lista.length;
  while (a < b) {
    const m = (a + b) >> 1;
    if (lista[m] <= t) a = m + 1; else b = m;
  }
  return a - 1;
}

// Movimiento suave mientras no hay datos
const libre = {
  periodo: PULSO_LIBRE,
  banda: (b, t) => 0.26 + 0.12 * Math.sin(t * (0.7 + b * 0.23) + b * 1.9) + 0.06 * Math.sin(t * 2.3 + b),
  compas: (t) => t / PULSO_LIBRE,
  golpe: () => 0,
};

// Lo que reciben las animaciones en cada cuadro. `mezcla` (0-1) pasa del movimiento
// suave al ritmo real sin saltos.
export class Lector {
  constructor() {
    this.ritmo = null;
    this.mezcla = 0;
    this.bandas = new Float32Array(N_BANDAS);
    this.energia = 0.25;
  }

  usar(ritmo) { this.ritmo = ritmo; this.mezcla = 0; }

  fuente(t) { return this.ritmo && t < this.ritmo.duracion ? this.ritmo : null; }

  // Banda en otro instante: las ondas y estelas muestran lo que sonó hace un momento
  banda(b, t) {
    const r = this.fuente(t);
    const base = libre.banda(b, t);
    return r ? base + (r.banda(b, t) - base) * this.mezcla : base;
  }

  leer(t, dt) {
    const r = this.fuente(t);
    this.mezcla = r ? Math.min(1, this.mezcla + dt / 1.2) : 0;
    const v = this.bandas;
    let suma = 0;
    for (let b = 0; b < N_BANDAS; b++) {
      const x = this.banda(b, t);
      // Sube de inmediato y baja con calma
      v[b] = x > v[b] ? x + (v[b] - x) * Math.exp(-dt * 40) : x + (v[b] - x) * Math.exp(-dt * 11);
      suma += x;
    }
    this.energia += (suma / N_BANDAS - this.energia) * (1 - Math.exp(-dt * 1.5));
    const f = r || libre;
    return {
      t, dt, bandas: v, energia: this.energia,
      graves: (v[0] + v[1]) / 2, medios: (v[2] + v[3] + v[4]) / 3, agudos: (v[5] + v[6]) / 2,
      golpe: r ? r.golpe(t) * this.mezcla : 0,
      compas: f.compas(t), periodo: f.periodo,
      banda: (b, s) => this.banda(b, s),
    };
  }
}
