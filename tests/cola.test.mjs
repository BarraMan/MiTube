// Orden de reproducción (static/js/cola.js). Se ejecuta con `node --test`; lo llama test_cola.py.
import assert from 'node:assert/strict';
import test from 'node:test';
import { Cola } from '../static/js/cola.js';

const ids = (n, desde = 1) => Array.from({ length: n }, (_, i) => desde + i);
const ordenados = (a) => [...a].sort((x, y) => x - y);

function nueva({ n = 10, inicio = 1, aleatorio = false, repetir = 'no' } = {}) {
  const c = new Cola();
  c.ponerAleatorio(aleatorio);
  c.ponerRepetir(repetir);
  c.poner(ids(n), inicio);
  return c;
}

function recorrer(c, max = Infinity) {
  const r = [c.actual];
  while (r.length < max) {
    const [previsto] = c.proximos(1);
    const id = c.avanzar();
    assert.equal(id, previsto ?? null, 'el siguiente anunciado es el que suena');
    if (id === null) break;
    r.push(id);
  }
  return r;
}

test('secuencial: del elegido hasta el final', () => {
  const c = nueva({ inicio: 7 });
  assert.deepEqual(recorrer(c), [7, 8, 9, 10]);
  assert.equal(c.actual, 10);
});

test('secuencial con toda la cola: da la vuelta', () => {
  assert.deepEqual(recorrer(nueva({ n: 3, inicio: 2, repetir: 'todo' }), 7), [2, 3, 1, 2, 3, 1, 2]);
  assert.deepEqual(nueva({ n: 1, repetir: 'todo' }).proximos(3), [1, 1, 1]);
});

test('aleatorio: todos una vez y termina', () => {
  for (const inicio of [1, 500, 1000]) {
    const r = recorrer(nueva({ n: 1000, inicio, aleatorio: true }));
    assert.equal(r[0], inicio);
    assert.deepEqual(ordenados(r), ids(1000));
    assert.notDeepEqual(r.slice(1, 30), ordenados(r.slice(1, 30)));
  }
});

test('aleatorio con toda la cola: baraja en cada vuelta y no repite en la frontera', () => {
  for (let k = 0; k < 200; k++) {
    const r = recorrer(nueva({ n: 4, aleatorio: true, repetir: 'todo' }), 40);
    for (let v = 0; v < 40; v += 4) assert.deepEqual(ordenados(r.slice(v, v + 4)), ids(4));
    for (let i = 1; i < r.length; i++) assert.notEqual(r[i], r[i - 1]);
  }
  const vueltas = new Set();
  const r = recorrer(nueva({ n: 8, aleatorio: true, repetir: 'todo' }), 80);
  for (let v = 0; v < 80; v += 8) vueltas.add(r.slice(v, v + 8).join());
  assert.ok(vueltas.size > 5);
});

test('lo anunciado se cumple aunque cruce de vuelta', () => {
  for (let k = 0; k < 100; k++) {
    const c = nueva({ n: 5, aleatorio: true, repetir: 'todo' });
    const previstos = c.proximos(8);
    assert.equal(previstos.length, 8);
    assert.deepEqual(previstos.map(() => c.avanzar()), previstos);
  }
});

test('activar aleatorio conserva el actual y no repite lo escuchado', () => {
  const c = nueva({ n: 50, inicio: 10 });
  c.avanzar(); c.avanzar();
  c.ponerAleatorio(true);
  assert.equal(c.actual, 12);
  assert.deepEqual(ordenados(recorrer(c).slice(1)), ids(50).filter((x) => x < 10 || x > 12));
});

test('apagar aleatorio vuelve al orden original desde el actual', () => {
  const c = nueva({ n: 50, inicio: 10, aleatorio: true });
  c.avanzar();
  const { actual } = c;
  c.ponerAleatorio(false);
  assert.deepEqual(recorrer(c), ids(50).slice(actual - 1));
});

test('activar aleatorio cuando ya se escuchó todo empieza otra vuelta', () => {
  const c = nueva({ n: 4 });
  recorrer(c);
  c.ponerAleatorio(true);
  assert.deepEqual(ordenados(c.proximos(9)), [1, 2, 3]);
});

test('anterior regresa por lo escuchado y siguiente retoma el orden', () => {
  const c = nueva({ n: 30, inicio: 5, aleatorio: true });
  const r = recorrer(c, 6);
  for (const id of r.slice(0, -1).reverse()) assert.equal(c.retroceder(), id);
  assert.equal(c.retroceder(), null);
  assert.deepEqual(recorrer(c, 6), r);
  assert.deepEqual(ordenados(recorrer(c)), ordenados(ids(30).filter((x) => !r.slice(0, -1).includes(x))));
});

test('anterior en secuencial: el escuchado y, sin historial, el de arriba', () => {
  const c = nueva({ inicio: 3 });
  c.elegir(8);
  assert.equal(c.retroceder(), 3);
  assert.equal(c.retroceder(), 2);
  assert.equal(c.retroceder(), 1);
  assert.equal(c.retroceder(), null);
  assert.equal(c.avanzar(), 2);
});

test('anterior cruza a la cola de antes y siguiente vuelve a la nueva', () => {
  const c = nueva({ inicio: 3 });
  c.poner(ids(5, 100), 102);
  assert.equal(c.actual, 102);
  c.elegir(103);
  assert.equal(c.retroceder(), 102);
  c.historial.push(3);
  assert.equal(c.retroceder(), 3);
  assert.equal(c.avanzar(), 102);
});

