import os
import sqlite3
from datetime import datetime, timedelta

from flask import (Flask, render_template, request, redirect,
                   url_for, flash, session, send_file, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash

from config import Config
from database import init_db, get_db_connection
from auth import login_required, admin_required, operador_required, usuario_actual

app = Flask(__name__)
app.config.from_object(Config)
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=Config.SESSION_TIMEOUT_MINUTES)

init_db()

# ── CONTEXT PROCESSOR ──────────────────────────────────────────────────────────

@app.context_processor
def inject_globals():
    user = usuario_actual()
    if user is None:
        return dict(usuario=None)

    conn = get_db_connection()
    try:
        retrasados = conn.execute(
            "SELECT COUNT(*) FROM mantenimiento "
            "WHERE estado != 'Salida' "
            "AND julianday('now') - julianday(fecha_ingreso) > 180"
        ).fetchone()[0]

        disponibles = conn.execute(
            "SELECT COUNT(*) FROM inventario WHERE estado = 'Disponible'"
        ).fetchone()[0]
        alquilados = conn.execute(
            "SELECT COUNT(*) FROM inventario WHERE estado = 'Alquilado'"
        ).fetchone()[0]
        notif_no_leidas = conn.execute(
            "SELECT COUNT(*) FROM notificaciones WHERE leida = 0"
        ).fetchone()[0]
    finally:
        conn.close()

    color_led = "#28a745" if retrasados == 0 else ("#ffc107" if retrasados <= 2 else "#dc3545")

    return dict(
        usuario=user,
        health_retrasados=retrasados,
        health_disponibles=disponibles,
        health_alquilados=alquilados,
        health_color=color_led,
        notif_no_leidas=notif_no_leidas,
        now_date=datetime.now().strftime("%Y-%m-%d"),
    )

# ── HELPERS ────────────────────────────────────────────────────────────────────

def procesar_accesorios(form, rango=30):
    lineas = []
    for i in range(1, rango + 1):
        nombre = form.get(f"acc_check_{i}")
        if nombre:
            cantidad   = form.get(f"acc_cant_{i}")   or "1"
            referencia = form.get(f"acc_ref_{i}")    or "N/A"
            estado     = form.get(f"acc_estado_{i}") or "Bueno"
            lineas.append(f"{cantidad}x {nombre} ({referencia}) [{estado}]")
    return " | ".join(lineas)

def procesar_recepcion(form, rango=40):
    lineas = []
    for i in range(1, rango + 1):
        nombre = form.get(f"acc_check_{i}")
        if nombre:
            cantidad = form.get(f"acc_cant_{i}") or "0"
            nota     = form.get(f"acc_nota_{i}") or "OK"
            lineas.append(f"{cantidad}x {nombre} ({nota})")
    return " | ".join(lineas) or "REVISIÓN REALIZADA (Sin novedades)"

