// Capa de acceso a la API. La sesión viaja en una cookie HttpOnly que JavaScript
// no puede leer: aquí no se guarda ni se maneja ningún token.

// El servidor exige esta cabecera en toda petición que modifica datos (anti-CSRF)
const APP_HEADERS = { 'X-Requested-With': 'MiTube' };

export class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

async function request(path, { method = 'GET', body, isForm = false, onProgress } = {}) {
  const headers = { ...APP_HEADERS };

  if (onProgress) return uploadWithProgress(path, body, headers, onProgress);

  if (body && !isForm) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, {
    method, headers,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch { /* respuesta sin cuerpo */ }
  if (!res.ok) {
    const detail = data && data.detail
      ? (typeof data.detail === 'string' ? data.detail : 'Datos inválidos.')
      : 'Error de conexión con el servidor.';
    throw new ApiError(res.status, detail);
  }
  return data;
}

// XHR para poder reportar progreso de subida
function uploadWithProgress(path, formData, headers, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', path);
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.upload.addEventListener('progress', (e) => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    });
    xhr.addEventListener('load', () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* vacío */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new ApiError(xhr.status, (data && typeof data.detail === 'string') ? data.detail : 'Error al subir.'));
    });
    xhr.addEventListener('error', () => reject(new ApiError(0, 'Error de red durante la subida.')));
    xhr.send(formData);
  });
}

// Las listas propias y las de MiTube tienen las mismas operaciones
const listas = (base) => ({
  all: (params = {}) => request(`${base}?${new URLSearchParams(params)}`),
  get: (id) => request(`${base}/${id}`),
  create: (d) => request(base, { method: 'POST', body: d }),
  copy: (id) => request(`${base}/${id}/copy`, { method: 'POST' }),
  rename: (id, d) => request(`${base}/${id}`, { method: 'PUT', body: d }),
  remove: (id) => request(`${base}/${id}`, { method: 'DELETE' }),
  addTracks: (id, ids) => request(`${base}/${id}/tracks`, { method: 'POST', body: { track_ids: ids } }),
  removeTrack: (id, trackId) => request(`${base}/${id}/tracks/${trackId}`, { method: 'DELETE' }),
  reorder: (id, ids) => request(`${base}/${id}/order`, { method: 'PUT', body: { track_ids: ids } }),
});

export const api = {
  config: () => request('/api/auth/config'),
  register: (d) => request('/api/auth/register', { method: 'POST', body: d }),
  login: (d) => request('/api/auth/login', { method: 'POST', body: d }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  me: () => request('/api/auth/me'),
  changePassword: (d) => request('/api/auth/change-password', { method: 'POST', body: d }),
  tracks: (params) => request(`/api/tracks?${new URLSearchParams(params)}`),
  trackIds: async (params) => (await request(`/api/tracks/ids?${new URLSearchParams(params)}`)).ids,
  trackBatch: async (ids) => (await request(`/api/tracks/lote?ids=${ids}`)).tracks,
  randomTrack: () => request('/api/tracks/azar'), // null si no hay ninguno disponible
  meta: () => request('/api/meta'),
  registerPlay: (id) => request(`/api/tracks/${id}/play`, { method: 'POST' }),
  // Enlaces para el televisor; con la lista vacía se deja de preparar lo pendiente
  tv: (ids, modo) => request('/api/tv/enlaces', { method: 'POST', body: { track_ids: ids, modo } }),
  playlists: listas('/api/playlists'),
  shared: listas('/api/shared-playlists'), // Listas de MiTube: solo un administrador las modifica
  admin: {
    settings: () => request('/api/admin/settings'),
    updateSettings: (d) => request('/api/admin/settings', { method: 'PUT', body: d }),
    users: () => request('/api/admin/users'),
    createUser: (d) => request('/api/admin/users', { method: 'POST', body: d }),
    updateUser: (id, d) => request(`/api/admin/users/${id}`, { method: 'PUT', body: d }),
    deleteUser: (id) => request(`/api/admin/users/${id}`, { method: 'DELETE' }),
    createGenre: (d) => request('/api/admin/genres', { method: 'POST', body: d }),
    updateGenre: (id, d) => request(`/api/admin/genres/${id}`, { method: 'PUT', body: d }),
    deleteGenre: (id) => request(`/api/admin/genres/${id}`, { method: 'DELETE' }),
    uploadTrack: (formData, onProgress) => request('/api/admin/tracks', { method: 'POST', body: formData, isForm: true, onProgress }),
    editTrack: (id, d) => request(`/api/admin/tracks/${id}`, { method: 'PUT', body: d }),
    deleteTrack: (id) => request(`/api/admin/tracks/${id}`, { method: 'DELETE' }),
  },
};

// URL para <video>, <img> y <a>: el navegador adjunta la cookie de sesión
export const mediaUrl = {
  stream: (id, kind) => `/api/stream/${id}/${kind}`,
  download: (id, kind) => `/api/download/${id}/${kind}`,
  cover: (id) => `/api/cover/${id}`,
};

export const ritmoUrl = (id) => `/api/tracks/${id}/ritmo`;

// Estado HTTP de un archivo pidiendo un solo byte; 0 si no hay conexión
export async function mediaStatus(url) {
  try {
    const res = await fetch(url, { headers: { Range: 'bytes=0-0' } });
    return res.status;
  } catch { return 0; }
}

// Espera la pista de audio de un video (server/fondo.py). Pide un solo byte
export async function fondoListo(url, sigue) {
  try {
    for (let i = 0; i < 20 && sigue(); i++) {
      const res = await fetch(url, { headers: { Range: 'bytes=0-0' }, cache: 'no-store' });
      if (res.status !== 202) return res.ok;
      await new Promise((ok) => { setTimeout(ok, 1500 + i * 500); });
    }
  } catch { /* sin conexión: se usará el audio del tema */ }
  return false;
}
