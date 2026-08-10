# SG-SOLTECMA — Sistema de gestión (versión mejorada)

Sistema interno para inventario, alquiler y mantenimiento de equipos.

## Cómo iniciar

1. Doble clic en `Iniciar_Sistema.bat` (o `python app.py` desde la carpeta del proyecto).
2. Se abrirá el navegador en `http://127.0.0.1:5000`.
3. La primera vez, el sistema crea automáticamente un usuario administrador:
   - **Usuario:** `admin`
   - **Contraseña:** `admin123`
   - Entra a **Usuarios** (menú superior) y crea tu propia cuenta / cambia esa contraseña de inmediato.

Si es la primera vez que usas este computador, instala las dependencias una sola vez:
```
pip install -r requirements.txt
```

## Qué cambió respecto a la versión anterior

**Seguridad**
- Se agregó un sistema de **login con usuarios y contraseñas** (antes cualquiera con acceso a la red podía entrar y modificar todo).
- Se eliminaron las rutas `/reparar_db`, `/reparar_seriales`, `/limpiar_alquileres_db`, `/arreglar_db`, `/arreglar_db_final`. Antes estaban abiertas al público: cualquiera que conociera esas direcciones podía alterar la base de datos sin ninguna confirmación. Su lógica ahora corre automáticamente y de forma segura cada vez que se inicia el sistema (ver `database.py`), no como páginas web.
- El respaldo de la base de datos (`/respaldo`) y la gestión de usuarios ahora solo son visibles y accesibles para el rol **administrador**.
- La clave secreta de la aplicación (`SECRET_KEY`) ahora se puede definir por variable de entorno en vez de estar fija en el código.
- `debug=True` ya no queda activado por defecto (exponía un depurador interactivo peligroso si el servidor quedaba accesible en red).

**Estabilidad / bugs corregidos**
- La ruta de respaldo (`/respaldo`) se caía siempre con error porque faltaban los `import os` y `import send_file`. Ya funciona.
- Se agregaron validaciones antes de guardar en inventario, alquiler y mantenimiento (antes podían quedar registros vacíos o el sistema se caía con un error genérico).
- Manejo de errores más consistente: cada conexión a la base de datos se cierra siempre, incluso si algo falla (antes algunas rutas podían dejar conexiones abiertas).

**Orden del proyecto**
- Se eliminaron los 9 scripts sueltos de reparación (`arreglar_db.py`, `reparar_db.py`, `migrar_estados.py`, `REPARAR_TODO.py`, etc.). Todos hacían básicamente lo mismo: parchar la base de datos a mano. Ahora `database.py` mantiene el esquema completo y aplica las migraciones necesarias automáticamente y sin duplicar código.
- El código de `app.py` se organizó en módulos: `config.py` (configuración), `database.py` (esquema y conexión), `auth.py` (login), `app.py` (rutas).
- Se quitó el código duplicado para procesar accesorios (estaba repetido en 2 rutas); ahora es una sola función reutilizable.

## Estructura del proyecto

```
app.py            Rutas de la aplicación (inventario, alquiler, mantenimiento, reportes)
auth.py           Login basado en sesiones y decoradores @login_required / @admin_required
config.py         Configuración (clave secreta, ruta de la base de datos)
database.py       Esquema de la base de datos y migraciones automáticas
sistema.db        Base de datos SQLite (con tus datos existentes)
templates/        Vistas HTML
static/           CSS e imágenes
recibos/          Carpeta para recibos generados
```

## Novedades (segunda ronda de mejoras)

- **Alquiler con autocompletado por Serial:** en el módulo Alquiler ahora escribes o seleccionas el **Serial** del equipo principal y del alimentador; Marca y Modelo se llenan automáticamente (igual que en Mantenimiento se ven los tres campos por separado, pero aquí se completan solos porque el equipo ya existe en tu inventario).
- **Confirmación antes de crear la orden:** tanto en Alquiler como en Mantenimiento, al hacer clic en el botón de guardar ahora aparece una ventana emergente con el resumen de la orden (cliente, equipo, fecha, accesorios) para confirmar antes de que se cree definitivamente.
- **Dashboard de Reportes mejorado:** la página de Reportes ahora incluye:
  - Tarjetas con indicadores clave (total de equipos, disponibles, alquilados, en taller, retrasados, días promedio de alquiler).
  - Gráfico de distribución del inventario y gráfico de órdenes de mantenimiento por estado.
  - Ranking de los 5 equipos más alquilados y los 5 clientes más frecuentes.
  - Tabla de equipos disponibles en este momento, junto a las de alquilados y en taller.
  - Se conservan los filtros de búsqueda que ya existían.

## Notas para producción

- Cambia `SECRET_KEY` por una variable de entorno propia:
  `set SECRET_KEY=una-clave-larga-y-aleatoria` (Windows) antes de iniciar.
- Haz respaldos periódicos con el botón **Respaldo** (solo admin) y guarda esas copias fuera del computador del taller.
- Si vas a exponer este sistema en la red local a varios computadores, considera migrar de SQLite a un servidor de base de datos (PostgreSQL/MySQL) más adelante, ya que SQLite no está pensado para muchos usuarios escribiendo al mismo tiempo.
