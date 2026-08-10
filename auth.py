"""
Autenticación basada en sesiones Flask.
Roles: 'admin' (acceso total) | 'operador' (solo Alquiler y Mantenimiento)
"""
from functools import wraps
from flask import session, redirect, url_for, flash, g, request
from database import get_db_connection


def usuario_actual():
    if "user_id" not in session:
        return None
    if "usuario_actual" not in g:
        conn = get_db_connection()
        try:
            g.usuario_actual = conn.execute(
                "SELECT * FROM usuarios WHERE id=? AND activo=1", (session["user_id"],)
            ).fetchone()
        finally:
            conn.close()
    return g.usuario_actual


def login_required(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if usuario_actual() is None:
            flash("Debes iniciar sesión para continuar", "warning")
            return redirect(url_for("login", next=request.path))
        return vista(*args, **kwargs)
    return envoltura


def admin_required(vista):
    """Solo administradores."""
    @wraps(vista)
    def envoltura(*args, **kwargs):
        user = usuario_actual()
        if user is None:
            flash("Debes iniciar sesión para continuar", "warning")
            return redirect(url_for("login"))
        if user["rol"] != "admin":
            flash("No tienes permisos de administrador para esta acción.", "danger")
            return redirect(url_for("index"))
        return vista(*args, **kwargs)
    return envoltura


def operador_required(vista):
    """Operadores y administradores (Alquiler y Mantenimiento)."""
    @wraps(vista)
    def envoltura(*args, **kwargs):
        user = usuario_actual()
        if user is None:
            flash("Debes iniciar sesión para continuar", "warning")
            return redirect(url_for("login"))
        if user["rol"] not in ("admin", "operador"):
            flash("No tienes permisos para esta sección.", "danger")
            return redirect(url_for("index"))
        return vista(*args, **kwargs)
    return envoltura
