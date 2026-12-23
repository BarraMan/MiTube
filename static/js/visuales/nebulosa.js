// Nebulosa: nubes de gas en dos profundidades y estrellas que se acercan.
import { mezclar, rgba } from './color.js';
import { coloresGL, crearShader } from './gl.js';

const TAU = Math.PI * 2;

const SHADER = `
uniform vec2 tam; uniform vec3 color[4];
uniform float t, viaje, graves, medios, agudos, pulso;
float azar(vec2 p) { p = fract(p * vec2(123.34, 345.45)); p += dot(p, p + 34.345); return fract(p.x * p.y); }
float ruido(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(azar(i), azar(i + vec2(1, 0)), f.x), mix(azar(i + vec2(0, 1)), azar(i + vec2(1, 1)), f.x), f.y);
}
float nube(vec2 p) {
  float s = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++) { s += a * ruido(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 7.3; a *= 0.5; }
  return s;
}
float estrellas(vec2 p, float escala, float corte) {
  p *= escala;
  vec2 celda = floor(p), q = fract(p) - 0.5;
  float n = azar(celda);
  vec2 lugar = (vec2(azar(celda + 3.1), azar(celda + 8.7)) - 0.5) * 0.7;
  float d = length(q - lugar);
  float late = 0.6 + 0.4 * sin(t * (2.0 + 5.0 * n) + n * 40.0);
  return step(corte, n) * late * (exp(-d * d * 420.0) + 0.24 * exp(-d * 15.0)) * smoothstep(0.5, 0.3, d);
}
void main() {
  vec2 p = (gl_FragCoord.xy * 2.0 - tam) / tam.y;
  float r = length(p);
  vec2 q = p * (0.95 - 0.09 * pulso);
  vec2 dobla = vec2(nube(q * 1.1 + t * 0.05), nube(q * 1.1 - t * 0.04 + 5.2));
  float lejos = nube(q * 0.9 + dobla * 1.7 + vec2(t * 0.03, viaje * 0.12));
  float cerca = nube(q * 1.7 - dobla * 2.3 + vec2(viaje * 0.2, -t * 0.05) + 11.0);
  vec3 col = vec3(0.012, 0.012, 0.03);
  col += color[0] * pow(smoothstep(0.32, 0.82, lejos), 1.4) * (0.5 + 1.0 * graves);
  col += color[1] * pow(smoothstep(0.42, 0.86, cerca), 1.5) * (0.45 + 1.1 * medios);
  col += color[2] * pow(smoothstep(0.45, 0.8, dobla.x), 2.0) * (0.3 + 0.7 * pulso);
  col += color[3] * smoothstep(0.52, 0.8, dobla.y) * smoothstep(0.4, 0.7, cerca) * 0.7;
  col *= 0.55 + 0.75 * smoothstep(0.62, 0.3, abs(lejos - cerca)) ;
  col += (color[0] * 0.6 + 0.12) * exp(-r * 1.7) * (0.1 + 0.55 * pulso);
  for (int i = 0; i < 3; i++) {
    float z = fract(viaje * 0.11 + float(i) / 3.0);
    float luz = smoothstep(0.0, 0.25, z) * smoothstep(1.0, 0.75, z);
    vec3 blanca = mix(vec3(1.0), color[i], 0.35);
    col += blanca * estrellas(p + float(i) * 13.7, mix(11.0, 2.4, z), 0.62) * luz * (0.7 + 1.3 * agudos);
  }
  gl_FragColor = vec4(col / (1.0 + 0.35 * col), 1.0);
}`;

export function crear({ azar, ligera, webgl }) {
  const inicio = azar() * 40;
  let viaje = inicio;
  const avanzar = (f) => { viaje += f.dt * (0.35 + 1.1 * f.energia + 1.6 * f.golpe); };

  if (webgl) {
    let gl;
    return {
      tipo: 'webgl',
      iniciar(lienzo) { gl = crearShader(lienzo, SHADER); },
      dibujar(_, f) {
        avanzar(f);
        gl.dibujar({
          tam: [f.w, f.h], t: (f.t + inicio) % 3000, viaje, graves: f.graves, medios: f.medios, agudos: f.agudos,
          pulso: f.golpe, 'color[0]': coloresGL(f.paleta),
        });
      },
      liberar() { gl?.liberar(); },
    };
  }

  // Sin WebGL: nubes de degradados y partículas con perspectiva
  const nubes = Array.from({ length: 9 }, (_, i) => ({
    a: azar() * TAU, r: 0.1 + azar() * 0.42, v: (azar() - 0.5) * 0.16, tam: 0.32 + azar() * 0.34, c: i % 4, b: i % 7,
  }));
  const puntos = Array.from({ length: ligera ? 90 : 170 }, () => ({ x: azar() * 2 - 1, y: azar() * 2 - 1, z: azar(), c: Math.floor(azar() * 4) }));
  return {
    tipo: '2d',
    dibujar(ctx, f) {
      const { w, h, paleta } = f;
      avanzar(f);
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = 'rgb(6,6,13)';
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = 'lighter';
      for (const q of nubes) {
        const a = q.a + viaje * q.v;
        const x = w * (0.5 + Math.cos(a) * q.r), y = h * (0.5 + Math.sin(a * 1.3) * q.r);
        const r = Math.max(w, h) * q.tam * (0.8 + 0.3 * f.bandas[q.b]);
        const g = ctx.createRadialGradient(x, y, 0, x, y, r);
        g.addColorStop(0, rgba(paleta[q.c], 0.2 + 0.26 * f.bandas[q.b]));
        g.addColorStop(0.5, rgba(paleta[q.c], 0.08));
        g.addColorStop(1, rgba(paleta[q.c], 0));
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, w, h);
      }
      for (const p of puntos) {
        const z = 1 - ((p.z + viaje * 0.11) % 1);
        const x = w / 2 + (p.x / (z + 0.12)) * w * 0.3, y = h / 2 + (p.y / (z + 0.12)) * h * 0.3;
        if (x < 0 || y < 0 || x > w || y > h) continue;
        ctx.fillStyle = rgba(mezclar(paleta[p.c], [255, 255, 255], 0.55), Math.min(1, (1 - z) * 1.5) * (0.5 + 0.5 * f.agudos));
        ctx.beginPath();
        ctx.arc(x, y, Math.max(0.6, (h / 300) * (1.4 - z) * (1 + f.golpe)), 0, TAU);
        ctx.fill();
      }
    },
  };
}
