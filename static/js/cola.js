// Orden de reproducción: secuencial o aleatorio, y repetición. Es el único lugar que decide qué
// tema sigue. Trabaja solo con ids, así que abarca la biblioteca completa y no nada más la
// página cargada; tampoco toca la página web, y por eso se prueba con Node (tests/cola.test.mjs).

export const REPETIR = ['no', 'todo', 'uno'];

const MAX_HISTORIAL = 500;

function barajar(ids) {
  const a = [...ids];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// Reparte `nuevos` al azar entre `orden` sin alterar el orden de este
function intercalar(orden, nuevos) {
  const r = [];
  let i = 0, j = 0;
  while (i < orden.length || j < nuevos.length) {
    const quedan = orden.length - i;
    r.push(Math.random() * (quedan + nuevos.length - j) < quedan ? orden[i++] : nuevos[j++]);
  }
  return r;
}

export class Cola {
  aleatorio = false;
  repetir = 'no';
  base = [];                // la cola en su orden original
  actual = null;
  ancla = -1;               // posición de la que parte el orden secuencial; se conserva si el actual sale de la cola
  pendientes = [];          // aleatorio: lo que falta de esta vuelta, ya barajado
  vuelta = null;            // aleatorio con repetición: la vuelta siguiente, para conocerla antes de que empiece
  oidos = new Set();        // los que ya tocaron en esta vuelta
  historial = [];           // lo que de verdad se escuchó antes del actual

  // ---------- Contenido ----------

  // Cola nueva
  poner(ids, inicio) {
    this.oidos.clear();
    this.vuelta = null;
    this.base = [...ids];
    this.pendientes = [];
    this.#ir(inicio);
    this.#barajarFaltantes();
  }

  // La misma cola con otro contenido u orden. `otra`: se cambió de filtro, así que si todo lo
  // que muestra ya se escuchó empieza otra vuelta; al editar una lista no
  cambiar(ids, { otra = false } = {}) {
    const nueva = [...ids];
    const lugares = new Map(nueva.map((id, i) => [id, i]));
    let ancla = lugares.get(this.actual) ?? -1;
    if (ancla < 0 && !otra) { // si se quitó el actual, se sigue donde iba
      for (let i = Math.min(this.ancla, this.base.length - 1); i >= 0 && ancla < 0; i--) ancla = lugares.get(this.base[i]) ?? -1;
    }
    this.base = nueva;
    this.ancla = ancla;
    this.vuelta = null;
    if (!this.aleatorio) return;
    this.pendientes = this.pendientes.filter((id) => lugares.has(id));
    this.#barajarFaltantes();
    if (otra && !this.pendientes.length) this.#otraVuelta();
  }

  // Un tema que ya no existe
  quitar(id) {
    const i = this.base.indexOf(id);
    if (i >= 0) {
      this.base.splice(i, 1);
      if (i <= this.ancla) this.ancla -= 1;
    }
    this.pendientes = this.pendientes.filter((x) => x !== id);
    this.historial = this.historial.filter((x) => x !== id);
    this.vuelta = null;
  }

  // ---------- Modos ----------

  ponerAleatorio(si) {
    if (si === this.aleatorio) return;
    this.aleatorio = si;
    this.pendientes = [];
    this.vuelta = null;
    if (!si) return;
    this.#barajarFaltantes();
    if (!this.pendientes.length) this.#otraVuelta(); // ya se había escuchado todo
  }

  ponerRepetir(modo) {
    this.repetir = REPETIR.includes(modo) ? modo : 'no';
  }

  // ---------- Recorrido ----------

  // Los siguientes `n`, tal como van a sonar. «Repetir este tema» no los cambia: son a los que
  // se llega con el botón de siguiente
  proximos(n) {
    const todo = this.repetir === 'todo';
    const total = this.base.length;
    const r = [];
    if (this.aleatorio) {
      r.push(...this.pendientes.slice(0, n));
      if (r.length < n && todo && total) r.push(...this.#siguienteVuelta().slice(0, n - r.length));
      return r;
    }
    for (let i = this.ancla + 1; r.length < n && total && (todo || i < total); i++) r.push(this.base[i % total]);
    return r;
  }

  // Pasa al siguiente y lo devuelve; null si la cola terminó. `sinOir`: el actual no llegó a sonar
  avanzar({ sinOir = false } = {}) {
    const [id] = this.proximos(1);
    if (id === undefined) return null;
    const otra = this.aleatorio ? !this.pendientes.length : this.ancla + 1 >= this.base.length;
    if (!sinOir) this.#recordar();
    if (otra) {
      this.oidos.clear();
      if (this.aleatorio) { this.pendientes = this.vuelta; this.vuelta = null; }
    }
    const lugar = (this.ancla + 1) % this.base.length;
    this.#ir(id);
    if (!this.aleatorio) this.ancla = lugar;
    return id;
  }

  // Regresa a lo último que se escuchó; null si no hay a dónde
  retroceder({ sinOir = false } = {}) {
    const deja = this.actual;
    const estaba = deja === null ? -1 : this.base.indexOf(deja);
    let id = this.historial.pop();
    // Sin historial, el orden secuencial todavía tiene un tema anterior
    if (id === undefined) id = this.aleatorio ? undefined : this.base[estaba < 0 ? this.ancla : this.ancla - 1];
    if (id === undefined) return null;
    this.#ir(id);
    if (estaba >= 0 && !this.base.includes(id)) this.ancla = estaba - 1; // «siguiente» vuelve al que se dejó
    if (this.aleatorio && !sinOir && estaba >= 0 && deja !== id) {
      this.oidos.delete(deja);
      this.pendientes = [deja, ...this.pendientes.filter((x) => x !== deja)];
    }
    return id;
  }

  // Un tema elegido a mano: la vuelta continúa desde él
  elegir(id) {
    const agotada = this.aleatorio && !this.pendientes.length;
    if (id !== this.actual) this.#recordar();
    this.#ir(id);
    if (agotada) this.#otraVuelta();
  }

  // El televisor ya está en otro tema: uno de los siguientes o uno anterior
  alcanzar(id) {
    const salto = this.proximos(20).indexOf(id);
    if (salto >= 0) { for (let i = 0; i <= salto; i++) this.avanzar({ sinOir: i > 0 }); return; }
    if (!this.historial.includes(id)) { this.elegir(id); return; }
    while (this.actual !== id) this.retroceder();
  }

  // El actual no llegó a sonar: vuelve a estar entre los que faltan
  soltarActual() {
    const id = this.actual;
    this.actual = null;
    this.oidos.delete(id);
    if (this.aleatorio && this.base.includes(id)) this.pendientes = intercalar(this.pendientes, [id]);
  }

  // ---------- Guardar y retomar (al recargar la página mientras se transmite) ----------

  resumen() {
    const { base, actual, ancla, pendientes, historial, aleatorio } = this;
    return { base, actual, ancla, pendientes, historial, aleatorio, oidos: [...this.oidos] };
  }

  restaurar({ base, actual, ancla, pendientes, historial, aleatorio, oidos }) {
    Object.assign(this, { base, actual, ancla, pendientes, historial, vuelta: null, oidos: new Set(oidos) });
    if (this.aleatorio !== aleatorio) { this.aleatorio = aleatorio; this.ponerAleatorio(!aleatorio); }
  }

  // ---------- Por dentro ----------

  #ir(id) {
    this.actual = id;
    this.oidos.add(id);
    this.pendientes = this.pendientes.filter((x) => x !== id);
    const i = this.base.indexOf(id);
    if (i >= 0) this.ancla = i;
  }

  #recordar() {
    if (this.actual === null) return;
    this.historial.push(this.actual);
    if (this.historial.length > MAX_HISTORIAL) this.historial.shift();
  }

  #barajarFaltantes() {
    if (!this.aleatorio) return;
    const ya = new Set(this.pendientes);
    this.pendientes = intercalar(this.pendientes, barajar(this.base.filter((id) => id !== this.actual && !ya.has(id) && !this.oidos.has(id))));
  }

  #otraVuelta() {
    this.oidos = new Set([this.actual]);
    this.vuelta = null;
    this.pendientes = [];
    this.#barajarFaltantes();
  }

  // Todos otra vez, sin empezar por el que cierra la vuelta actual
  #siguienteVuelta() {
    const ultimo = this.pendientes.at(-1) ?? this.actual;
    const v = this.vuelta ??= barajar(this.base);
    if (v.length > 1 && v[0] === ultimo) {
      const j = 1 + Math.floor(Math.random() * (v.length - 1));
      [v[0], v[j]] = [v[j], v[0]];
    }
    return v;
  }
}