def id_valido(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None

def registrar_notificacion(conn, modulo, orden_id, mensaje, estado_ant=None, estado_new=None):
    conn.execute(
        "INSERT INTO notificaciones (modulo, orden_id, mensaje, estado_ant, estado_new) "
        "VALUES (?, ?, ?, ?, ?)",
        (modulo, orden_id, mensaje, estado_ant, estado_new)
    )

# ── AUTENTICACIÓN ──────────────────────────────────────────────────────────────

@app.route("/login", methods=["GET", "POST"])
def login():
    if usuario_actual() is not None:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db_connection()
        try:
            user = conn.execute(
                "SELECT * FROM usuarios WHERE username=? AND activo=1", (username,)
            ).fetchone()
        finally:
            conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session.permanent = True
            flash(f"Bienvenido, {user['nombre']}", "success")
            destino = request.args.get("next") or url_for("index")
            return redirect(destino)

        flash("Usuario o contraseña incorrectos", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Sesión cerrada", "info")
    return redirect(url_for("login"))


@app.route("/usuarios", methods=["GET", "POST"])
@admin_required
def usuarios():
    conn = get_db_connection()
    try:
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            nombre   = request.form.get("nombre",   "").strip()
            password = request.form.get("password", "")
            rol      = request.form.get("rol", "operador")

            if not username or not nombre or len(password) < 6:
                flash("Completa usuario, nombre y contraseña (mín. 6 caracteres)", "danger")
            else:
                try:
                    conn.execute(
                        "INSERT INTO usuarios (username,password_hash,nombre,rol,activo,creado) "
                        "VALUES (?,?,?,?,1,?)",
                        (username, generate_password_hash(password), nombre,
                         "admin" if rol == "admin" else "operador",
                         datetime.now().strftime("%Y-%m-%d")),
                    )
                    conn.commit()
                    flash(f"Usuario '{username}' creado", "success")
                except sqlite3.IntegrityError:
                    flash("Ese nombre de usuario ya existe", "danger")

        lista_usuarios = conn.execute("SELECT * FROM usuarios ORDER BY id").fetchall()
    finally:
        conn.close()

    return render_template("usuarios.html", usuarios=lista_usuarios)


@app.route("/usuarios/<int:id>/toggle")
@admin_required
def toggle_usuario(id):
    if id == session.get("user_id"):
        flash("No puedes desactivar tu propio usuario", "warning")
        return redirect(url_for("usuarios"))

    conn = get_db_connection()
    try:
        conn.execute("UPDATE usuarios SET activo = 1 - activo WHERE id=?", (id,))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("usuarios"))


@app.route("/")
@login_required
def index():
    return render_template("layout.html")

# ── NOTIFICACIONES ─────────────────────────────────────────────────────────────

@app.route("/notificaciones")
@login_required
def notificaciones():
    conn = get_db_connection()
    try:
        lista = conn.execute(
            "SELECT * FROM notificaciones ORDER BY fecha DESC LIMIT 50"
        ).fetchall()
        conn.execute("UPDATE notificaciones SET leida=1")
        conn.commit()
    finally:
        conn.close()
    return render_template("notificaciones.html", notificaciones=lista)

@app.route("/notificaciones/json")
@login_required
def notificaciones_json():
    conn = get_db_connection()
    try:
        lista = conn.execute(
            "SELECT * FROM notificaciones WHERE leida=0 ORDER BY fecha DESC LIMIT 10"
        ).fetchall()
    finally:
        conn.close()
    return jsonify([dict(n) for n in lista])

# ── MÓDULO 1: INVENTARIO ───────────────────────────────────────────────────────

@app.route("/inventario", methods=["GET", "POST"])
@admin_required
def inventario():
    conn = get_db_connection()
    try:
        if request.method == "POST":
            tipo    = request.form.get("tipo", "fuente")
            marca_e = request.form.get("marca_e", "").strip()
            modelo_e= request.form.get("modelo_e","").strip()
            serial_e= request.form.get("serial_e","").strip() or None
            marca_a = request.form.get("marca_a", "").strip()
            modelo_a= request.form.get("modelo_a","").strip()
            serial_a= request.form.get("serial_a","").strip() or None

            # Validaciones por tipo
            if tipo == "fuente" and not serial_e:
                flash("El serial de la fuente es obligatorio.", "danger")
                return redirect(url_for("inventario"))
            if tipo == "alimentador" and not serial_a:
                flash("El serial del alimentador es obligatorio.", "danger")
                return redirect(url_for("inventario"))
            if tipo == "ambos" and (not serial_e or not serial_a):
                flash("Para 'Ambos' se requieren los dos seriales.", "danger")
                return redirect(url_for("inventario"))

            # Al registrar solo alimentador, no se guarda fuente
            if tipo == "alimentador":
                marca_e = ""; modelo_e = ""; serial_e = None
            if tipo == "fuente":
                marca_a = ""; modelo_a = ""; serial_a = None

            try:
                conn.execute(
                    "INSERT INTO inventario "
                    "(tipo,marca_e,modelo_e,serial_e,marca_a,modelo_a,serial_a,estado,fecha_registro) "
                    "VALUES (?,?,?,?,?,?,?,'Disponible',?)",
                    (tipo, marca_e, modelo_e, serial_e,
                     marca_a, modelo_a, serial_a,
                     datetime.now().strftime("%Y-%m-%d")),
                )
                conn.commit()
                flash("Equipo registrado con éxito.", "success")
            except sqlite3.IntegrityError:
                flash("Error: el serial ya existe en el inventario.", "danger")

            return redirect(url_for("inventario"))

        filtro = request.args.get("filtro", "todos")
        q      = request.args.get("q", "").strip()

        query = "SELECT * FROM inventario WHERE 1=1"
        params = []
        if filtro != "todos":
            query += " AND tipo = ?"
            params.append(filtro)
        if q:
            query += " AND (serial_e LIKE ? OR serial_a LIKE ? OR marca_e LIKE ? OR marca_a LIKE ?)"
            params += [f"%{q}%"] * 4
        query += " ORDER BY id DESC"

        equipos = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    return render_template("inventario.html", equipos=equipos, filtro=filtro, q=q)


@app.route("/inventario/<int:iid>/editar", methods=["GET", "POST"])
@admin_required
def editar_inventario(iid):
    conn = get_db_connection()
    try:
        equipo = conn.execute("SELECT * FROM inventario WHERE id=?", (iid,)).fetchone()
        if not equipo:
            flash("Equipo no encontrado.", "danger")
            return redirect(url_for("inventario"))

        if request.method == "POST":
            marca_e = request.form.get("marca_e", "").strip()
            modelo_e= request.form.get("modelo_e","").strip()
            serial_e= request.form.get("serial_e","").strip() or None
            marca_a = request.form.get("marca_a", "").strip()
            modelo_a= request.form.get("modelo_a","").strip()
            serial_a= request.form.get("serial_a","").strip() or None
            try:
                conn.execute(
                    "UPDATE inventario SET marca_e=?,modelo_e=?,serial_e=?,"
                    "marca_a=?,modelo_a=?,serial_a=? WHERE id=?",
                    (marca_e,modelo_e,serial_e,marca_a,modelo_a,serial_a,iid)
                )
                conn.commit()
                flash(f"Equipo #{iid} actualizado correctamente.", "success")
            except sqlite3.IntegrityError:
                flash("Error: ese número de serial ya existe en otro equipo del inventario.", "danger")
            return redirect(url_for("inventario"))
    finally:
        conn.close()

    return render_template("editar_inventario.html", equipo=equipo)

# ── MÓDULO 2: ALQUILER ─────────────────────────────────────────────────────────

@app.route("/alquiler", methods=["GET", "POST"])
@operador_required
def alquiler():
    conn = get_db_connection()
    try:
        if request.method == "POST":
            equipo_id  = id_valido(request.form.get("equipo_id"))
            alim_id    = id_valido(request.form.get("alim_id"))
            cliente    = request.form.get("cliente", "").strip()
            f_salida   = request.form.get("fecha_salida")
            firma_b64  = request.form.get("firma_b64")
            accesorios = procesar_accesorios(request.form)

            if not equipo_id and not alim_id:
                flash("Selecciona al menos una fuente o un alimentador.", "danger")
                return redirect(url_for("alquiler"))
            if not cliente:
                flash("El nombre del cliente es obligatorio.", "danger")
                return redirect(url_for("alquiler"))

            try:
                cur = conn.execute(
                    "INSERT INTO alquileres "
                    "(equipo_id,alim_id,empresa_cliente,fecha_salida,accesorios,firma,estado) "
                    "VALUES (?,?,?,?,?,?,'Alquilado')",
                    (equipo_id, alim_id, cliente, f_salida, accesorios, firma_b64),
                )
                nuevo_id = cur.lastrowid

                if equipo_id:
                    conn.execute(
                        "UPDATE inventario SET estado='Alquilado' WHERE id=?", (equipo_id,)
                    )
                if alim_id:
                    conn.execute(
                        "UPDATE inventario SET estado='Alquilado' WHERE id=?", (alim_id,)
                    )

                registrar_notificacion(
                    conn, "Alquiler", nuevo_id,
                    f"Nueva orden #{nuevo_id} creada para {cliente}",
                    None, "Alquilado"
                )
                conn.commit()
                return redirect(url_for("imprimir_alquiler", id=nuevo_id))

            except Exception as e:
                conn.rollback()
                flash(f"Error al procesar el alquiler: {e}", "danger")
                return redirect(url_for("alquiler"))

        # ── GET: datos para el formulario ──────────────────────────────────────
        fuentes = conn.execute(
            "SELECT * FROM inventario WHERE estado='Disponible' AND tipo IN ('fuente','ambos') ORDER BY marca_e"
        ).fetchall()
        alimentadores = conn.execute(
            "SELECT * FROM inventario WHERE estado='Disponible' AND tipo IN ('alimentador','ambos') ORDER BY marca_a"
        ).fetchall()

        alquileres_activos = conn.execute("""
            SELECT a.id, a.empresa_cliente, a.fecha_salida, a.fecha_ingreso,
                   a.accesorios_regreso, a.estado,
                   f.marca_e, f.modelo_e, f.serial_e,
                   al.marca_a, al.modelo_a, al.serial_a
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE a.estado IN ('Alquilado','Revision','Ingreso')
            ORDER BY a.id DESC
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "alquiler.html",
        fuentes=fuentes,
        alimentadores=alimentadores,
        fuentes_json=[dict(r) for r in fuentes],
        alim_json=[dict(r) for r in alimentadores],
        alquileres=alquileres_activos,
        fecha_hoy=datetime.now().strftime("%Y-%m-%d"),
    )


@app.route("/imprimir_alquiler/<int:id>")
@operador_required
def imprimir_alquiler(id):
    conn = get_db_connection()
    try:
        orden = conn.execute("""
            SELECT a.*,
                   f.marca_e,  f.modelo_e,  f.serial_e,
                   al.marca_a, al.modelo_a, al.serial_a
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE a.id=?
        """, (id,)).fetchone()
    finally:
        conn.close()

    if orden:
        return render_template("recibo_alquiler.html", orden=orden)
    return "Recibo no encontrado", 404

# ── ESTADOS ALQUILER ───────────────────────────────────────────────────────────

@app.route("/alquiler/<int:id>/estado", methods=["POST"])
@operador_required
def cambiar_estado_alquiler(id):
    """
    Maneja los cambios de estado de alquiler con lógica de cambio parcial.
    Alquilado -> Revision -> Ingreso (libera equipos)
    En Ingreso: si sólo regresa una parte, registra cambio en la misma orden.
    """
    nuevo_estado = request.form.get("nuevo_estado")
    estados_validos = ["Alquilado", "Revision", "Ingreso"]

    if nuevo_estado not in estados_validos:
        flash("Estado no válido.", "danger")
        return redirect(url_for("alquiler"))

    conn = get_db_connection()
    try:
        alq = conn.execute("""
            SELECT a.*, f.serial_e AS sn_fuente, al.serial_a AS sn_alim
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE a.id=?
        """, (id,)).fetchone()

        if not alq:
            flash("Alquiler no encontrado.", "danger")
            return redirect(url_for("alquiler"))

        estado_actual = alq["estado"]
        fecha_hoy = datetime.now().strftime("%Y-%m-%d")

        # ── Transición a Revision ─────────────────────────────────────────────
        if nuevo_estado == "Revision" and estado_actual == "Alquilado":
            conn.execute(
                "UPDATE alquileres SET estado='Revision' WHERE id=?", (id,)
            )
            registrar_notificacion(
                conn, "Alquiler", id,
                f"Orden #{id} ({alq['empresa_cliente']}) cambió a REVISIÓN",
                "Alquilado", "Revision"
            )

        # ── Transición a Ingreso ──────────────────────────────────────────────
        elif nuevo_estado == "Ingreso" and estado_actual == "Revision":
            liberar_fuente = request.form.get("liberar_fuente") == "1"
            liberar_alim   = request.form.get("liberar_alim")   == "1"
            nuevo_serial_fuente = request.form.get("nuevo_serial_fuente", "").strip()
            nuevo_serial_alim   = request.form.get("nuevo_serial_alim",   "").strip()
            fecha_ingreso = request.form.get("fecha_ingreso", fecha_hoy)

            # Caso: ambos salieron pero sólo regresa uno (CAMBIO)
            ambos_salieron = alq["equipo_id"] and alq["alim_id"]

            if ambos_salieron and liberar_fuente and not liberar_alim and nuevo_serial_alim:
                # Cambio de alimentador
                nuevo_alim = conn.execute(
                    "SELECT * FROM inventario WHERE serial_a=? AND estado='Disponible'",
                    (nuevo_serial_alim,)
                ).fetchone()
                if not nuevo_alim:
                    flash(f"Serial de alimentador '{nuevo_serial_alim}' no encontrado o no disponible.", "danger")
                    return redirect(url_for("alquiler"))
                conn.execute(
                    "UPDATE alquileres SET alim_id=? WHERE id=?", (nuevo_alim["id"], id)
                )
                conn.execute(
                    "UPDATE inventario SET estado='Disponible' WHERE id=?", (alq["alim_id"],)
                )
                conn.execute(
                    "UPDATE inventario SET estado='Alquilado' WHERE id=?", (nuevo_alim["id"],)
                )
                flash(f"Cambio de alimentador registrado en orden #{id}.", "info")

            elif ambos_salieron and liberar_alim and not liberar_fuente and nuevo_serial_fuente:
                # Cambio de fuente
                nueva_fuente = conn.execute(
                    "SELECT * FROM inventario WHERE serial_e=? AND estado='Disponible'",
                    (nuevo_serial_fuente,)
                ).fetchone()
                if not nueva_fuente:
                    flash(f"Serial de fuente '{nuevo_serial_fuente}' no encontrado o no disponible.", "danger")
                    return redirect(url_for("alquiler"))
                conn.execute(
                    "UPDATE alquileres SET equipo_id=? WHERE id=?", (nueva_fuente["id"], id)
                )
                conn.execute(
                    "UPDATE inventario SET estado='Disponible' WHERE id=?", (alq["equipo_id"],)
                )
                conn.execute(
                    "UPDATE inventario SET estado='Alquilado' WHERE id=?", (nueva_fuente["id"],)
                )
                flash(f"Cambio de fuente registrado en orden #{id}.", "info")

            else:
                # Liberación normal (ambos o uno)
                if liberar_fuente and alq["equipo_id"]:
                    conn.execute(
                        "UPDATE inventario SET estado='Disponible' WHERE id=?", (alq["equipo_id"],)
                    )
                if liberar_alim and alq["alim_id"]:
                    conn.execute(
                        "UPDATE inventario SET estado='Disponible' WHERE id=?", (alq["alim_id"],)
                    )

                conn.execute(
                    "UPDATE alquileres SET estado='Ingreso', fecha_ingreso=?, fecha_revision=? WHERE id=?",
                    (fecha_ingreso, fecha_hoy, id)
                )
                registrar_notificacion(
                    conn, "Alquiler", id,
                    f"Orden #{id} ({alq['empresa_cliente']}) INGRESÓ el {fecha_ingreso}",
                    "Revision", "Ingreso"
                )

        conn.commit()
    except Exception as e:
        conn.rollback()
        flash(f"Error al cambiar estado: {e}", "danger")
    finally:
        conn.close()

    return redirect(url_for("alquiler"))


@app.route("/recepcion/<int:id>", methods=["GET", "POST"])
@operador_required
def recepcion(id):
    conn = get_db_connection()
    try:
        if request.method == "POST":
            resultado = procesar_recepcion(request.form)
            conn.execute(
                "UPDATE alquileres SET accesorios_regreso=? WHERE id=?", (resultado, id)
            )
            conn.commit()
            flash("Recepción de accesorios registrada.", "success")
            return redirect(url_for("alquiler"))

        orden = conn.execute("SELECT * FROM alquileres WHERE id=?", (id,)).fetchone()
    finally:
        conn.close()

    if not orden:
        return "Alquiler no encontrado", 404

    return render_template("recepcion.html", orden=orden)



# ── CAMBIO DE EQUIPO (sub-orden dentro de alquiler) ───────────────────────────

@app.route("/alquiler/<int:id>/cambio", methods=["GET", "POST"])
@operador_required
def cambio_equipo(id):
    """
    Registra la sustitución de una fuente o alimentador dentro de una orden
    de alquiler activa. El equipo que regresa queda Disponible; el nuevo sale
    como Alquilado. Se crea una fila en cambios_equipo (sub-orden).
    """
    conn = get_db_connection()
    try:
        # Cargar la orden principal con los datos actuales de inventario
        alq = conn.execute("""
            SELECT a.*,
                   f.serial_e,  f.marca_e,  f.modelo_e,  f.id AS fid,
                   al.serial_a, al.marca_a, al.modelo_a, al.id AS aid
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE a.id = ?
        """, (id,)).fetchone()

        if not alq:
            flash("Orden no encontrada.", "danger")
            return redirect(url_for("alquiler"))

        if alq["estado"] not in ("Alquilado", "Revision"):
            flash("Solo se puede hacer un cambio en órdenes Alquilado o en Revisión.", "warning")
            return redirect(url_for("alquiler"))

        if request.method == "POST":
            tipo_cambio  = request.form.get("tipo_cambio")      # 'fuente' o 'alimentador'
            inv_entra_id = id_valido(request.form.get("inv_entra_id"))
            observacion  = request.form.get("observacion", "").strip()
            fecha_cambio = request.form.get("fecha_cambio", datetime.now().strftime("%Y-%m-%d"))

            if not tipo_cambio or not inv_entra_id:
                flash("Selecciona el tipo de cambio y el equipo de reemplazo.", "danger")
                return redirect(url_for("cambio_equipo", id=id))

            # Determinar qué equipo SALE (regresa a bodega)
            if tipo_cambio == "fuente":
                if not alq["equipo_id"]:
                    flash("Esta orden no tiene fuente para cambiar.", "warning")
                    return redirect(url_for("cambio_equipo", id=id))
                inv_sale_id  = alq["equipo_id"]
                serial_sale  = alq["serial_e"]
            else:
                if not alq["alim_id"]:
                    flash("Esta orden no tiene alimentador para cambiar.", "warning")
                    return redirect(url_for("cambio_equipo", id=id))
                inv_sale_id  = alq["alim_id"]
                serial_sale  = alq["serial_a"]

            # Verificar que el equipo entrante esté disponible
            nuevo_eq = conn.execute(
                "SELECT * FROM inventario WHERE id=? AND estado='Disponible'",
                (inv_entra_id,)
            ).fetchone()
            if not nuevo_eq:
                flash("El equipo seleccionado no está disponible.", "danger")
                return redirect(url_for("cambio_equipo", id=id))

            serial_entra = nuevo_eq["serial_e"] if tipo_cambio == "fuente" else nuevo_eq["serial_a"]
            # Registrar sub-orden de cambio
            cur = conn.execute("""
                INSERT INTO cambios_equipo
                (alquiler_id, tipo_cambio, inv_sale_id, inv_entra_id,
                 serial_sale, serial_entra, fecha_cambio, observacion)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (id, tipo_cambio, inv_sale_id, inv_entra_id,
                  serial_sale, serial_entra, fecha_cambio, observacion))
            cambio_id = cur.lastrowid

            # Actualizar inventarios
            conn.execute("UPDATE inventario SET estado='Disponible' WHERE id=?", (inv_sale_id,))
            conn.execute("UPDATE inventario SET estado='Alquilado'  WHERE id=?", (inv_entra_id,))

            # Actualizar la orden de alquiler con el nuevo equipo
            if tipo_cambio == "fuente":
                conn.execute("UPDATE alquileres SET equipo_id=? WHERE id=?", (inv_entra_id, id))
            else:
                conn.execute("UPDATE alquileres SET alim_id=? WHERE id=?", (inv_entra_id, id))

            registrar_notificacion(
                conn, "Alquiler", id,
                f"Cambio de {tipo_cambio} en orden #{id}: {serial_sale} → {serial_entra}",
                None, None
            )
            conn.commit()
            flash(f"Cambio de {tipo_cambio} registrado correctamente (sub-orden #{cambio_id}).", "success")
            return redirect(url_for("imprimir_cambio", cambio_id=cambio_id))

        # GET — preparar listas de disponibles según lo que tiene la orden
        fuentes_disp = []
        alims_disp   = []
        if alq["equipo_id"]:  # tiene fuente → mostrar fuentes disponibles para cambio
            fuentes_disp = conn.execute(
                "SELECT * FROM inventario WHERE estado='Disponible' AND tipo IN ('fuente','ambos') ORDER BY marca_e"
            ).fetchall()
        if alq["alim_id"]:    # tiene alimentador → mostrar alimentadores disponibles
            alims_disp = conn.execute(
                "SELECT * FROM inventario WHERE estado='Disponible' AND tipo IN ('alimentador','ambos') ORDER BY marca_a"
            ).fetchall()
        # Historial de cambios previos de esta orden
        cambios_previos = conn.execute("""
            SELECT c.*,
                   es.marca_e AS sale_marca_e, es.serial_e AS sale_sn_e,
                   es.marca_a AS sale_marca_a, es.serial_a AS sale_sn_a,
                   ee.marca_e AS entra_marca_e, ee.serial_e AS entra_sn_e,
                   ee.marca_a AS entra_marca_a, ee.serial_a AS entra_sn_a
            FROM cambios_equipo c
            LEFT JOIN inventario es ON c.inv_sale_id  = es.id
            LEFT JOIN inventario ee ON c.inv_entra_id = ee.id
            WHERE c.alquiler_id = ?
            ORDER BY c.id DESC
        """, (id,)).fetchall()

    finally:
        conn.close()

    return render_template(
        "cambio_equipo.html",
        alq=alq,
        fuentes_disp=fuentes_disp,
        alims_disp=alims_disp,
        cambios_previos=cambios_previos,
        fecha_hoy=datetime.now().strftime("%Y-%m-%d"),
    )


@app.route("/imprimir_cambio/<int:cambio_id>")
@operador_required
def imprimir_cambio(cambio_id):
    conn = get_db_connection()
    try:
        cambio = conn.execute("""
            SELECT c.*,
                   a.empresa_cliente, a.fecha_salida, a.id AS alquiler_id,
                   es.marca_e AS sale_marca_e, es.modelo_e AS sale_modelo_e,
                   es.serial_e AS sale_sn_e,
                   es.marca_a AS sale_marca_a, es.modelo_a AS sale_modelo_a,
                   es.serial_a AS sale_sn_a,
                   ee.marca_e AS entra_marca_e, ee.modelo_e AS entra_modelo_e,
                   ee.serial_e AS entra_sn_e,
                   ee.marca_a AS entra_marca_a, ee.modelo_a AS entra_modelo_a,
                   ee.serial_a AS entra_sn_a
            FROM cambios_equipo c
            JOIN alquileres a     ON c.alquiler_id  = a.id
            LEFT JOIN inventario es ON c.inv_sale_id  = es.id
            LEFT JOIN inventario ee ON c.inv_entra_id = ee.id
            WHERE c.id = ?
        """, (cambio_id,)).fetchone()
    finally:
        conn.close()

    if not cambio:
        return "Sub-orden no encontrada", 404

    return render_template("recibo_cambio.html", cambio=cambio)

@app.route("/historial_alquileres")
@login_required
def historial_alquileres():
    conn = get_db_connection()
    try:
        q     = request.args.get("q", "").strip()
        desde = request.args.get("desde", "")
        hasta = request.args.get("hasta", "")

        query = """
            SELECT a.*,
                   f.marca_e,  f.modelo_e,  f.serial_e,
                   al.marca_a, al.modelo_a, al.serial_a,
                   CASE
                       WHEN a.fecha_salida IS NULL THEN NULL
                       WHEN a.fecha_ingreso IS NOT NULL
                            THEN CAST(julianday(a.fecha_ingreso) - julianday(a.fecha_salida) AS INTEGER)
                       ELSE CAST(julianday('now') - julianday(a.fecha_salida) AS INTEGER)
                   END AS dias_alquiler
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE 1=1
        """
        params = []
        if q:
            query += " AND (a.empresa_cliente LIKE ? OR f.serial_e LIKE ? OR al.serial_a LIKE ?)"
            params += [f"%{q}%"] * 3
        if desde:
            query += " AND a.fecha_salida >= ?"
            params.append(desde)
        if hasta:
            query += " AND a.fecha_salida <= ?"
            params.append(hasta)

        query += " ORDER BY a.id DESC LIMIT 200"
        ordenes = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    return render_template("historial_alquileres.html", ordenes=ordenes, q=q, desde=desde, hasta=hasta)

# ── MÓDULO 3: MANTENIMIENTO ────────────────────────────────────────────────────

@app.route("/mantenimiento", methods=["GET", "POST"])
@operador_required
def mantenimiento():
    conn = get_db_connection()
    try:
        if request.method == "POST":
            m_e   = request.form.get("marca_e")
            mod_e = request.form.get("modelo_e")
            s_e   = request.form.get("serial_e","").strip() or None
            m_a   = request.form.get("marca_a")
            mod_a = request.form.get("modelo_a")
            s_a   = request.form.get("serial_a","").strip() or None
            cliente   = request.form.get("cliente")
            fecha_ing = request.form.get("fecha_ingreso")
            falla     = request.form.get("falla")
            firma_b64 = request.form.get("firma_b64")
            accesorios= procesar_accesorios(request.form)

            if not s_e and not s_a:
                flash("Debe registrar al menos un serial.", "danger")
            else:
                cur = conn.execute(
                    "INSERT INTO mantenimiento "
                    "(marca_e,modelo_e,serial_e,marca_a,modelo_a,serial_a,"
                    "empresa_cliente,fecha_ingreso,falla,accesorios,firma,estado) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,'Ingreso')",
                    (m_e,mod_e,s_e,m_a,mod_a,s_a,cliente,fecha_ing,falla,accesorios,firma_b64),
                )
                nuevo_id = cur.lastrowid
                registrar_notificacion(
                    conn, "Mantenimiento", nuevo_id,
                    f"Nueva orden de mantenimiento #{nuevo_id} para {cliente}",
                    None, "Ingreso"
                )
                conn.commit()
                flash("Orden de mantenimiento abierta.", "warning")
                return redirect(url_for("imprimir_mantenimiento", id=nuevo_id))

        servicios = conn.execute("""
            SELECT * FROM mantenimiento
            ORDER BY
                CASE estado
                    WHEN 'Ingreso'      THEN 1
                    WHEN 'Diagnostico'  THEN 2
                    WHEN 'Reparacion'   THEN 3
                    WHEN 'Salida'       THEN 4
                    ELSE 5
                END ASC, id DESC
        """).fetchall()
    finally:
        conn.close()

    return render_template("mantenimiento.html", servicios=servicios)


@app.route("/mantenimiento/<int:id>/estado", methods=["POST"])
@operador_required
def avanzar_estado_manto(id):
    """
    Ingreso → Diagnostico → Reparacion → Salida
    La fecha de ingreso se puede registrar en el cambio Revision→Ingreso (alquiler).
    En mantenimiento la fecha de salida se registra en el estado Salida.
    """
    nuevo_estado  = request.form.get("nuevo_estado")
    estados_validos = ["Ingreso", "Diagnostico", "Reparacion", "Salida"]

    conn = get_db_connection()
    try:
        serv = conn.execute("SELECT * FROM mantenimiento WHERE id=?", (id,)).fetchone()
        if not serv:
            flash("Orden no encontrada.", "danger")
            return redirect(url_for("mantenimiento"))

        if nuevo_estado not in estados_validos:
            flash("Estado no válido.", "danger")
            return redirect(url_for("mantenimiento"))

        extra_sets = ""
        extra_params = []

        if nuevo_estado == "Salida":
            fecha_salida = request.form.get("fecha_salida", datetime.now().strftime("%Y-%m-%d"))
            extra_sets = ", fecha_salida=?"
            extra_params.append(fecha_salida)

        conn.execute(
            f"UPDATE mantenimiento SET estado=?{extra_sets} WHERE id=?",
            [nuevo_estado] + extra_params + [id]
        )

        registrar_notificacion(
            conn, "Mantenimiento", id,
            f"Orden #{id} ({serv['empresa_cliente']}) → {nuevo_estado}",
            serv["estado"], nuevo_estado
        )
        conn.commit()
        flash(f"Orden #{id} pasó a {nuevo_estado}.", "info")
    except Exception as e:
        conn.rollback()
        flash(f"Error: {e}", "danger")
    finally:
        conn.close()

    return redirect(url_for("mantenimiento"))


@app.route("/cargar_repuestos/<int:id>", methods=["POST"])
@operador_required
def cargar_repuestos(id):
    repuestos = request.form.get("repuestos_instalados")
    conn = get_db_connection()
    try:
        conn.execute(
            "UPDATE mantenimiento SET repuestos_reparacion=?, estado='Reparacion' WHERE id=?",
            (repuestos, id)
        )
        registrar_notificacion(
            conn, "Mantenimiento", id,
            f"Orden #{id}: repuestos cargados → Reparacion",
            "Diagnostico", "Reparacion"
        )
        conn.commit()
        flash(f"Repuestos registrados. Orden #{id} en REPARACIÓN.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error: {e}", "danger")
    finally:
        conn.close()

    return redirect(url_for("mantenimiento"))


@app.route("/imprimir_mantenimiento/<int:id>")
@operador_required
def imprimir_mantenimiento(id):
    conn = get_db_connection()
    try:
        orden = conn.execute("SELECT * FROM mantenimiento WHERE id=?", (id,)).fetchone()
    finally:
        conn.close()

    if orden:
        return render_template("recibo_mantenimiento.html", orden=orden)
    return "Orden no encontrada", 404

# ── MÓDULO 4: REPORTES ─────────────────────────────────────────────────────────

@app.route("/reportes")
@login_required
def reportes():
    conn = get_db_connection()
    try:
        total_equipos   = conn.execute("SELECT COUNT(*) FROM inventario").fetchone()[0]
        total_fuentes   = conn.execute("SELECT COUNT(*) FROM inventario WHERE tipo='fuente'").fetchone()[0]
        total_alim      = conn.execute("SELECT COUNT(*) FROM inventario WHERE tipo='alimentador'").fetchone()[0]

        resumen_inventario  = conn.execute(
            "SELECT estado, COUNT(*) as total FROM inventario GROUP BY estado"
        ).fetchall()
        resumen_tipo_inv    = conn.execute(
            "SELECT tipo, COUNT(*) as total FROM inventario GROUP BY tipo"
        ).fetchall()
        mantenimiento_activo = conn.execute(
            "SELECT COUNT(*) FROM mantenimiento WHERE estado != 'Salida'"
        ).fetchone()[0]
        resumen_mantenimiento = conn.execute(
            "SELECT estado, COUNT(*) as total FROM mantenimiento GROUP BY estado"
        ).fetchall()

        duracion_promedio = conn.execute("""
            SELECT AVG(julianday(fecha_ingreso)-julianday(fecha_salida)) AS promedio
            FROM alquileres
            WHERE fecha_ingreso IS NOT NULL AND fecha_salida IS NOT NULL
        """).fetchone()["promedio"]

        equipos_mas_alquilados = conn.execute("""
            SELECT COALESCE(f.marca_e,'') AS marca_e,
                   COALESCE(f.modelo_e,'') AS modelo_e,
                   COALESCE(f.serial_e,'') AS serial_e,
                   COALESCE(al.marca_a,'') AS marca_a,
                   COALESCE(al.serial_a,'') AS serial_a,
                   COUNT(a.id) AS veces
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            GROUP BY a.equipo_id, a.alim_id
            ORDER BY veces DESC LIMIT 5
        """).fetchall()

        clientes_frecuentes = conn.execute("""
            SELECT empresa_cliente, COUNT(*) AS total
            FROM alquileres
            GROUP BY empresa_cliente
            ORDER BY total DESC LIMIT 5
        """).fetchall()

        equipos_disponibles_lista = conn.execute(
            "SELECT * FROM inventario WHERE estado='Disponible' ORDER BY tipo,marca_e,marca_a"
        ).fetchall()

        ultimos_10 = conn.execute("""
            SELECT a.id, a.empresa_cliente, a.fecha_salida, a.fecha_ingreso, a.estado,
                   f.marca_e, f.modelo_e, f.serial_e,
                   al.marca_a, al.serial_a
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            ORDER BY a.id DESC LIMIT 10
        """).fetchall()

        # Filtros
        filtro_equipo  = request.args.get("filtro_equipo",  "").strip()
        filtro_empresa = request.args.get("filtro_empresa", "").strip()
        filtro_serial  = request.args.get("filtro_serial",  "").strip()
        q_eq = f"%{filtro_equipo}%";  q_emp = f"%{filtro_empresa}%"
        q_sn = f"%{filtro_serial}%"

        detalle_alquileres = conn.execute("""
            SELECT a.id, a.empresa_cliente, a.fecha_salida, a.fecha_ingreso, a.estado,
                   f.marca_e, f.modelo_e, f.serial_e,
                   al.marca_a, al.modelo_a, al.serial_a
            FROM alquileres a
            LEFT JOIN inventario f  ON a.equipo_id = f.id
            LEFT JOIN inventario al ON a.alim_id   = al.id
            WHERE a.estado IN ('Alquilado','Revision','Ingreso')
            AND (f.marca_e LIKE ? OR f.modelo_e LIKE ? OR f.serial_e LIKE ?
                 OR al.marca_a LIKE ? OR al.serial_a LIKE ?)
            AND a.empresa_cliente LIKE ?
            AND (f.serial_e LIKE ? OR al.serial_a LIKE ?)
        """, (q_eq,q_eq,q_eq,q_eq,q_eq, q_emp, q_sn,q_sn)).fetchall()

        detalle_mantenimiento = conn.execute("""
            SELECT empresa_cliente, marca_e, modelo_e, serial_e,
                   marca_a, serial_a, estado, fecha_ingreso, fecha_salida
            FROM mantenimiento
            WHERE estado != 'Salida'
            AND (marca_e LIKE ? OR modelo_e LIKE ? OR serial_e LIKE ?
                 OR marca_a LIKE ? OR serial_a LIKE ?)
            AND (empresa_cliente LIKE ? OR empresa_cliente IS NULL)
        """, (q_eq,q_eq,q_eq,q_eq,q_eq, q_emp)).fetchall()

        # Serie temporal alquileres por mes
        alq_por_mes = conn.execute("""
            SELECT strftime('%Y-%m', fecha_salida) AS mes, COUNT(*) AS total
            FROM alquileres
            WHERE fecha_salida IS NOT NULL
            GROUP BY mes ORDER BY mes DESC LIMIT 12
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "reportes.html",
        total_equipos=total_equipos,
        total_fuentes=total_fuentes,
        total_alim=total_alim,
        resumen_inventario=resumen_inventario,
        resumen_tipo_inv=resumen_tipo_inv,
        resumen_mantenimiento=resumen_mantenimiento,
        mantenimiento_activo=mantenimiento_activo,
        duracion_promedio=round(duracion_promedio,1) if duracion_promedio else None,
        equipos_mas_alquilados=equipos_mas_alquilados,
        clientes_frecuentes=clientes_frecuentes,
        equipos_disponibles_lista=equipos_disponibles_lista,
        ultimos_alquileres=ultimos_10,
        detalle_alquileres=detalle_alquileres,
        detalle_mantenimiento=detalle_mantenimiento,
        filtro_equipo=filtro_equipo,
        filtro_empresa=filtro_empresa,
        filtro_serial=filtro_serial,
        alq_por_mes=alq_por_mes,
    )


# ── RESPALDO ───────────────────────────────────────────────────────────────────

@app.route("/respaldo")
@admin_required
def respaldar_bd():
    db_path = Config.DATABASE_PATH
    if not os.path.exists(db_path):
        return "Archivo de base de datos no encontrado.", 404

    fecha = datetime.now().strftime("%Y-%m-%d")
    return send_file(
        db_path,
        as_attachment=True,
        download_name=f"respaldo_soltecma_{fecha}.db",
        mimetype="application/x-sqlite3",
    )


if __name__ == "__main__":
    app.run(debug=Config.DEBUG, port=5000)
