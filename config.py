import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    # En producción define la variable de entorno SECRET_KEY con un valor
    # aleatorio propio (por ejemplo: python -c "import secrets; print(secrets.token_hex(32))")
    SECRET_KEY = os.environ.get("SECRET_KEY", "clave-temporal-cambiar-en-produccion")

    DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "sistema.db"))

    # DEBUG solo debe estar activo mientras se desarrolla, nunca en el negocio real
    DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"

    # Duración de la sesión de un usuario logueado (en minutos)
    SESSION_TIMEOUT_MINUTES = int(os.environ.get("SESSION_TIMEOUT_MINUTES", "480"))  # 8 horas