test('un archivo que falta no queda en el historial', () => {
  const c = nueva();
  c.avanzar();                    // 2, que no abre
  c.avanzar({ sinOir: true });    // 3
  assert.equal(c.retroceder(), 1);
});

test('elegir a mano sigue la misma vuelta', () => {
  const c = nueva({ n: 20, aleatorio: true });
  c.avanzar();
  const salto = c.proximos(10)[5];
  c.elegir(salto);
  const r = recorrer(c);
  assert.equal(new Set(r).size, 18); // los 20 menos los dos que ya sonaron
  c.elegir(4);                    // la vuelta ya se había agotado
  assert.equal(recorrer(c).length, 20);
});

test('llega la cola completa: del primer tema de la página a toda la biblioteca', () => {
  for (const aleatorio of [false, true]) {
    const c = nueva({ n: 100, inicio: 40, aleatorio });
    c.cambiar(ids(25000));
    assert.equal(c.actual, 40);
    const r = recorrer(c);
    assert.equal(r.length, aleatorio ? 25000 : 24961);
    assert.equal(new Set(r).size, r.length);
    if (aleatorio) assert.ok(r.slice(0, 200).filter((x) => x > 100).length > 150, 'no se queda en la página');
  }
});

test('cambiar filtro u orden', () => {
  const c = nueva({ n: 100, inicio: 40 });
  c.cambiar(ids(100).reverse(), { otra: true });
  assert.deepEqual(c.proximos(2), [39, 38]);
  c.cambiar(ids(5, 200), { otra: true }); // el filtro deja fuera el actual: desde el principio
  assert.deepEqual(c.proximos(9), ids(5, 200));
  c.cambiar([], { otra: true });
  assert.equal(c.avanzar(), null);
});

test('cambiar filtro en aleatorio', () => {
  const c = nueva({ n: 100, inicio: 1, aleatorio: true });
  const oidos = recorrer(c, 10);
  c.cambiar(ids(50), { otra: true });
  assert.deepEqual(ordenados(recorrer(c).slice(1)), ids(50).filter((x) => !oidos.includes(x)));
  c.cambiar(ids(3), { otra: true }); // ya se escucharon todos: otra vuelta
  assert.equal(c.proximos(9).length, c.actual <= 3 ? 2 : 3);
});

test('editar la lista que suena', () => {
  const c = nueva({ n: 6, inicio: 3 });
  c.cambiar([1, 2, 4, 5, 6]);     // se quitó el actual: sigue donde iba
  assert.deepEqual(c.proximos(9), [4, 5, 6]);
  const d = nueva({ n: 6, inicio: 3, aleatorio: true });
  const antes = d.proximos(9);
  d.cambiar([6, 5, 4, 3, 2, 1, 7]);
  assert.deepEqual(d.proximos(9).filter((x) => x !== 7), antes);
  assert.ok(d.proximos(9).includes(7));
  recorrer(d);
  d.cambiar([6, 5, 4, 3, 2, 1]);  // al terminar, quitar un tema no la hace empezar de nuevo
  assert.equal(d.avanzar(), null);
});

test('un tema eliminado sale de todas partes', () => {
  const c = nueva({ n: 5, inicio: 3 });
  c.quitar(2); c.quitar(4);
  assert.equal(c.avanzar(), 5);
  const d = nueva({ n: 5, aleatorio: true, repetir: 'todo' });
  d.proximos(9);
  d.quitar(4);
  assert.ok(!recorrer(d, 20).includes(4));
});

test('repetir este tema no cambia lo que sigue', () => {
  const c = nueva({ inicio: 9, repetir: 'uno' });
  assert.deepEqual(c.proximos(3), [10]);
  assert.equal(c.avanzar(), 10);
  assert.equal(c.avanzar(), null);
});

test('el tema de apertura que no se escuchó vuelve a la vuelta', () => {
  const c = nueva({ n: 8, inicio: 5, aleatorio: true });
  c.soltarActual();
  c.elegir(2);
  assert.deepEqual(c.historial, []);
  assert.deepEqual(ordenados(recorrer(c)), ids(8));
});

test('el televisor avanza o regresa por su cuenta', () => {
  for (const aleatorio of [false, true]) {
    const c = nueva({ n: 30, inicio: 4, aleatorio });
    const sigue = c.proximos(5);
    c.alcanzar(sigue[2]);
    assert.deepEqual(c.proximos(2), sigue.slice(3));
    c.alcanzar(4);
    assert.equal(c.actual, 4);
  }
});

test('guardar y retomar', () => {
  const c = nueva({ n: 40, inicio: 4, aleatorio: true });
  recorrer(c, 5);
  const d = new Cola();
  d.ponerAleatorio(true);
  d.restaurar(JSON.parse(JSON.stringify(c.resumen())));
  assert.deepEqual(d.proximos(40), c.proximos(40));
  assert.deepEqual(d.oidos, c.oidos);
  assert.equal(d.retroceder(), c.retroceder());
});

test('25,000 temas sin que se note', () => {
  const c = nueva({ n: 25000, aleatorio: true, repetir: 'todo' });
  const t = performance.now();
  for (let i = 0; i < 50; i++) { c.avanzar(); c.proximos(25); }
  c.cambiar(ids(25000).reverse(), { otra: true });
  c.ponerAleatorio(false); c.ponerAleatorio(true);
  assert.ok(performance.now() - t < 1500);
});
