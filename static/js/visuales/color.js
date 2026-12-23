// Colores de las animaciones, tomados de la carátula.

export const COLORES_BASE = [[255, 61, 110], [31, 182, 255], [255, 159, 90], [166, 120, 255]];

export const rgba = (c, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
export const mezclar = (a, b, t) => [0, 1, 2].map((i) => a[i] + (b[i] - a[i]) * t);

function aHsl([r, g, b]) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  const l = (max + min) / 2;
  if (!d) return [0, 0, l];
  const h = max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, d / (1 - Math.abs(2 * l - 1)), l];
}

function deHsl(h, s, l) {
  const f = (n) => {
    const k = (n + h / 30) % 12;
    return 255 * (l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1)));
  };
  return [f(0), f(8), f(4)];
}

const distancia = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

// Cuatro colores visibles sobre fondo oscuro, del más presente al menos presente
export function paletaDe(img) {
  try {
    const lado = 40;
    const lienzo = document.createElement('canvas');
    lienzo.width = lienzo.height = lado;
    const ctx = lienzo.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, lado, lado);
    const px = ctx.getImageData(0, 0, lado, lado).data;
    const tonos = Array.from({ length: 24 }, () => ({ peso: 0, x: 0, y: 0, s: 0, l: 0 }));
    let color = 0;
    for (let i = 0; i < px.length; i += 4) {
      const [h, s, l] = aHsl([px[i], px[i + 1], px[i + 2]]);
      const peso = s * s * Math.max(0, 1 - Math.abs(l - 0.52) * 1.9) * (px[i + 3] / 255);
      if (peso < 0.01) continue;
      const g = tonos[Math.floor(h / 15) % 24];
      g.peso += peso; g.s += s * peso; g.l += l * peso;
      g.x += Math.cos(h * Math.PI / 180) * peso; g.y += Math.sin(h * Math.PI / 180) * peso;
      color += peso;
    }
    if (color < lado * lado * 0.004) { // carátula en blanco y negro
      return [[226, 228, 238], [150, 156, 178], COLORES_BASE[0], [196, 188, 210]];
    }
    const lista = tonos.filter((g) => g.peso).map((g) => ({
      peso: g.peso, h: (Math.atan2(g.y, g.x) * 180 / Math.PI + 360) % 360, s: g.s / g.peso, l: g.l / g.peso,
    })).sort((a, b) => b.peso - a.peso);
    const elegidos = [];
    for (const g of lista) {
      if (elegidos.length < 4 && g.peso > color * 0.012 && elegidos.every((e) => distancia(e.h, g.h) > 28)) elegidos.push(g);
    }
    const base = elegidos.length;
    // Una carátula de pocos tonos se completa con variantes cercanas
    for (let i = 0; elegidos.length < 4; i++) {
      const g = elegidos[i % base];
      elegidos.push({ h: (g.h + [28, -34, 58][i % 3] + 360) % 360, s: g.s, l: g.l + (i % 2 ? -0.08 : 0.12) });
    }
    return elegidos.map((g) => deHsl(g.h, Math.min(0.95, Math.max(0.5, g.s * 1.1)), Math.min(0.7, Math.max(0.54, g.l))));
  } catch {
    return COLORES_BASE;
  }
}
