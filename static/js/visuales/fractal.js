// Fractal: conjunto de Julia visto en un caleidoscopio. La constante recorre una órbita
// cuya velocidad y radio dependen de la música.
import { mezclar, rgba } from './color.js';
import { coloresGL, crearShader } from './gl.js';

const TAU = Math.PI * 2;
const RICO = 15; // iteraciones medias por debajo de las cuales el dibujo se ve vacío

const SHADER = `
uniform vec2 tam; uniform vec2 c; uniform vec3 color[4];
uniform float giro, zoom, pulso, brillo, corrida, caras, vista;
vec3 tono(float x) {
  x = fract(x) * 4.0;
  vec3 a = mix(color[0], color[1], smoothstep(0.0, 1.0, x));
  a = mix(a, color[2], smoothstep(1.0, 2.0, x));
  a = mix(a, color[3], smoothstep(2.0, 3.0, x));
  return mix(a, color[0], smoothstep(3.0, 4.0, x));
}
void main() {
  vec2 p = (gl_FragCoord.xy * 2.0 - tam) / tam.y;
  float r = length(p);
  float ang = atan(p.y, p.x) + giro;
  float cara = 6.2831853 / caras;
  ang = abs(mod(ang, cara) - cara * 0.5);
  float anillo = 1.0 - abs(1.0 - mod(r * zoom * 0.8, 2.0)); // el dibujo se refleja hacia afuera
  ang += vista;
  vec2 z = (0.06 + anillo * 0.8) * vec2(cos(ang), sin(ang));
  float n = 0.0, trampa = 10.0, d = dot(z, z);
  for (int i = 0; i < 44; i++) {
    if (d > 40.0) break;
    z = vec2(z.x * z.x - z.y * z.y, 2.0 * z.x * z.y) + c;
    d = dot(z, z);
    trampa = min(trampa, abs(z.x * z.y) + 0.12 * abs(length(z) - 0.75));
    n += 1.0;
  }
  float suave = d > 40.0 ? n - log2(log2(max(d, 4.1)) * 0.5) : 44.0;
  float hilo = exp(-trampa * (26.0 - 10.0 * pulso));
  vec3 col = tono(suave * 0.055 + corrida + r * 0.05) * (0.16 + 0.8 * smoothstep(1.0, 12.0, suave)) * (1.0 - 0.55 * step(43.5, suave));
  col += tono(corrida + 0.45 + suave * 0.02) * hilo * (0.55 + 0.7 * pulso);
  col += vec3(1.0) * pow(hilo, 6.0) * 0.3;
  col *= brillo * (1.12 - 0.22 * r);
  gl_FragColor = vec4(col / (1.0 + 0.28 * col), 1.0);
}`;

// Escape del punto crítico para la constante c: iteraciones (continuas) y dirección en la
// que disminuyen. Fuera del conjunto de Mandelbrot el Julia tiene detalle en todas partes;
// dentro queda una mancha lisa.
function escape([cx, cy]) {
  let x = 0, y = 0, dx = 0, dy = 0;
  for (let n = 0; n < 120; n++) {
    [dx, dy] = [2 * (x * dx - y * dy) + 1, 2 * (x * dy + y * dx)];
    [x, y] = [x * x - y * y + cx, 2 * x * y + cy];
    const d = x * x + y * y;
    if (d > 1e6) {
      const gx = x * dx + y * dy, gy = y * dx - x * dy, g = Math.hypot(gx, gy);
      return { n: n + 1 - Math.log2(Math.log(d) / 2), ux: gx / g, uy: gy / g, cerca: (d * Math.log(d)) / (2 * g) };
    }
  }
  return null;
}

// Riqueza del dibujo en la porción que ve el caleidoscopio: iteraciones de escape medias
function detalle([cx, cy], caras, vista) {
  let suma = 0;
  for (let i = 0; i < 6; i++) {
    for (let j = 0; j < 6; j++) {
      const a = (i / 5) * (Math.PI / caras) + vista, r = 0.1 + j * 0.15;
      let x = r * Math.cos(a), y = r * Math.sin(a), n = 0;
      while (n < 24 && x * x + y * y < 40) { [x, y] = [x * x - y * y + cx, 2 * x * y + cy]; n++; }
      suma += n;
    }
  }
  return suma / 36;
}

// Recorre el borde del conjunto de Mandelbrot por fuera, a `nivel` iteraciones de escape
class Recorrido {
  constructor(azar) {
    const partidas = [[-0.76, 0.14], [-0.4, 0.62], [0.36, 0.36], [-0.16, 0.9]];
    this.c = [...partidas[Math.floor(azar() * partidas.length)]];
    this.sentido = azar() < 0.5 ? 1 : -1;
    this.falta = 0;    // cuánto acercarse al borde para que no se vacíe el dibujo
    this.riqueza = 99;
    this.vista = 0;    // hacia dónde mira el caleidoscopio y a qué velocidad gira
    this.giro = this.rumbo = 0.045 * this.sentido;
  }

  // Al empezar, la dirección con más dibujo
  orientar(caras) {
    const angulos = Array.from({ length: 16 }, (_, i) => (i * Math.PI) / 16);
    const riqueza = angulos.map((a) => detalle(this.c, caras, a));
    this.vista = angulos[riqueza.indexOf(Math.max(...riqueza))];
  }

