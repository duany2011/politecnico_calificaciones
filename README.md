# Sistema de Gestión de Calificaciones

Politécnico Profesor Plinio Martínez, Santiago, República Dominicana.

Usa Python 3.12 y [uv](https://docs.astral.sh/uv/getting-started/installation/). En PowerShell, desde la raíz del proyecto:

```powershell
uv sync --locked
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Guarda la clave generada en `SECRET_KEY` dentro de `.env` si aún no hay una válida. En local, la base predeterminada es `instance/calificaciones.db` y las fotos se guardan en `instance/profile_photos/`.

Para una base local **nueva**:

```powershell
uv run flask --app run init-db
uv run flask --app run create-admin
```

El segundo comando pide las credenciales de forma interactiva. Inicia la aplicación con `uv run python run.py` y abre <http://127.0.0.1:5000/>. Ejecuta las pruebas con `uv run pytest -q`.

Si ya tienes una base SQLite local, ejecuta `uv run flask --app run init-db` para crear las tablas faltantes y conservar los datos existentes.

- `app/` contiene los módulos de Flask, los modelos, las plantillas y el catálogo de boletines.
- `public/static/` contiene los recursos públicos. Flask los sirve en local y Vercel los sirve por CDN.
- `migrations/` contiene las revisiones Alembic para PostgreSQL.
- `wsgi.py` es el punto de entrada de Vercel.

## Control de calificaciones académicas

En **Panel principal → Control de calificaciones**, selecciona el año escolar y marca las columnas que los docentes pueden editar. El permiso de cada columna se aplica a los cuatro grupos de competencias del registro MINERD. Las notas bloqueadas siguen visibles y los cambios de permisos quedan en la bitácora administrativa.

Los listados de matrícula se guardan localmente en `listados/`, que Git ignora. El script `scripts/matricular_desde_listado.py` también acepta una ruta con `--archivo`.

## Ensayo de migración a PostgreSQL

Usa una base PostgreSQL vacía de prueba y su **conexión directa** en la variable de proceso `MIGRATION_DATABASE_URL`. Conserva la copia de SQLite en un lugar privado. El ejemplo usa `instance/`, que está excluido de Git y Vercel.

```powershell
uv run python -m scripts.migrar_sqlite_postgres snapshot instance/calificaciones.db instance/ensayo.db
uv run alembic upgrade head
uv run alembic check
uv run python -m scripts.migrar_sqlite_postgres importar instance/ensayo.db
uv run python -m scripts.migrar_sqlite_postgres importar instance/ensayo.db --aplicar
```

El comando sin `--aplicar` comprueba la carga y la revierte. Con esa opción guarda los registros tras verificar sus valores y reajustar las secuencias. La importación rechaza bases que ya tienen registros. Para arrancar Flask sobre la base de ensayo, usa esa URL en `DATABASE_URL` en la sesión local.

Para ejecutar la suite sobre PostgreSQL, configura `PLINIO_TEST_DATABASE_URL` con otra base de pruebas y ejecuta `uv run pytest -q`. La suite crea y elimina esquemas de prueba independientes. El comando heredado `migrate-enrollment-order` se prueba en SQLite.

Para trasladar datos en producción, detén primero las escrituras en SQLite y toma una copia final. Conserva el respaldo y repite el procedimiento sobre el destino definitivo. Si existen fotografías, copia también sus archivos al almacenamiento privado bajo `profile_photos/<nombre>`, conservando el nombre registrado en cada ficha.

## Vista previa en Vercel

Para la primera vista previa, usa Vercel CLI desde la raíz con el preset Flask. La lista de inclusión en `.vercelignore` excluye la base local, los listados y los respaldos. Si configuras el despliegue por Git, usa un repositorio de despliegue que contenga solo código y recursos públicos. Los commits anteriores a la limpieza todavía conservan el listado y los respaldos.

Configura por separado el entorno de vista previa y producción:

| Variable o servicio | Configuración |
| --- | --- |
| `PLINIO_HOSTED` | `1` |
| `SECRET_KEY` | Secreto aleatorio distinto por entorno |
| `DATABASE_URL` | URL PostgreSQL del pooler con TLS. Para Supabase, usa `sslmode=verify-full&sslrootcert=app/data/prod-ca-2021.crt` |
| Vercel Blob | Conecta un almacén privado distinto por entorno. El SDK utiliza las credenciales asignadas al proyecto |

Aplica Alembic desde una sesión administrativa antes de usar la app. Crea un administrador de prueba mediante `uv run flask --app wsgi create-admin` con `DATABASE_URL` apuntando a la base de vista previa. Usa datos ficticios allí y verifica acceso por roles, escrituras, boletines, PWA y fotos. Mantén el respaldo de la base y de las fotos en producción.
