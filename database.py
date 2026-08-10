"""
Esquema y migraciones de la base de datos - v2.0
"""

import sqlite3
from datetime import datetime
from werkzeug.security import generate_password_hash
from config import Config


def get_db_connection():
    conn = sqlite3.connect(Config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _add_column_if_missing(conn, tabla, columna, definicion):
    columnas_actuales = {fila["name"] for fila in conn.execute(f"PRAGMA table_info({tabla})")}
    if columna not in columnas_actuales:
        conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}")


def init_db():
    conn = get_db_connection()
    try:
        # --- TABLA INVENTARIO ---
        # Fuentes y alimentadores se registran de forma INDEPENDIENTE
        # tipo: 'fuente', 'alimentador', 'ambos'
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inventario (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo        TEXT NOT NULL DEFAULT 'fuente',
                marca_e     TEXT NOT NULL DEFAULT '',
                modelo_e    TEXT,
                serial_e    TEXT UNIQUE,
                marca_a     TEXT,
                modelo_a    TEXT,
                serial_a    TEXT UNIQUE,
                estado      TEXT NOT NULL DEFAULT 'Disponible',
                fecha_registro DATE
            )
        """)

        # --- TABLA ALQUILERES ---
        # equipo_id  = FK al registro de la fuente en inventario (puede ser NULL)
        # alim_id    = FK al registro del alimentador en inventario (puede ser NULL)
        # estado: Disponible -> Alquilado -> Revision -> Ingreso
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alquileres (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                equipo_id           INTEGER,
                alim_id             INTEGER,
                empresa_cliente     TEXT NOT NULL,
                fecha_salida        DATE,
                fecha_ingreso       DATE,
                fecha_revision      DATE,
                accesorios          TEXT,
                accesorios_regreso  TEXT,
                firma               TEXT,
                estado              TEXT NOT NULL DEFAULT 'Alquilado',
                pdf_path            TEXT,
                FOREIGN KEY (equipo_id) REFERENCES inventario (id),
                FOREIGN KEY (alim_id)   REFERENCES inventario (id)
            )
        """)

        # --- TABLA CAMBIOS DE EQUIPO (sub-órdenes dentro de un alquiler) ---
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cambios_equipo (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                alquiler_id     INTEGER NOT NULL,
                tipo_cambio     TEXT NOT NULL,   -- 'fuente' o 'alimentador'
                inv_sale_id     INTEGER NOT NULL, -- equipo que regresa a bodega
                inv_entra_id    INTEGER NOT NULL, -- equipo que sale a campo
                serial_sale     TEXT,
                serial_entra    TEXT,
                fecha_cambio    DATE,
                observacion     TEXT,
                FOREIGN KEY (alquiler_id)  REFERENCES alquileres (id),
                FOREIGN KEY (inv_sale_id)  REFERENCES inventario  (id),
                FOREIGN KEY (inv_entra_id) REFERENCES inventario  (id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notificaciones (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                modulo      TEXT NOT NULL,
                orden_id    INTEGER NOT NULL,
                mensaje     TEXT NOT NULL,
                estado_ant  TEXT,
                estado_new  TEXT,
                fecha       DATETIME DEFAULT CURRENT_TIMESTAMP,
                leida       INTEGER NOT NULL DEFAULT 0
            )
        """)

        # --- TABLA MANTENIMIENTO ---
        # estados: Ingreso -> Diagnostico -> Reparacion -> Salida
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mantenimiento (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                marca_e             TEXT,
                modelo_e            TEXT,
                serial_e            TEXT,
                marca_a             TEXT,
                modelo_a            TEXT,
                serial_a            TEXT,
                empresa_cliente     TEXT,
                fecha_ingreso       DATE,
                fecha_salida        DATE,
                falla               TEXT,
                accesorios          TEXT,
                firma               TEXT,
                repuestos_reparacion TEXT,
                estado              TEXT NOT NULL DEFAULT 'Ingreso'
            )
        """)

        # --- TABLA USUARIOS ---
        conn.execute("""
            CREATE TABLE IF NOT EXISTS usuarios (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                username        TEXT NOT NULL UNIQUE,
                password_hash   TEXT NOT NULL,
                nombre          TEXT NOT NULL,
                rol             TEXT NOT NULL DEFAULT 'operador',
                activo          INTEGER NOT NULL DEFAULT 1,
                creado          DATE
            )
        """)

        # --- Migraciones para BD existentes ---
        _add_column_if_missing(conn, "inventario",  "tipo",            "TEXT NOT NULL DEFAULT 'fuente'")
        _add_column_if_missing(conn, "inventario",  "fecha_registro",  "DATE")
        # Crear tabla cambios_equipo si viene de versión anterior
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cambios_equipo (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                alquiler_id     INTEGER NOT NULL,
                tipo_cambio     TEXT NOT NULL,
                inv_sale_id     INTEGER NOT NULL,
                inv_entra_id    INTEGER NOT NULL,
                serial_sale     TEXT,
                serial_entra    TEXT,
                fecha_cambio    DATE,
                observacion     TEXT,
                FOREIGN KEY (alquiler_id)  REFERENCES alquileres (id),
                FOREIGN KEY (inv_sale_id)  REFERENCES inventario  (id),
                FOREIGN KEY (inv_entra_id) REFERENCES inventario  (id)
            )
        """)
        _add_column_if_missing(conn, "alquileres",  "alim_id",         "INTEGER")
        _add_column_if_missing(conn, "alquileres",  "fecha_revision",  "DATE")
        _add_column_if_missing(conn, "alquileres",  "estado",          "TEXT NOT NULL DEFAULT 'Alquilado'")
        _add_column_if_missing(conn, "alquileres",  "pdf_path",        "TEXT")
        _add_column_if_missing(conn, "alquileres",  "accesorios",      "TEXT")
        _add_column_if_missing(conn, "alquileres",  "accesorios_regreso", "TEXT")
        _add_column_if_missing(conn, "alquileres",  "firma",           "TEXT")
        _add_column_if_missing(conn, "alquileres",  "fecha_ingreso",   "DATE")
        _add_column_if_missing(conn, "mantenimiento","accesorios",     "TEXT")
        _add_column_if_missing(conn, "mantenimiento","firma",          "TEXT")
        _add_column_if_missing(conn, "mantenimiento","repuestos_reparacion", "TEXT")
        _add_column_if_missing(conn, "mantenimiento","estado",         "TEXT NOT NULL DEFAULT 'Ingreso'")

        # Sanear seriales vacíos
        conn.execute("UPDATE inventario SET serial_e = NULL WHERE TRIM(COALESCE(serial_e,'')) = ''")
        conn.execute("UPDATE inventario SET serial_a = NULL WHERE TRIM(COALESCE(serial_a,'')) = ''")
        conn.execute("UPDATE inventario SET marca_e  = '' WHERE marca_e IS NULL")

        # Poblar campo tipo si equipos ya existen
        conn.execute("""
            UPDATE inventario SET tipo = 'ambos'
            WHERE (serial_e IS NOT NULL AND serial_e != '')
              AND (serial_a IS NOT NULL AND serial_a != '')
              AND tipo = 'fuente'
        """)
        conn.execute("""
            UPDATE inventario SET tipo = 'alimentador'
            WHERE (serial_e IS NULL OR serial_e = '')
              AND (serial_a IS NOT NULL AND serial_a != '')
              AND tipo = 'fuente'
        """)

        conn.commit()
    finally:
        conn.close()

    _crear_admin_inicial_si_no_existe()


def _crear_admin_inicial_si_no_existe():
    conn = get_db_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
        if total == 0:
            conn.execute(
                "INSERT INTO usuarios (username, password_hash, nombre, rol, activo, creado) VALUES (?,?,?,'admin',1,?)",
                ("admin", generate_password_hash("admin123"), "Administrador", datetime.now().strftime("%Y-%m-%d")),
            )
            conn.commit()
            print("=" * 60)
            print(" Usuario administrador creado:")
            print("   Usuario: admin  /  Clave: admin123")
            print(" CAMBIA LA CLAVE DESDE EL MÓDULO USUARIOS.")
            print("=" * 60)
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print("Base de datos inicializada/actualizada con éxito.")
