// Espectrógrafo: arco de frecuencias que nace del borde de la carátula y llega hasta
// las orillas, con el eco de lo que sonó hace un instante detrás.
import { mezclar, rgba } from './color.js';

const TAU = Math.PI * 2;

export function crear({ azar }) {
  const alReves = azar() < 0.5;
  let barras = [];
  let medida = '';

  // Geometría de cada barra: solo cambia con el tamaño
  function preparar(w, h, caja) {
    const clave = `${w}x${h}x${caja}`;
    if (clave === medida) return;
    medida = clave;
    const n = Math.max(72, Math.min(168, Math.round((w + h) / 9 / 4) * 4));
    barras = [];
    for (let i = 0; i < n; i++) {
      const a = ((i + 0.5) / n) * TAU - Math.PI / 2;
      const x = Math.cos(a), y = Math.sin(a);
      // Contorno entre cuadrado y círculo, para seguir la forma de la carátula
      const r0 = (caja * 1.1) / (Math.abs(x) ** 5 + Math.abs(y) ** 5) ** 0.2;
      const orilla = Math.min((w / 2) / Math.max(1e-6, Math.abs(x)), (h / 2) / Math.max(1e-6, Math.abs(y)));
      let u = Math.abs(((i + 0.5) / n) * 2 - 1); // simétrico: 0 abajo, 1 arriba
      if (alReves) u = 1 - u;
      barras.push({ x, y, r0, largo: Math.max(caja * 0.25, orilla - r0), u, tono: (i / n) * 4 });
    }
  }

  // Espectro continuo a partir de las siete bandas
  const nivel = (leer, u) => {
    const x = Math.min(5.999, u * 6);
    const b = Math.floor(x);
    const f = x - b;
    const s = f * f * (3 - 2 * f);
    return leer(b) * (1 - s) + leer(b + 1) * s;
  };

  return {
    tipo: '2d',
    dibujar(ctx, f) {
      const { w, h, caja, paleta } = f;
      preparar(w, h, caja);
      ctx.globalCompositeOperation = 'source-over';
      const fondo = ctx.createRadialGradient(w / 2, h / 2, caja * 0.6, w / 2, h / 2, w * 0.62);
      fondo.addColorStop(0, rgba(mezclar([11, 11, 16], paleta[0], 0.24 + 0.22 * f.golpe)));
      fondo.addColorStop(1, 'rgb(9,9,14)');
      ctx.fillStyle = fondo;
      ctx.fillRect(0, 0, w, h);
      ctx.save();
      ctx.translate(w / 2, h / 2);
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineJoin = 'round';

      // Ecos: el contorno del espectro en instantes anteriores, cada vez más lejos
      for (let e = 5; e >= 1; e--) {
        const antes = Math.max(0, f.t - e * 0.13);
        const valores = Array.from({ length: 7 }, (_, b) => f.banda(b, antes));
        ctx.beginPath();
        for (const b of barras) {
          const r = b.r0 + b.largo * (0.1 + 0.55 * nivel((k) => valores[k], b.u) + e * 0.075);
          ctx.lineTo(b.x * r, b.y * r);
        }
        ctx.closePath();
        ctx.strokeStyle = rgba(paleta[e % 4], 0.34 - e * 0.05);
        ctx.lineWidth = Math.max(1, w / 700);
        ctx.stroke();
      }

      const grueso = Math.max(2, ((w + h) / barras.length) * 0.42);
      ctx.lineCap = 'round';
      for (const b of barras) {
        const v = nivel((k) => f.bandas[k], b.u);
        const rizo = 0.82 + 0.18 * Math.sin(b.tono * 9 + f.t * 2.4);
        const largo = b.largo * Math.min(0.96, 0.03 + 0.86 * v ** 1.35 * rizo + 0.05 * f.golpe);
        const giro = (b.tono + f.t * 0.05) % 4;
        const i = Math.floor(giro);
        const c = mezclar(paleta[i], paleta[(i + 1) % 4], giro - i);
        const x0 = b.x * b.r0, y0 = b.y * b.r0;
        const x1 = b.x * (b.r0 + largo), y1 = b.y * (b.r0 + largo);
        ctx.strokeStyle = rgba(c, 0.2);
        ctx.lineWidth = grueso * 2.1;
        ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
        ctx.strokeStyle = rgba(mezclar(c, [255, 255, 255], 0.3 * v), 0.95);
        ctx.lineWidth = grueso;
        ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      }
      ctx.restore();
    },
  };
}
