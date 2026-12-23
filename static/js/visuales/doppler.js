// Doppler: focos que viajan mientras emiten ondas. Como en el efecto real, los frentes
// se aprietan hacia donde avanza el foco y se separan detrás. Cada onda conserva la
// fuerza de la música en el instante en que salió.
import { mezclar, rgba } from './color.js';

const TAU = Math.PI * 2;

export function crear({ azar, ligera }) {
  const focos = Array.from({ length: 3 }, (_, i) => ({
    a: azar() * TAU, b: azar() * TAU,
    vx: (0.34 + azar() * 0.14) * (i % 2 ? 1 : -1), vy: 0.46 + azar() * 0.2,
    rx: 0.32 + azar() * 0.08, ry: 0.26 + azar() * 0.1,
    grave: [0, 2, 5][i],
  }));
  const POR_FOCO = ligera ? 17 : 24;

  return {
    tipo: '2d',
    dibujar(ctx, f) {
      const { w, h, paleta } = f;
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = rgba(mezclar([7, 8, 14], paleta[1], 0.07 + 0.08 * f.golpe));
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = 'lighter';
      const lado = Math.hypot(w, h);
      const veloz = lado * 0.3;           // avance de las ondas por segundo
      const cada = Math.max(0.09, Math.min(0.2, f.periodo / 4));
      const lugar = (q, t) => [w * (0.5 + q.rx * Math.sin(q.a + t * q.vx * 2.2)), h * (0.5 + q.ry * Math.sin(q.b + t * q.vy * 2.2))];
      focos.forEach((q, i) => {
        const color = paleta[i];
        const primera = Math.floor(f.t / cada);
        for (let k = 0; k < POR_FOCO; k++) {
          const salida = (primera - k) * cada;
          const edad = f.t - salida;
          const vida = edad / (POR_FOCO * cada);
          const fuerza = f.banda(q.grave, Math.max(0, salida));
          const [x, y] = lugar(q, salida);
          // Los golpes empujan todos los frentes hacia afuera y los sueltan
          const r = veloz * edad * (1 + 0.16 * f.golpe * (1 - vida));
          const luz = (1 - vida) ** 1.3 * (0.1 + 0.9 * fuerza ** 1.5);
          ctx.beginPath();
          ctx.arc(x, y, Math.max(0.5, r), 0, TAU);
          if (fuerza > 0.45) {
            ctx.strokeStyle = rgba(color, luz * 0.22);
            ctx.lineWidth = (lado / 130) * (1 + 2.4 * fuerza);
            ctx.stroke();
          }
          ctx.strokeStyle = rgba(mezclar(color, [255, 255, 255], 0.35 * fuerza), luz);
          ctx.lineWidth = Math.max(1, (lado / 620) * (0.7 + 2.3 * fuerza));
          ctx.stroke();
        }
        const [x, y] = lugar(q, f.t);
        const r = lado * (0.02 + 0.045 * f.bandas[q.grave]);
        const brillo = ctx.createRadialGradient(x, y, 0, x, y, r);
        brillo.addColorStop(0, rgba(mezclar(color, [255, 255, 255], 0.7), 0.95));
        brillo.addColorStop(0.3, rgba(color, 0.55));
        brillo.addColorStop(1, rgba(color, 0));
        ctx.fillStyle = brillo;
        ctx.fillRect(x - r, y - r, r * 2, r * 2);
      });
    },
  };
}
