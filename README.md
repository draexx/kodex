# KODEX — Automated Code & Knowledge Evaluation System

API REST + frontend para sistemas de evaluación de estudiantes.
Backend: Flask + SQLAlchemy. Almacenamiento dual: JSON local (dev/tests) o
PostgreSQL (producción en Neon).

## Características

- Multi-examen: exámenes con estado (borrador/abierto/cerrado) y ventana de tiempo
- Un intento por examen: reenviar sobrescribe la respuesta anterior
- Autenticación por token por estudiante (`/auth`)
- Envío de respuestas en lote con validación estricta
- Calificación automática de preguntas de texto por palabras clave
- Calificación manual del profesor (preguntas de código)
- Panel del profesor en `/admin`: gestión de exámenes, preguntas y alumnos
- Las claves de respuesta nunca se exponen a los estudiantes
- Panel Swagger en `/docs`
- Persistencia en PostgreSQL (Neon) o JSON local

## Setup local (modo JSON, sin base de datos)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python init_questions.py          # crea data/questions_data.json
cp data/students.json.example data/students.json   # complétala con tus estudiantes
python app.py                     # sirve API + frontend en http://127.0.0.1:5000
```

La primera vez que arranca, KODEX genera un `token` aleatorio para cada
estudiante que no tenga uno y lo guarda en `students.json`. Esos tokens son
los que los estudiantes usan para ingresar.

## Setup con PostgreSQL (Neon u otro)

```bash
export DATABASE_URL="postgresql://user:pass@host/dbname?sslmode=require"
export ADMIN_TOKEN="tu-token-de-profesor"
python app.py
```

- Tablas `students`, `questions`, `answers` se crean solas (`create_all`).
- Si las tablas están vacías, se siembran desde `init_questions.py` y
  `students.json`/`ROSTER_JSON`.
- `STORAGE_BACKEND=json` fuerza modo JSON aunque `DATABASE_URL` exista.

## Deploy en Render

1. Conecta el repo en Render (detecta `render.yaml` o configura manual:
   build `pip install -r requirements.txt`, start `gunicorn app:app --workers 1 --threads 4 --timeout 60`).
2. Define `DATABASE_URL` (connection string de Neon) y `ADMIN_TOKEN` como
   env vars (secretas).
3. Define `ROSTER_JSON` con el JSON de estudiantes, o sube `students.json`
   como secret file.
4. El frontend se sirve desde el mismo servicio en `/` — no hace falta
   hosting aparte.

## API

| Endpoint | Auth | Descripción |
|---|---|---|
| `POST /auth` | token en body | Intercambia token por `{student_id, name}` |
| `GET /students` | admin o alumno | Lista de estudiantes |
| `GET /exams` | alumno o admin | Lista de exámenes con estado/ventana |
| `GET /exam/active` | alumno o admin | Examen activo actual |
| `GET /questions` | alumno o admin | Preguntas del examen activo (`?exam=` para admin) |
| `POST /submit` | `X-Auth-Token` | `{answers: {qid: texto}}` en lote |
| `GET /grade/<id>` | dueño o `X-Admin-Token` | Calificación con `total_score`, `percentage` |
| `GET /admin` | — | Panel del profesor (web) |
| `GET /admin/exams` | `X-Admin-Token` | Listar exámenes |
| `POST /admin/exams` | `X-Admin-Token` | Crear examen `{title, opens_at?, closes_at?}` |
| `POST /admin/exams/<id>` | `X-Admin-Token` | Actualizar `{status, opens_at, closes_at, ...}` |
| `GET/POST /admin/exams/<id>/questions` | `X-Admin-Token` | Listar/crear preguntas del examen |
| `DELETE /admin/questions/<id>` | `X-Admin-Token` | Eliminar pregunta |
| `GET /admin/overview` | `X-Admin-Token` | Resumen de estudiantes (`?exam=`) |
| `POST /admin/students` | `X-Admin-Token` | Crear estudiante `{name}` → devuelve token |
| `DELETE /admin/students/<id>` | `X-Admin-Token` | Eliminar estudiante y sus respuestas |
| `GET /admin/students/<id>` | `X-Admin-Token` | Detalle: respuestas, notas (`?exam=`) |
| `POST /admin/grade` | `X-Admin-Token` | Calificación manual `{exam?, student_id, question_id, score}` |

Headers: `X-Auth-Token` (token del estudiante), `X-Admin-Token` (profesor).

### Panel del profesor (`/admin`)

- Login con `ADMIN_TOKEN`
- Selector de examen: crear, abrir/cerrar/borrador, ventana de tiempo
- Gestión de preguntas por examen (crear/eliminar, keywords de texto)
- Crear estudiantes: se genera el token automáticamente (ya no hace falta
  editar `students.json` ni redesplegar)
- Tabla con calificación, pendientes y token copiable de cada alumno
- Detalle por estudiante con calificación manual de preguntas de código

### Esquema de base de datos (v2)

```
exams(id, title, description, opens_at, closes_at, status, created_at)
questions(id, exam_id→exams, section, position, question, points, type,
          answer_key JSON, test_cases JSON)
students(id, name, token, created_at)
answers(exam_id, student_id, question_id) PK compuesta,
        answer, submitted_at, graded, score, graded_by, graded_at
```

La migración del schema v1 (questions/answers planos) es automática al
arrancar: crea el examen `general` y reasigna los datos existentes.

## Pruebas

```bash
pytest
```

Los tests usan un storage JSON aislado en tmp — no requieren base de datos.

## Variables de entorno

| Variable | Descripción |
|---|---|
| `DATABASE_URL` | Connection string PostgreSQL (Neon). Vacío = modo JSON |
| `STORAGE_BACKEND` | `json` o `db` para forzar backend |
| `ADMIN_TOKEN` | Token de profesor para ver todo |
| `ROSTER_FILE` / `ROSTER_JSON` | Lista de estudiantes (archivo o JSON inline) |
| `QUESTIONS_FILE` / `STUDENTS_FILE` | Archivos JSON del modo local |
| `FLASK_DEBUG=1` | Activa debug de Flask |

## Estructura

```
app.py               # Entry point: gunicorn app:app / flask --app app run
kodex/               # Paquete principal
├── __init__.py      # create_app() (app factory), CORS, Swagger, estáticos
├── api.py           # Blueprint: /auth /students /questions /submit /grade
└── storage.py       # Capa de almacenamiento JSON / PostgreSQL
web/                 # Frontend estático (servido por Flask en producción)
├── index.html       # Examen del estudiante
├── app.js
├── admin.html       # Panel del profesor
├── admin.js
└── styles.css
tests/
└── test_api.py      # Tests pytest (20 tests, storage JSON aislado)
data/                # JSON de runtime (gitignored)
├── questions_data.json
├── students.json    # Roster con tokens
└── students_data.json
init_questions.py    # Semilla de preguntas -> data/questions_data.json
deque.py             # Implementación de referencia (deque)
render.yaml          # Config de deploy en Render
.env.example         # Plantilla de variables de entorno
conftest.py          # sys.path para pytest
```
