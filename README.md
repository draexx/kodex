# KODEX — Automated Code & Knowledge Evaluation System

Plataforma de evaluación académica: **materias → exámenes → preguntas**,
con matrícula por materia, multi-docente y calificación automática.
Backend: Flask + SQLAlchemy. Almacenamiento dual: JSON local (dev/tests) o
PostgreSQL (producción en Neon).

## Características

- Jerarquía completa: **materias → exámenes → preguntas**
- Multi-docente: cada materia tiene su docente; el `ADMIN_TOKEN` es superadmin
- Matrícula por materia: el alumno solo rinde exámenes de sus materias
- Exámenes con estado (borrador/abierto/cerrado) y ventana de tiempo
- Un intento por examen: reenviar sobrescribe la respuesta anterior
- Autenticación por token por estudiante (`/auth`)
- Envío de respuestas en lote con validación estricta
- Calificación automática de preguntas de texto por palabras clave
- Calificación manual del docente (preguntas de código)
- Panel del profesor en `/admin`: materias, docentes, matrícula, exámenes,
  preguntas y calificaciones (el docente solo ve sus materias)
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

- Tablas `teachers`, `subjects`, `subject_students`, `exams`, `questions`,
  `students`, `answers` se crean solas (`create_all`).
- La primera vez siembra la materia `general` con todos los estudiantes
  del roster, el examen `general` y las preguntas de `init_questions.py`.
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
| `GET /subjects` | alumno o staff | Materias con sus exámenes (alumno: solo matriculadas) |
| `GET /exams` | alumno o staff | Exámenes (`?subject=` filtra) |
| `GET /exam/active` | alumno o staff | Examen activo (`?subject=` filtra) |
| `GET /questions` | alumno o staff | Preguntas del examen (`?exam=` o resolución automática) |
| `POST /submit` | `X-Auth-Token` | `{exam, answers: {qid: texto}}` en lote |
| `GET /grade/<id>` | dueño o staff del alcance | Calificación con `total_score`, `percentage` |
| `GET /students` | auth | Lista de estudiantes |
| `GET /admin` | — | Panel del profesor (web) |
| `GET/POST /admin/subjects` | staff | Listar/crear materias |
| `POST/DELETE /admin/subjects/<id>` | staff / admin | Actualizar / eliminar materia |
| `GET/POST /admin/subjects/<id>/students` | staff | Matrícula de la materia |
| `DELETE /admin/subjects/<id>/students/<sid>` | staff | Desmatricular |
| `GET/POST/DELETE /admin/teachers` | `ADMIN_TOKEN` | Gestionar docentes (superadmin) |
| `GET/POST /admin/exams` | staff | Exámenes (crear requiere `subject_id`) |
| `POST /admin/exams/<id>` | staff | Actualizar `{status, opens_at, closes_at, ...}` |
| `GET/POST /admin/exams/<id>/questions` | staff | Preguntas del examen |
| `DELETE /admin/questions/<id>` | staff | Eliminar pregunta |
| `GET /admin/overview` | staff | Resumen de matriculados (`?exam=`) |
| `POST /admin/students` | staff | Crear estudiante `{name, email?, first_name?, last_name?}` → devuelve token |
| `POST /admin/students/<id>` | staff | Actualizar datos del estudiante |
| `DELETE /admin/students/<id>` | staff | Eliminar estudiante y sus respuestas |
| `GET /admin/students/<id>` | staff | Detalle: respuestas, notas (`?exam=`) |
| `POST /admin/subjects/<id>/students/import` | staff | Importación masiva `{text}` (ver abajo) |
| `GET /admin/subjects/<id>/credentials.zip` | staff | ZIP con QR por alumno + `credenciales.txt` |
| `POST /admin/grade` | staff | Calificación manual `{exam?, student_id, question_id, score}` |

**Staff auth**: el header `X-Admin-Token` acepta el `ADMIN_TOKEN` de entorno
(superadmin: ve todo, gestiona docentes) o el token de un docente registrado
(solo ve y gestiona sus propias materias).

Headers: `X-Auth-Token` (token del estudiante), `X-Admin-Token` (profesor).

### Panel del profesor (`/admin`)

