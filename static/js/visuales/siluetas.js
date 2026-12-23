// Siluetas bailando: personas a contraluz en una pista, con luces que siguen la música.
import { Bailarin, RUTINAS } from './baile.js';
import { mezclar, rgba } from './color.js';
import { FIGURAS, trazar } from './cuerpo.js';

export function crear({ azar }) {
  const reparto = [...FIGURAS].map((f) => [azar(), f]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  let grupo = [];
  let medida = '';
  let frase = null;
  let coro = null;

  // Cuántas personas caben y dónde: al frente a los lados de la carátula, otras al fondo
  function acomodar(w, h, caja) {
    const clave = `${w}x${h}x${Math.round(caja)}`;
    if (clave === medida) return;
    medida = clave;
    const lado = w / 2 - caja;
    const alto = Math.min(h * 0.86, lado * 1.75);
    const lugares = [[-1, 0.5, 0], [1, 0.5, 0.06]];
    if (lado > alto * 0.62) lugares.push([-1, 0.93, 0.62], [1, 0.95, 0.55], [1, 0.03, 0.8], [-1, 0.05, 0.74]);
    else lugares.push([-1, 0.02, 0.85], [1, 0.04, 0.8]);
    const anterior = grupo;
    grupo = lugares.map(([s, x, fondo], i) => ({
      fig: reparto[i % reparto.length], fondo,
      x: w / 2 + s * (caja + lado * x), piso: h * (0.965 - 0.14 * fondo), alto: alto * (1 - 0.32 * fondo),
      baile: anterior[i]?.baile || new Bailarin(azar, s < 0), memoria: {},
    })).sort((a, b) => b.fondo - a.fondo);
  }

  function escenario(ctx, f) {
    const { w, h, paleta } = f;
    const luz = 0.42 + 0.3 * f.energia + 0.3 * f.golpe;
    ctx.globalCompositeOperation = 'source-over';
    const cielo = ctx.createLinearGradient(0, 0, 0, h);
    cielo.addColorStop(0, rgba(mezclar([9, 9, 18], paleta[1], 0.2)));
    cielo.addColorStop(0.8, rgba(mezclar([14, 12, 22], paleta[0], 0.5 + 0.2 * f.golpe)));
    cielo.addColorStop(0.81, rgba(mezclar([10, 9, 16], paleta[0], 0.34)));
    cielo.addColorStop(1, rgba(mezclar([8, 8, 14], paleta[0], 0.16)));
    ctx.fillStyle = cielo;
    ctx.fillRect(0, 0, w, h);
    ctx.globalCompositeOperation = 'lighter';
    // Contraluz detrás de cada lado de la pista
    for (const [x, c, b] of [[0.17, 0, 0], [0.83, 2, 1], [0.5, 1, 3]]) {
      const r = h * (0.62 + 0.25 * f.bandas[b]);
      const g = ctx.createRadialGradient(w * x, h * 0.55, 0, w * x, h * 0.55, r);
      g.addColorStop(0, rgba(mezclar(paleta[c], [255, 255, 255], 0.35), 0.85 * luz));
      g.addColorStop(0.45, rgba(paleta[c], 0.42 * luz));
      g.addColorStop(1, rgba(paleta[c], 0));
      ctx.fillStyle = g;
      ctx.fillRect(w * x - r, h * 0.55 - r, r * 2, r * 2);
    }
    // Reflectores que barren la pista cada dos compases
    for (let i = 0; i < 6; i++) {
      const x = w * (0.04 + 0.184 * i);
      const a = 0.42 * Math.sin((f.compas * Math.PI) / 8 + i * 1.25);
      const l = h * 1.25, ancho = 0.085 + 0.02 * f.golpe;
      const g = ctx.createLinearGradient(x, 0, x + Math.sin(a) * l, l);
      g.addColorStop(0, rgba(mezclar(paleta[i % 4], [255, 255, 255], 0.4), 0.3 * luz + 0.25 * f.golpe));
      g.addColorStop(1, rgba(paleta[i % 4], 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(x - h * 0.008, -2);
      ctx.lineTo(x + h * 0.008, -2);
      ctx.lineTo(x + Math.sin(a + ancho) * l, Math.cos(a + ancho) * l);
      ctx.lineTo(x + Math.sin(a - ancho) * l, Math.cos(a - ancho) * l);
      ctx.fill();
    }
    ctx.globalCompositeOperation = 'source-over';
  }

  return {
    tipo: '2d',
    dibujar(ctx, f) {
      const { w, h, caja, paleta } = f;
      acomodar(w, h, caja);
      escenario(ctx, f);
      // Con tempo muy rápido se baila a la mitad, como lo haría cualquiera
      const compas = f.periodo < 0.43 ? f.compas / 2 : f.compas;
      const actual = Math.floor(compas / 8);
      if (actual !== frase) { // a veces todos coinciden en el mismo paso
        frase = actual;
        const nombres = Object.keys(RUTINAS);
        coro = azar() < 0.3 ? nombres[Math.floor(azar() * nombres.length)] : null;
      }
      const brio = 0.62 + 0.75 * f.energia + 0.2 * f.golpe;
      for (const g of grupo) {
        const pose = g.baile.mover(compas + (0.045 / f.periodo), brio, f.dt, coro);
        const e = g.alto * g.fig.talla;
        const cuerpo = new Path2D();
        trazar(cuerpo, g.fig, pose, g.memoria, f.dt);
        // A contraluz la sombra cae hacia el público
        ctx.setTransform(e, 0, e * 0.12 * Math.sign(g.x - w / 2), -e * 0.3, g.x, g.piso);
        ctx.fillStyle = 'rgba(4,4,9,0.34)';
        ctx.fill(cuerpo);
        ctx.setTransform(e, 0, 0, e, g.x, g.piso);
        // Filo de luz: el trazo asoma por fuera del relleno
        const tono = paleta[g.x < w / 2 ? 0 : 2];
        const filo = ctx.createLinearGradient(0, -1.02, 0, 0);
        filo.addColorStop(0, rgba(mezclar(tono, [255, 255, 255], 0.65), 0.9));
        filo.addColorStop(0.6, rgba(tono, 0.55));
        filo.addColorStop(1, rgba(tono, 0.1));
        ctx.strokeStyle = filo;
        ctx.lineWidth = (0.007 + 0.006 * f.golpe) * (1 - 0.4 * g.fondo);
        ctx.lineJoin = 'round';
        ctx.stroke(cuerpo);
        ctx.fillStyle = rgba(mezclar([7, 6, 12], tono, 0.02 + 0.28 * g.fondo));
        ctx.fill(cuerpo);
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    },
  };
}
