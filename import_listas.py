"""Importador de las Listas de MiTube (compartidas) desde un archivo JSON.
Uso: python import_listas.py listas.json [--probar] [--forzar]
     python import_listas.py - < listas.json        (lee la entrada estándar)

Formato: {"listas": [{"clave": "slug-estable", "nombre": "…",
                      "descripcion": "…", "temas": [1, 2, 3]}]}

La clave identifica a cada lista: volver a importar actualiza sin duplicar. Las
listas que un administrador haya editado o borrado se respetan, salvo --forzar.
Las que no aparecen en el archivo no se tocan. Todo se guarda en una sola
transacción: si algo falla, no cambia nada."""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from server.database import execute, init_db, minusculas, q1, transaccion  # noqa: E402
from server.listas import (  # noqa: E402
    COMPARTIDAS, MAX_DESCRIPCION, MAX_NOMBRE, MAX_TEMAS, agregar, existentes, ids_de, limpiar,
)

CLAVE_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class Deshacer(Exception):
    """Termina la transacción del modo de prueba sin guardar."""


def leer(datos) -> list[dict]:
    """Valida el archivo completo antes de tocar la BD; reúne todos los errores."""
    if not isinstance(datos, dict) or not isinstance(datos.get("listas"), list):
        raise ValueError('El archivo debe tener la forma {"listas": [...]}.')
    errores, listas, claves, nombres = [], [], set(), set()
    for i, x in enumerate(datos["listas"], 1):
        if not isinstance(x, dict):
            errores.append(f"Lista {i}: debe ser un objeto.")
            continue
        clave, nombre, desc, temas = (x.get("clave"), x.get("nombre"), x.get("descripcion", ""), x.get("temas"))
        quien = f"Lista {i} ({clave})"
        if not isinstance(clave, str) or len(clave) > 64 or not CLAVE_RE.fullmatch(clave):
            errores.append(f"{quien}: la clave admite minúsculas sin acento, números y guiones (máximo 64).")
        elif clave in claves:
            errores.append(f"{quien}: clave repetida en el archivo.")
        nombre = limpiar(nombre) if isinstance(nombre, str) else ""
        if not 1 <= len(nombre) <= MAX_NOMBRE:
            errores.append(f"{quien}: el nombre debe tener de 1 a {MAX_NOMBRE} caracteres.")
        elif minusculas(nombre) in nombres:
            errores.append(f"{quien}: nombre repetido en el archivo.")
        desc = limpiar(desc) if isinstance(desc, str) else None
        if desc is None or len(desc) > MAX_DESCRIPCION:
            errores.append(f"{quien}: la descripción debe ser un texto de hasta {MAX_DESCRIPCION} caracteres.")
        if not isinstance(temas, list) or not all(type(t) is int and 0 < t < 2 ** 63 for t in temas):
            errores.append(f"{quien}: «temas» debe ser una lista de ids enteros positivos.")
            temas = []
        unicos = list(dict.fromkeys(temas))
        if len(unicos) > MAX_TEMAS:
            errores.append(f"{quien}: tiene {len(unicos):,} temas y el máximo es {MAX_TEMAS:,}.")
        claves.add(clave if isinstance(clave, str) else None)
        nombres.add(minusculas(nombre))
        listas.append({"clave": clave, "nombre": nombre, "descripcion": desc, "temas": unicos,
                       "repetidos": len(temas) - len(unicos)})
    if errores:
        raise ValueError("\n".join(errores))
    return listas


def importar_una(x: dict, posicion: int, forzar: bool) -> tuple[str, list[int]]:
    validos = existentes(x["temas"])
    faltan = [t for t in x["temas"] if t not in validos]
    temas = [t for t in x["temas"] if t in validos]
    actual = q1("SELECT * FROM shared_playlists WHERE clave = ?", (x["clave"],))
    if actual and not forzar:
        if actual["deleted"]:
            return "omitida: la borró un administrador", faltan
        if actual["edited"]:
            return "omitida: la editó un administrador", faltan
    if not temas:
        return "omitida: ninguno de sus temas existe", faltan
    otra = q1("SELECT clave FROM shared_playlists WHERE deleted = 0 AND clave != ? AND minusculas(name) = ?",
              (x["clave"], minusculas(x["nombre"])))
    if otra:
        return f"omitida: la lista «{otra['clave']}» ya usa ese nombre", faltan
    if actual is None:
        pid = execute("INSERT INTO shared_playlists (clave, name, description, position) VALUES (?,?,?,?)",
                      (x["clave"], x["nombre"], x["descripcion"], posicion))
        agregar(COMPARTIDAS, pid, temas)
        return "creada", faltan
    pid = actual["id"]
    nueva = (x["nombre"], x["descripcion"], posicion, 0, 0)
    if (tuple(actual[c] for c in ("name", "description", "position", "edited", "deleted")) == nueva
            and ids_de(COMPARTIDAS, pid) == temas):
        return "sin cambios", faltan
    execute("UPDATE shared_playlists SET name = ?, description = ?, position = ?, edited = ?, deleted = ?, "
            "updated_at = datetime('now') WHERE id = ?", (*nueva, pid))
    execute("DELETE FROM shared_playlist_tracks WHERE playlist_id = ?", (pid,))
    agregar(COMPARTIDAS, pid, temas)
    return "actualizada", faltan


def main() -> None:
    parser = argparse.ArgumentParser(description="Importa las Listas de MiTube desde un JSON.")
    parser.add_argument("archivo", help="ruta del JSON, o - para leer la entrada estándar")
    parser.add_argument("--probar", action="store_true", help="muestra lo que haría, sin guardar nada")
    parser.add_argument("--forzar", action="store_true",
                        help="sobrescribe también las listas que editó o borró un administrador")
    args = parser.parse_args()

    try:
        crudo = sys.stdin.buffer.read() if args.archivo == "-" else Path(args.archivo).read_bytes()
        listas = leer(json.loads(crudo.decode("utf-8-sig")))
    except OSError as e:
        sys.exit(f"No se pudo leer el archivo: {e}")
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        sys.exit(f"El archivo no es un JSON válido en UTF-8: {e}")
    except ValueError as e:
        sys.exit(str(e))

    if not args.probar:
        init_db()
    elif q1("SELECT 1 FROM sqlite_master WHERE name = 'shared_playlists'") is None:
        sys.exit("La base de datos aún no tiene las listas compartidas: arranca primero esta versión del portal.")

    informe = []
    try:
        with transaccion():
            for i, x in enumerate(listas, 1):
                informe.append((x, *importar_una(x, i, args.forzar)))
            if args.probar:
                raise Deshacer
    except Deshacer:
        pass

    if args.probar:
        print("MODO DE PRUEBA: no se guardó nada.")
    resumen: dict[str, int] = {}
    ausentes: set[int] = set()
    for x, resultado, faltan in informe:
        resumen[resultado.split(":")[0]] = resumen.get(resultado.split(":")[0], 0) + 1
        ausentes.update(faltan)
        print(f"  {x['clave']} — {x['nombre']}: {resultado} ({len(x['temas']) - len(faltan)} temas)")
        if faltan:
            print(f"    ids inexistentes ({len(faltan)}): {', '.join(map(str, faltan))}")
        if x["repetidos"]:
            print(f"    ids repetidos que se omiten: {x['repetidos']}")
    print("\nResumen: " + (", ".join(f"{k}: {v}" for k, v in resumen.items()) or "el archivo no trae listas"))
    print(f"Ids inexistentes distintos: {len(ausentes)}")


if __name__ == "__main__":
    main()
