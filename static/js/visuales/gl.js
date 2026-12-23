// Lo mínimo de WebGL para animaciones de pantalla completa hechas en un shader.

const VERTICE = 'attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }';

let disponible = null;

export function hayWebGL() {
  if (disponible === null) {
    const gl = document.createElement('canvas').getContext('webgl', { failIfMajorPerformanceCaveat: true });
    disponible = !!gl;
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
  }
  return disponible;
}

function compilar(gl, tipo, codigo) {
  const s = gl.createShader(tipo);
  gl.shaderSource(s, codigo);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
  return s;
}

// Devuelve { dibujar(uniformes), liberar() }. Lanza un error si el shader no funciona aquí.
export function crearShader(lienzo, fragmento) {
  const gl = lienzo.getContext('webgl', { alpha: false, antialias: false, depth: false, powerPreference: 'low-power' });
  if (!gl) throw new Error('sin WebGL');
  const alta = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT)?.precision > 0;
  const programa = gl.createProgram();
  gl.attachShader(programa, compilar(gl, gl.VERTEX_SHADER, VERTICE));
  gl.attachShader(programa, compilar(gl, gl.FRAGMENT_SHADER, `precision ${alta ? 'highp' : 'mediump'} float;\n${fragmento}`));
  gl.linkProgram(programa);
  if (!gl.getProgramParameter(programa, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(programa) || 'enlace');
  gl.useProgram(programa);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const p = gl.getAttribLocation(programa, 'p');
  gl.enableVertexAttribArray(p);
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
  const lugares = new Map();
  return {
    dibujar(uniformes) {
      if (gl.isContextLost()) return;
      gl.viewport(0, 0, lienzo.width, lienzo.height);
      for (const [nombre, v] of Object.entries(uniformes)) {
        if (!lugares.has(nombre)) lugares.set(nombre, gl.getUniformLocation(programa, nombre));
        const l = lugares.get(nombre);
        if (typeof v === 'number') gl.uniform1f(l, v);
        else if (v.length === 2) gl.uniform2fv(l, v);
        else gl.uniform3fv(l, v); // un color o varios seguidos
      }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    },
    liberar() { gl.getExtension('WEBGL_lose_context')?.loseContext(); },
  };
}

// Los cuatro colores de la paleta como un solo arreglo de vec3
export const coloresGL = (paleta) => new Float32Array(paleta.flat().map((x) => x / 255));