  // Si el dibujo se vacía: volver por donde vino, acercarse al borde y girar hacia lo más rico
  vigilar(caras) {
    const d = detalle(this.c, caras, this.vista);
    if (d < RICO && d < this.riqueza - 0.05) this.sentido *= -1;
    this.riqueza = d;
    this.falta = Math.max(0, Math.min(14, this.falta + (RICO - d) * 0.5));
    if (d > RICO) { this.rumbo = Math.sign(this.rumbo) * 0.045; return; }
    const lado = detalle(this.c, caras, this.vista + 0.2) > detalle(this.c, caras, this.vista - 0.2) ? 1 : -1;
    this.rumbo = lado * Math.min(0.3, 0.045 + (RICO - d) * 0.05);
  }

  mirar(dt) {
    this.giro += (this.rumbo - this.giro) * (1 - Math.exp(-dt * 2));
    return (this.vista += this.giro * dt);
  }

  avanzar(largo, nivel) {
    const { c } = this;
    for (let k = 0; k < 3; k++) {
      const e = escape(c);
      if (!e) { c[0] *= 1.02; c[1] = c[1] * 1.02 + 0.002; continue; } // cayó dentro: salir
      // Hacia el nivel buscado, sin pasar de una parte de la distancia al borde
      const radial = Math.max(-0.3, Math.min(0.3, (e.n - nivel - this.falta) * 0.2)) * e.cerca;
      const l = Math.min(largo / 3, e.cerca * 0.5) * this.sentido;
      c[0] += e.ux * radial - e.uy * l;
      c[1] += e.uy * radial + e.ux * l;
    }
    return c;
  }
}

export function crear({ azar, webgl }) {
  const inicio = azar() * TAU;
  const caras = [6, 8, 10][Math.floor(azar() * 3)];
  const camino = new Recorrido(azar);
  for (let k = 0; k < 40; k++) camino.avanzar(0, 17);
  camino.orientar(caras);
  let revision = 0;
  let fase = inicio;
  let zoom = 1.1;

  // Avance común a las dos versiones: rápido con la energía, con un empujón en cada golpe
  function avanzar(f) {
    fase += f.dt * (0.09 + 0.3 * f.energia + 0.5 * f.golpe);
    zoom += (1.16 - 0.24 * f.graves - 0.1 * f.golpe - zoom) * (1 - Math.exp(-f.dt * 7));
  }

  if (webgl) {
    let gl;
    return {
      tipo: 'webgl',
      iniciar(lienzo) { gl = crearShader(lienzo, SHADER); },
      dibujar(_, f) {
        avanzar(f);
        if ((revision += f.dt) > 0.5) { revision = 0; camino.vigilar(caras); }
        const c = camino.avanzar(f.dt * (0.02 + 0.05 * f.energia + 0.09 * f.golpe), 18 - 3 * f.graves);
        gl.dibujar({
          tam: [f.w, f.h], c, zoom, caras, giro: f.t * 0.07 + inicio, vista: camino.mirar(f.dt), pulso: f.golpe,
          brillo: 0.8 + 0.5 * f.energia + 0.3 * f.golpe, corrida: f.t * 0.025 + 0.12 * f.medios,
          'color[0]': coloresGL(f.paleta),
        });
      },
      liberar() { gl?.liberar(); },
    };
  }

  // Sin WebGL: árbol fractal en el mismo caleidoscopio
  return {
    tipo: '2d',
    dibujar(ctx, f) {
      const { w, h, paleta } = f;
      avanzar(f);
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = rgba(mezclar([8, 8, 13], paleta[0], 0.1 + 0.12 * f.golpe));
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = 'lighter';
      const abre = 0.5 + 0.35 * Math.sin(fase) + 0.25 * f.graves;
      const niveles = Array.from({ length: 7 }, () => new Path2D());
      const rama = (x, y, a, largo, n) => {
        const x1 = x + Math.cos(a) * largo, y1 = y + Math.sin(a) * largo;
        niveles[n].moveTo(x, y);
        niveles[n].lineTo(x1, y1);
        if (n < 6) {
          rama(x1, y1, a + abre, largo * 0.72, n + 1);
          rama(x1, y1, a - abre * 0.8, largo * 0.68, n + 1);
        }
      };
      rama(0, 0, 0, (Math.hypot(w, h) * 0.17) / zoom, 0);
      for (let k = 0; k < caras; k++) {
        for (const lado of [1, -1]) {
          const a = (k / caras) * TAU + f.t * 0.07;
          ctx.setTransform(Math.cos(a), Math.sin(a), -Math.sin(a) * lado, Math.cos(a) * lado, w / 2, h / 2);
          niveles.forEach((p, n) => {
            ctx.strokeStyle = rgba(paleta[n % 4], 0.3 + 0.35 * f.bandas[n]);
            ctx.lineWidth = Math.max(1, (h / 130) * (1 - n * 0.12) * (0.6 + f.bandas[n]));
            ctx.stroke(p);
          });
        }
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    },
  };
}
