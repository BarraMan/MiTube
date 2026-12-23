// Enlaces firmados para el televisor, que no tiene la cookie de la sesión (server/enlaces.py).
import { api } from './api.js';

const PAUSA = 2000;
const MAX_FALLAS = 5;

export const pedirEnlaces = async (cola, modo) => (await api.tv(cola.map((t) => t.id), modo)).temas;

// Espera a que el primero esté listo (o no se pueda). `vigente` deja de cumplirse si ya no interesa
export async function esperarEnlaces(cola, modo, vigente, avance) {
  let fallas = 0;
  while (vigente()) {
    let temas = null;
    try {
      temas = await pedirEnlaces(cola, modo);
      fallas = 0;
    } catch (err) {
      fallas += 1;
      if (err.status === 401 || fallas >= MAX_FALLAS) throw Object.assign(err, { status: err.status || -1 });
    }
    if (!vigente()) return null;
    if (temas) {
      if (temas[0]?.id !== cola[0].id) throw Object.assign(new Error('ya no existe'), { motivo: 'error' });
      if (!['en_espera', 'preparando'].includes(temas[0].estado)) return temas;
      avance(temas[0].progreso);
    }
    await new Promise((ok) => { setTimeout(ok, PAUSA); });
  }
  return null;
}
