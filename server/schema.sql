-- Portal Multimedia — esquema SQLite (idempotente)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin')),
    is_active INTEGER NOT NULL DEFAULT 1,
    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS genres (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS artists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    artist_id INTEGER REFERENCES artists(id) ON DELETE SET NULL,
    year INTEGER,
    cover_path TEXT
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    artist_id INTEGER NOT NULL REFERENCES artists(id),
    album_id INTEGER REFERENCES albums(id) ON DELETE SET NULL,
    genre_id INTEGER REFERENCES genres(id) ON DELETE SET NULL,
    year INTEGER,
    duration_seconds REAL NOT NULL DEFAULT 0,
    video_path TEXT,
    audio_path TEXT NOT NULL,
    cover_path TEXT,
    play_count INTEGER NOT NULL DEFAULT 0,
    file_hash_sha256 TEXT UNIQUE,        -- hash del archivo de AUDIO original (NULL si el audio fue extraído del video)
    video_hash_sha256 TEXT,              -- hash del archivo de VIDEO original
    audio_extracted INTEGER NOT NULL DEFAULT 0,  -- 1 si el audio proviene del video (reemplazable por un original)
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL,
    user_agent TEXT,
    ip TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Registro cerrado en instalaciones nuevas; una BD existente conserva su valor.
INSERT OR IGNORE INTO settings (key, value) VALUES ('public_registration', '0');

CREATE TABLE IF NOT EXISTS play_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    played_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Listas de reproducción: privadas de cada usuario
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,           -- puede tener huecos; solo importa el orden
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (playlist_id, track_id)
) WITHOUT ROWID;

-- Listas compartidas del portal: las crea import_listas.py y solo las edita un administrador.
-- Van en tablas propias para que una versión anterior pueda seguir usando esta BD.
CREATE TABLE IF NOT EXISTS shared_playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clave TEXT NOT NULL UNIQUE,          -- identificador estable del importador
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    edited INTEGER NOT NULL DEFAULT 0,   -- un administrador la cambió: el importador la respeta
    deleted INTEGER NOT NULL DEFAULT 0,  -- la borró un administrador: el importador no la revive
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS shared_playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES shared_playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (playlist_id, track_id)
) WITHOUT ROWID;

-- Qué recibe el televisor por cada tema (server/copias.py): el original, si es compatible, o una
-- copia. `path` es relativa a MITUBE_COPIAS para poder mover esa carpeta sin tocar la BD.
CREATE TABLE IF NOT EXISTS tv_copies (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('video','audio')),
    source_path TEXT NOT NULL,           -- original analizado: si cambia, se vuelve a preparar
    status TEXT NOT NULL CHECK (status IN ('original','copia','error')),
    path TEXT,
    bytes INTEGER NOT NULL DEFAULT 0,
    used_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (track_id, kind)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_shared_playlist_tracks_track ON shared_playlist_tracks(track_id);
CREATE INDEX IF NOT EXISTS idx_playlists_user ON playlists(user_id);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_track ON playlist_tracks(track_id);
CREATE INDEX IF NOT EXISTS idx_play_events_track ON play_events(track_id, user_id, played_at);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_tracks_title ON tracks(title);
CREATE INDEX IF NOT EXISTS idx_tracks_plays ON tracks(play_count);
CREATE INDEX IF NOT EXISTS idx_tracks_created ON tracks(created_at);
CREATE INDEX IF NOT EXISTS idx_tracks_genre ON tracks(genre_id);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist_id);
CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album_id);
CREATE INDEX IF NOT EXISTS idx_artists_name ON artists(name);
CREATE INDEX IF NOT EXISTS idx_albums_title ON albums(title);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_video_hash ON tracks(video_hash_sha256);
CREATE INDEX IF NOT EXISTS idx_tracks_title_artist ON tracks(title COLLATE NOCASE, artist_id);