- Login con `ADMIN_TOKEN` o token de docente
- Selector de materia → exámenes → preguntas
- Crear materias (el docente queda asignado automáticamente a las suyas)
- Matrícula: inscribir/quitar estudiantes por materia
- Gestión de docentes y sus tokens (solo superadmin)
- Crear, abrir/cerrar/borrador exámenes con ventana de tiempo
- Agregar/eliminar preguntas por examen
- Crear estudiantes: se genera el token automáticamente
- **Importación masiva**: pegar lista `Apellido, Nombre, email` (o
  `Nombre completo, email`, o solo `Nombre`) — crea y matricula en la materia
- **Credenciales QR**: descarga un ZIP con un PNG por alumno. Cada QR
  codifica `{base}/exam?token=...` — el alumno escanea y entra logueado.
  La etiqueta/archivo sigue el **formato de nombre QR** de la materia
  (`qr_template`, configurable por materia): variables `{subject}`
  `{last}` `{first}` `{name}` `{email}` `{index}` (ej. `{subject}_{last}_{first}`,
  `KX-{index:02d}`). Sin plantilla → `{subject}_{last}_{first}`,
  y si el alumno no tiene nombre/apellido separados usa `{subject}_{name}`.
- La URL pública del QR se puede fijar con `KODEX_PUBLIC_URL`
- Tabla con calificación, pendientes y token copiable de cada alumno
- Detalle por estudiante con calificación manual de preguntas de código
- Un docente solo ve sus materias; el admin ve todo

### Esquema de base de datos (v3)

```
teachers(id, name, token, created_at)
subjects(id, name, description, teacher_id→teachers, qr_template, created_at)
subject_students(subject_id→subjects, student_id→students)  PK compuesta
exams(id, subject_id→subjects, title, description, opens_at,
      closes_at, status, created_at)
questions(id, exam_id→exams, section, position, question, points, type,
          answer_key JSON, test_cases JSON)
students(id, name, first_name, last_name, email, token, created_at)
answers(exam_id, student_id, question_id) PK compuesta,
        answer, submitted_at, graded, score, graded_by, graded_at
```

Las migraciones de schemas anteriores son automáticas al arrancar:
v1/v2 → se crea la materia `general`, los exámenes se le asignan y
**todos los estudiantes quedan auto-matriculados** (nadie pierde acceso).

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
| `ADMIN_TOKEN` | Token superadmin: ve todo, gestiona docentes |
| `KODEX_PUBLIC_URL` | URL base pública para los QR de credenciales (ej. `https://kodex.midominio.com`) |
| `ROSTER_FILE` / `ROSTER_JSON` | Lista de estudiantes (archivo o JSON inline) |
| `TEACHERS_FILE` `SUBJECTS_FILE` `EXAMS_FILE` `QUESTIONS_FILE` `ANSWERS_FILE` | Archivos JSON del modo local |
| `LEGACY_QUESTIONS_FILE` | JSON de preguntas formato antiguo (solo migración) |
| `FLASK_DEBUG=1` | Activa debug de Flask |

## Estructura

```
app.py               # Entry point: gunicorn app:app / flask --app app run
kodex/               # Paquete principal
├── __init__.py      # create_app() (app factory), CORS, Swagger, estáticos
├── api.py           # Blueprint: auth, materias, exámenes, preguntas,
│                    #   matrícula, docentes, calificaciones, panel admin
└── storage.py       # Capa de almacenamiento JSON / PostgreSQL (schema v3)
templates/           # Interfaz Jinja renderizada por Flask
├── base.html        # Layout, metadatos, fuentes y estructura común
├── portal.html      # Entrada por perfil
├── exam.html        # Espacio del estudiante
└── admin.html       # Panel del profesor
web/                 # Recursos estáticos compartidos
├── app.js           # Comportamiento del estudiante
├── admin.js         # Comportamiento del panel docente
├── ui.js            # Notificaciones y diálogos compartidos
├── kodex-icon.svg   # Favicon e identidad del producto
└── styles.css       # Tokens visuales y estilos responsive
tests/
└── test_api.py      # API y smoke tests UI, storage JSON aislado
data/                # JSON de runtime (gitignored)
├── teachers.json    # Docentes y sus tokens
├── subjects.json    # Materias + matrícula
├── exams.json       # Exámenes por materia
├── questions.json   # Preguntas por examen
├── answers.json     # Respuestas y calificaciones por examen
├── students.json    # Roster con tokens
└── questions_data.json  # Semilla legacy (solo migración)
init_questions.py    # Semilla de preguntas -> data/questions_data.json
deque.py             # Implementación de referencia (deque)
render.yaml          # Config de deploy en Render
.env.example         # Plantilla de variables de entorno
conftest.py          # sys.path para pytest
```
