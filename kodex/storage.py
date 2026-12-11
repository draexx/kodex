"""
Capa de almacenamiento para KODEX.

Schema v3 (materias -> examenes -> preguntas):
- teachers:        id, name, token, created_at
- subjects:        id, name, description, teacher_id, created_at
- subject_students:(subject_id, student_id)  -- matricula
- exams:           id, subject_id, title, description, opens_at,
                   closes_at, status, created_at
- questions:       id, exam_id, section, position, question, points,
                   type, answer_key, test_cases
- students:        id, name, token, created_at   (roster global)
- answers:         (exam_id, student_id, question_id), answer,
                   submitted_at, graded, score, graded_by, graded_at

Backends:
- JSON: archivos en data/ (desarrollo, tests). Activo por defecto.
- PostgreSQL: activo cuando DATABASE_URL esta definida. STORAGE_BACKEND
  fuerza json|db.
"""
import json
import os
import secrets
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')

LEGACY_QUESTIONS_FILE = os.environ.get(
    'LEGACY_QUESTIONS_FILE', os.path.join(DATA_DIR, 'questions_data.json'))
TEACHERS_FILE = os.environ.get('TEACHERS_FILE', os.path.join(DATA_DIR, 'teachers.json'))
SUBJECTS_FILE = os.environ.get('SUBJECTS_FILE', os.path.join(DATA_DIR, 'subjects.json'))
EXAMS_FILE = os.environ.get('EXAMS_FILE', os.path.join(DATA_DIR, 'exams.json'))
QUESTIONS_FILE = os.environ.get('QUESTIONS_FILE', os.path.join(DATA_DIR, 'questions.json'))
ANSWERS_FILE = os.environ.get('ANSWERS_FILE', os.path.join(DATA_DIR, 'answers.json'))
ROSTER_FILE = os.environ.get('ROSTER_FILE', os.path.join(DATA_DIR, 'students.json'))
ROSTER_JSON = os.environ.get('ROSTER_JSON')

DEFAULT_EXAM_ID = 'general'
DEFAULT_SUBJECT_ID = 'general'
_lock = threading.RLock()


# ---------------------------------------------------------------------------
# Helpers JSON
# ---------------------------------------------------------------------------

def _read_json(path, default):
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return default


def _write_json_atomic(path, data):
    tmp_path = path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp_path, path)


def _raw_roster():
    """Roster crudo: {id: "NOMBRE"} o {id: {"name": ..., "token": ...}}"""
    if ROSTER_JSON:
        return json.loads(ROSTER_JSON)
    return _read_json(ROSTER_FILE, {})


_STUDENT_EXTRA_FIELDS = ('first_name', 'last_name', 'email')


def _normalize_roster(raw):
    """Devuelve {id: {'name', 'token', +first_name/last_name/email}}."""
    roster = {}
    for sid, val in (raw or {}).items():
        sid = str(sid)
        if isinstance(val, dict):
            name = str(val.get('name', ''))
            token = val.get('token')
            extra = {k: val.get(k) for k in _STUDENT_EXTRA_FIELDS if val.get(k)}
        else:
            name, token, extra = str(val), None, {}
        if not token or token == sid:
            token = secrets.token_hex(8)
        roster[sid] = {'name': name, 'token': token, **extra}
    return roster


def _roster_json():
    """Roster en modo JSON, persistiendo tokens autogenerados en el archivo."""
    raw = _raw_roster()
    roster = _normalize_roster(raw)
    if not ROSTER_JSON and os.path.exists(ROSTER_FILE):
        with _lock:
            current = _read_json(ROSTER_FILE, {})
            needs_write = any(
                not (isinstance(current.get(sid), dict) and current[sid].get('token'))
                for sid in roster
            )
            if needs_write:
                out = {
                    sid: {k: v for k, v in r.items() if v is not None}
                    for sid, r in roster.items()
                }
                _write_json_atomic(ROSTER_FILE, out)
    return roster


# ---------------------------------------------------------------------------
# Backend JSON — stores normalizados (espejo del schema v3)
# ---------------------------------------------------------------------------
# teachers.json:  {tid: {name, token, created_at}}
# subjects.json:  {sid: {name, description, teacher_id, created_at,
#                        students: [student_id, ...]}}
# exams.json:     {eid: {subject_id, title, description, opens_at,
#                        closes_at, status, created_at}}
# questions.json: {qid: {exam_id, section, position, question, points, type,
#                        answer_key, test_cases}}
# answers.json:   {exam_id: {student_id: {qid: {answer, submitted_at, graded,
#                        score, graded_by, graded_at}}}}

_json_migrated = False


def _legacy_questions_data():
    """Formato viejo: {section: [questions]}. Solo para migracion."""
    return _read_json(LEGACY_QUESTIONS_FILE, {})


def _looks_like_legacy_answers(data, exam_ids):
    """True si el formato es {sid: {qid: entry}} en vez de {exam: {sid: ...}}."""
    if not data:
        return False
    if any(k in exam_ids for k in data.keys()):
        return False
    sample = next(iter(data.values()), {})
    return isinstance(sample, dict) and any(
        isinstance(v, dict) and 'answer' in v for v in sample.values()
    )


def _migrate_json_files():
    """Convierte files JSON legacy (v1/v2) al schema v3. Idempotente."""
    global _json_migrated
    if _json_migrated:
        return
    _json_migrated = True

    teachers = _read_json(TEACHERS_FILE, {})
    subjects = _read_json(SUBJECTS_FILE, {})
    exams = _read_json(EXAMS_FILE, {})
    questions = _read_json(QUESTIONS_FILE, {})
    answers = _read_json(ANSWERS_FILE, {})

    now = time.time()

    # 1) Materia por defecto si no hay ninguna.
    #    Auto-matricula a todo el roster para no dejar a nadie fuera
    #    tras migrar desde schema v2 (todos podian rendir el examen).
    if not subjects:
        subjects[DEFAULT_SUBJECT_ID] = {
            'name': 'General',
            'description': '',
            'teacher_id': None,
            'created_at': now,
            'students': list(_normalize_roster(_raw_roster()).keys()),
        }

    # 2) Examen por defecto si no hay ninguno
    if not exams:
        exams[DEFAULT_EXAM_ID] = {
            'subject_id': DEFAULT_SUBJECT_ID,
            'title': 'Examen general',
            'description': '',
            'opens_at': None,
            'closes_at': None,
            'status': 'open',
            'created_at': now,
        }

    # 3) v2 -> v3: exams sin subject_id
    dirty_exams = False
    for eid, e in exams.items():
        if 'subject_id' not in e or e.get('subject_id') not in subjects:
            e['subject_id'] = DEFAULT_SUBJECT_ID
            dirty_exams = True

    # 4) Preguntas: formato viejo {section: [...]} -> {qid: {...}}
    if not questions:
        legacy = _legacy_questions_data()
        if legacy and any(isinstance(v, list) for v in legacy.values()):
            for section, qs in legacy.items():
                for i, q in enumerate(qs):
                    qid = str(q.get('id'))
                    questions[qid] = {
                        'exam_id': DEFAULT_EXAM_ID,
                        'section': section,
                        'position': i,
                        'question': q.get('question', ''),
                        'points': q.get('points', 0),
                        'type': q.get('type', 'text'),
                        'answer_key': q.get('answer_key'),
                        'test_cases': q.get('test_cases'),
                    }

    # 5) Respuestas: {sid: {qid: entry}} -> {exam_id: {sid: {qid: entry}}}
    if _looks_like_legacy_answers(answers, set(exams.keys())):
        migrated = {DEFAULT_EXAM_ID: {}}
        for sid, qs in answers.items():
            migrated[DEFAULT_EXAM_ID][sid] = {}
            for qid, entry in (qs or {}).items():
                migrated[DEFAULT_EXAM_ID][sid][qid] = {
                    'answer': entry.get('answer', ''),
                    'submitted_at': entry.get('timestamp') or entry.get('submitted_at'),
                    'graded': bool(entry.get('graded')),
                    'score': entry.get('score', 0),
                    'graded_by': entry.get('graded_by'),
                    'graded_at': entry.get('graded_at'),
                }
        answers = migrated

    # 6) Normalizar subjects: asegurar lista 'students'
    for s in subjects.values():
        if not isinstance(s.get('students'), list):
            s['students'] = []

    _write_json_atomic(TEACHERS_FILE, teachers)
    _write_json_atomic(SUBJECTS_FILE, subjects)
    if dirty_exams or exams:
        _write_json_atomic(EXAMS_FILE, exams)
    if questions:
        _write_json_atomic(QUESTIONS_FILE, questions)
    if answers:
        _write_json_atomic(ANSWERS_FILE, answers)


def _teachers_json():
    _migrate_json_files()
    return _read_json(TEACHERS_FILE, {})


def _subjects_json():
    _migrate_json_files()
    return _read_json(SUBJECTS_FILE, {})


def _exams_json():
    _migrate_json_files()
    return _read_json(EXAMS_FILE, {})


def _questions_json():
    _migrate_json_files()
    return _read_json(QUESTIONS_FILE, {})


def _answers_json():
    _migrate_json_files()
    return _read_json(ANSWERS_FILE, {})


def _exam_active(exam, now=None):
    """True si el examen esta abierto y dentro de su ventana."""
    if not exam or exam.get('status') != 'open':
        return False
    now = now if now is not None else time.time()
    opens = exam.get('opens_at')
    closes = exam.get('closes_at')
    if opens is not None and now < opens:
        return False
    if closes is not None and now > closes:
        return False
    return True


def _next_id(store, prefix='q'):
    nums = []
    for k in store:
        digits = ''.join(ch for ch in str(k) if ch.isdigit())
        if digits:
            nums.append(int(digits))
    return f'{prefix}{max(nums) + 1 if nums else 1}'


def _unique_id(store, base):
    """Devuelve base o base-N libre en store."""
    candidate, n = base, 1
    while candidate in store:
        n += 1
        candidate = f'{base}-{n}'
    return candidate


def _slugify(title):
    import re
    import unicodedata
    t = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore').decode()
    t = re.sub(r'[^a-zA-Z0-9]+', '-', t).strip('-').lower()
    return t or 'exam'


# ---------------------------------------------------------------------------
# Backend PostgreSQL
# ---------------------------------------------------------------------------

_engine = None
_Session = None
_Base = None
_models = None
_schema_ready = False


def _db():
    """Devuelve una sesion SQLAlchemy, creando/migrando tablas si hace falta.

    La migracion/seed se reintenta en cada llamada hasta que tenga exito:
    un fallo transitorio (o una migracion a medio hacer) no deja la app
    rota hasta el proximo deploy.
    """
    global _engine, _Session, _Base, _models, _schema_ready
    if _engine is None:
        from sqlalchemy import create_engine, Column, String, Float, Boolean, Text, JSON, ForeignKey, Integer, inspect, text
        from sqlalchemy.orm import declarative_base, sessionmaker

        _Base = declarative_base()

        class Teacher(_Base):
            __tablename__ = 'teachers'
            id = Column(String(64), primary_key=True)
            name = Column(String(200), nullable=False)
            token = Column(String(64), unique=True, nullable=False, index=True)
            created_at = Column(Float)

        class Subject(_Base):
            __tablename__ = 'subjects'
            id = Column(String(64), primary_key=True)
            name = Column(String(200), nullable=False)
            description = Column(Text)
            teacher_id = Column(String(64), ForeignKey('teachers.id'))
            qr_template = Column(String(200))
            created_at = Column(Float)

        class SubjectStudent(_Base):
            __tablename__ = 'subject_students'
            subject_id = Column(String(64), ForeignKey('subjects.id'), primary_key=True)
            student_id = Column(String(32), ForeignKey('students.id'), primary_key=True)

        class Exam(_Base):
            __tablename__ = 'exams'
            id = Column(String(64), primary_key=True)
            subject_id = Column(String(64), ForeignKey('subjects.id'), nullable=False, index=True)
            title = Column(String(200), nullable=False)
            description = Column(Text)
            opens_at = Column(Float)
            closes_at = Column(Float)
            status = Column(String(20), nullable=False, default='draft')
            created_at = Column(Float)

        class Question(_Base):
            __tablename__ = 'questions'
            id = Column(String(64), primary_key=True)
            exam_id = Column(String(64), ForeignKey('exams.id'), nullable=False, index=True)
            section = Column(String(50), nullable=False)
            position = Column(Integer, default=0)
            question = Column(Text, nullable=False)
            points = Column(Float, nullable=False)
            type = Column(String(20), nullable=False)
            answer_key = Column(JSON)
            test_cases = Column(JSON)

        class Student(_Base):
            __tablename__ = 'students'
            id = Column(String(32), primary_key=True)
            name = Column(String(200), nullable=False)
            first_name = Column(String(100))
            last_name = Column(String(100))
            email = Column(String(200))
            token = Column(String(64), unique=True, nullable=False, index=True)
            created_at = Column(Float)

        class Answer(_Base):
            __tablename__ = 'answers'
            exam_id = Column(String(64), ForeignKey('exams.id'), primary_key=True)
            student_id = Column(String(32), ForeignKey('students.id'), primary_key=True)
            question_id = Column(String(64), ForeignKey('questions.id'), primary_key=True)
            answer = Column(Text)
            submitted_at = Column(Float)
            graded = Column(Boolean, default=False)
            score = Column(Float, default=0)
            graded_by = Column(String(100))
            graded_at = Column(Float)

        _models = {'Teacher': Teacher, 'Subject': Subject,
                   'SubjectStudent': SubjectStudent,
                   'Exam': Exam, 'Question': Question,
                   'Student': Student, 'Answer': Answer}
        _engine = create_engine(os.environ['DATABASE_URL'], pool_pre_ping=True)
        _Session = sessionmaker(bind=_engine)
    if not _schema_ready:
        _ensure_schema()
        _seed_if_empty()
        _schema_ready = True
    return _Session()


def _ensure_schema():
    """Crea tablas nuevas y migra schemas legacy (v1/v2 -> v3)."""
    import logging
    log = logging.getLogger(__name__)
    from sqlalchemy import inspect, text
    _Base.metadata.create_all(_engine)
    insp = inspect(_engine)
    tables = set(insp.get_table_names())
    log.info('ensure_schema: tablas=%s', sorted(tables))

    # Columnas nuevas (schemas intermedios). Van ANTES de las
    # migraciones: si una falla, /auth y materias siguen funcionando.
    _ensure_columns('students', {
        'created_at': 'FLOAT',
        'first_name': 'VARCHAR(100)',
        'last_name': 'VARCHAR(100)',
        'email': 'VARCHAR(200)',
    })
    _ensure_columns('subjects', {
        'qr_template': 'VARCHAR(200)',
    })

    # Migracion legacy v1: questions/answers sin exam_id
    if 'questions' in tables:
        cols = {c['name'] for c in insp.get_columns('questions')}
        if 'exam_id' not in cols:
            log.info('ensure_schema: migrando schema v1 -> v3')
            _migrate_legacy_db()
            insp = inspect(_engine)
            tables = set(insp.get_table_names())

    # v2 -> v3: exams sin subject_id
    insp = inspect(_engine)
    if 'exams' in tables:
        cols = {c['name'] for c in insp.get_columns('exams')}
        if 'subject_id' not in cols:
            log.info('ensure_schema: migrando schema v2 -> v3 (materias)')
            with _engine.begin() as conn:
                conn.execute(text(
                    'ALTER TABLE exams ADD COLUMN subject_id VARCHAR(64)'))
                conn.execute(text(
                    "INSERT INTO subjects (id, name, description, teacher_id,"
                    " created_at) VALUES (:id, 'General', '', NULL, :now)"
                    " ON CONFLICT (id) DO NOTHING"),
                    {'id': DEFAULT_SUBJECT_ID, 'now': time.time()})
                conn.execute(text(
                    "UPDATE exams SET subject_id = :sid"
                    " WHERE subject_id IS NULL"),
                    {'sid': DEFAULT_SUBJECT_ID})
                # Auto-matricula: todos los estudiantes existentes entran a 'general'
                conn.execute(text(
                    "INSERT INTO subject_students (subject_id, student_id)"
                    " SELECT :sid, CAST(id AS TEXT) FROM students"
                    " ON CONFLICT (subject_id, student_id) DO NOTHING"),
                    {'sid': DEFAULT_SUBJECT_ID})
            insp = inspect(_engine)

    log.info('ensure_schema: OK')


def _ensure_columns(table, columns):
    """Agrega columnas faltantes. columns: {nombre: 'TIPO SQL'}."""
    import logging
    from sqlalchemy import inspect, text
    log = logging.getLogger(__name__)
    insp = inspect(_engine)
    if table not in set(insp.get_table_names()):
        return
    existing = {c['name'] for c in insp.get_columns(table)}
    with _engine.begin() as conn:
        for col, ddl in columns.items():
            if col not in existing:
                log.info('ensure_schema: %s.%s', table, col)
                conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} {ddl}'))


def _json_dumps(value):
    """Serializa para columnas JSON en inserts raw (psycopg no adapta dict)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _migrate_legacy_db():
    """Migra schema v1 -> v3 preservando datos. Reanudable si falla a medias."""
    from sqlalchemy import inspect, text
    s = _Session()
    try:
        existing = set(inspect(_engine).get_table_names())
        # Si una ejecucion anterior fallo despues del rename, las tablas
        # _*_old ya existen: no renombrar de nuevo, solo continuar.
        if '_questions_old' not in existing:
            s.execute(text('ALTER TABLE questions RENAME TO _questions_old'))
        if '_answers_old' not in existing:
            s.execute(text('ALTER TABLE answers RENAME TO _answers_old'))
        # Commit de los renames: create_all usa otra conexion y no veria
        # los ALTER sin commitear, por lo que no crearia las tablas nuevas.
        s.commit()
        _Base.metadata.create_all(_engine)  # crea tablas nuevas

        exam_id = DEFAULT_EXAM_ID
        s.execute(text(
            "INSERT INTO subjects (id, name, description, teacher_id,"
            " created_at) VALUES (:id, 'General', '', NULL, :now)"
            " ON CONFLICT (id) DO NOTHING"),
            {'id': DEFAULT_SUBJECT_ID, 'now': time.time()})
        s.execute(text(
            "INSERT INTO exams (id, subject_id, title, description, opens_at,"
            " closes_at, status, created_at) VALUES (:id, :sid, 'Examen general',"
            " NULL, NULL, NULL, 'open', :now)"
            " ON CONFLICT (id) DO NOTHING"),
            {'id': exam_id, 'sid': DEFAULT_SUBJECT_ID, 'now': time.time()})
        s.execute(text(
            "INSERT INTO subject_students (subject_id, student_id)"
            " SELECT :sid, CAST(id AS TEXT) FROM students"
            " ON CONFLICT (subject_id, student_id) DO NOTHING"),
            {'sid': DEFAULT_SUBJECT_ID})

        qres = s.execute(text('SELECT * FROM _questions_old'))
        colnames = list(qres.keys())
        for idx, row in enumerate(qres.fetchall()):
            mapping = dict(zip(colnames, row))
            qid = str(mapping.get('id'))
            section = mapping.get('section') or 'general'
            s.execute(text(
                "INSERT INTO questions (id, exam_id, section, position, question,"
                " points, type, answer_key, test_cases) VALUES (:id, :eid, :sec,"
                " :pos, :q, :pts, :typ, :ak, :tc)"
                " ON CONFLICT (id) DO NOTHING"), {
                'id': qid, 'eid': exam_id, 'sec': section, 'pos': idx,
                'q': mapping.get('question', ''), 'pts': mapping.get('points', 0),
                'typ': mapping.get('type', 'text'),
                'ak': _json_dumps(mapping.get('answer_key')),
                'tc': _json_dumps(mapping.get('test_cases')),
            })

        ares = s.execute(text('SELECT * FROM _answers_old'))
        acols = list(ares.keys())
        for row in ares.fetchall():
            m = dict(zip(acols, row))
            s.execute(text(
                "INSERT INTO answers (exam_id, student_id, question_id, answer,"
                " submitted_at, graded, score, graded_by, graded_at) VALUES"
                " (:eid, :sid, :qid, :ans, :ts, :gr, :sc, NULL, NULL)"
                " ON CONFLICT (exam_id, student_id, question_id) DO NOTHING"), {
                'eid': exam_id, 'sid': str(m.get('student_id')),
                'qid': str(m.get('question_id')), 'ans': m.get('answer'),
                'ts': m.get('timestamp') or m.get('submitted_at'),
                'gr': bool(m.get('graded')), 'sc': m.get('score', 0),
            })

        s.execute(text('DROP TABLE IF EXISTS _questions_old'))
        s.execute(text('DROP TABLE IF EXISTS _answers_old'))
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def _seed_if_empty():
    s = _Session()
    try:
        Exam, Question, Student, Subject = (
            _models['Exam'], _models['Question'], _models['Student'],
            _models['Subject'])
        # Estudiantes primero: subject_students tiene FK a students
        if s.query(Student).count() == 0:
            for sid, r in _normalize_roster(_raw_roster()).items():
                s.add(Student(id=sid, name=r['name'], token=r['token'],
                              first_name=r.get('first_name'),
                              last_name=r.get('last_name'),
                              email=r.get('email'),
                              created_at=time.time()))
            s.flush()
        if s.query(Subject).count() == 0:
            _seed_subjects_from_json(s)
        if s.query(Subject).count() == 0:
            # Materia por defecto + auto-matricula del roster (igual que la
            # migracion v2->v3): nadie queda fuera tras un deploy nuevo.
            s.add(Subject(id=DEFAULT_SUBJECT_ID, name='General',
                          description='', teacher_id=None, created_at=time.time()))
            s.flush()
            SS = _models['SubjectStudent']
            for sid in _normalize_roster(_raw_roster()).keys():
                s.add(SS(subject_id=DEFAULT_SUBJECT_ID, student_id=sid))
            s.commit()
        if s.query(Exam).count() == 0:
            seeded = _seed_exams_from_json(s)
            if not seeded:
                s.add(Exam(id=DEFAULT_EXAM_ID, subject_id=DEFAULT_SUBJECT_ID,
                           title='Examen general', description='',
                           opens_at=None, closes_at=None,
                           status='open', created_at=time.time()))
                s.commit()
        # Backfill defensivo: examenes sin subject_id -> 'general'
        for e in s.query(Exam).filter(Exam.subject_id.is_(None)).all():
            e.subject_id = DEFAULT_SUBJECT_ID
        if s.query(Question).count() == 0:
            _seed_questions_from_json(s)
        s.commit()
    finally:
        s.close()


def _seed_subjects_from_json(s):
    """Si existe subjects.json (modo JSON), sembrar subjects+matriculas en DB."""
    Subject, SS = _models['Subject'], _models['SubjectStudent']
    subjects = _read_json(SUBJECTS_FILE, {})
    seeded = False
    for sid, sub in subjects.items():
        s.add(Subject(id=sid, name=sub.get('name', sid),
                      description=sub.get('description', ''),
                      teacher_id=sub.get('teacher_id'),
                      qr_template=sub.get('qr_template'),
                      created_at=sub.get('created_at') or time.time()))
        for student_id in (sub.get('students') or []):
            s.add(SS(subject_id=sid, student_id=str(student_id)))
        seeded = True
    if seeded:
        s.commit()
    return seeded


def _seed_questions_source():
    """Preguntas semilla legacy: init_questions.py o questions_data.json."""
    try:
        from init_questions import questions_db
        if questions_db:
            return questions_db
    except Exception:
        pass
    return _legacy_questions_data()


def _seed_exams_from_json(s):
    """Si existe exams.json (modo JSON), sembrar exams+questions en DB."""
    Exam, Question = _models['Exam'], _models['Question']
    exams = _read_json(EXAMS_FILE, {})
    if not exams:
        return False
    for eid, e in exams.items():
        s.add(Exam(id=eid, subject_id=e.get('subject_id') or DEFAULT_SUBJECT_ID,
                   title=e.get('title', eid),
                   description=e.get('description', ''),
                   opens_at=e.get('opens_at'), closes_at=e.get('closes_at'),
                   status=e.get('status', 'draft'),
                   created_at=e.get('created_at') or time.time()))
    questions = _read_json(QUESTIONS_FILE, {})
    for qid, q in questions.items():
        s.add(Question(id=qid, exam_id=q['exam_id'], section=q.get('section', 'general'),
                       position=q.get('position', 0), question=q.get('question', ''),
                       points=q.get('points', 0), type=q.get('type', 'text'),
                       answer_key=q.get('answer_key'), test_cases=q.get('test_cases')))
    s.commit()
    return True


def _seed_questions_from_json(s):
    """Sembrar preguntas del formato legacy {section: [...]} al exam general."""
    Exam, Question = _models['Exam'], _models['Question']
    exam = s.query(Exam).filter_by(id=DEFAULT_EXAM_ID).first()
    if not exam:
        return
    src = _seed_questions_source()
    for section, questions in src.items():
        if not isinstance(questions, list):
            continue
        for i, q in enumerate(questions):
            s.add(Question(id=str(q['id']), exam_id=DEFAULT_EXAM_ID, section=section,
                           position=i, question=q.get('question', ''),
                           points=q.get('points', 0), type=q.get('type', 'text'),
                           answer_key=q.get('answer_key'),
                           test_cases=q.get('test_cases')))
    s.commit()


# ---------------------------------------------------------------------------
# Backend dispatch
# ---------------------------------------------------------------------------

def _use_db():
    forced = os.environ.get('STORAGE_BACKEND')
    if forced in ('json', 'db'):
        return forced == 'db'
    return bool(os.environ.get('DATABASE_URL'))


# ---------------------------------------------------------------------------
# API publica — teachers
# ---------------------------------------------------------------------------

def list_teachers():
    """{tid: {name, token, created_at}} — incluye tokens (solo staff)."""
    if _use_db():
        s = _db()
        try:
            return {
                t.id: {'name': t.name, 'token': t.token, 'created_at': t.created_at}
                for t in s.query(_models['Teacher']).all()
            }
        finally:
            s.close()
    return dict(_teachers_json())


def get_teacher(tid):
    tid = str(tid)
    if _use_db():
        s = _db()
        try:
            t = s.query(_models['Teacher']).filter_by(id=tid).first()
            return {'id': t.id, 'name': t.name, 'token': t.token} if t else None
        finally:
            s.close()
    t = _teachers_json().get(tid)
    return {'id': tid, 'name': t['name'], 'token': t['token']} if t else None


def find_teacher_by_token(token):
    if not token:
        return None
    if _use_db():
        s = _db()
        try:
            t = s.query(_models['Teacher']).filter_by(token=token).first()
            return {'id': t.id, 'name': t.name, 'token': t.token} if t else None
        finally:
            s.close()
    for tid, t in _teachers_json().items():
        if t.get('token') == token:
            return {'id': tid, 'name': t['name'], 'token': t['token']}
    return None


def create_teacher(name):
    """Crea un docente con token autogenerado."""
    name = (name or '').strip()
    if not name:
        raise ValueError('El nombre es requerido')
    token = secrets.token_hex(8)
    base = _slugify(name) or 'teacher'

    if _use_db():
        s = _db()
        try:
            Teacher = _models['Teacher']
            existing = {t.id for t in s.query(Teacher).all()}
            tid = _unique_id(existing, base)
            s.add(Teacher(id=tid, name=name, token=token, created_at=time.time()))
            s.commit()
            return {'id': tid, 'name': name, 'token': token}
        finally:
            s.close()

    with _lock:
        store = _teachers_json()
        tid = _unique_id(store, base)
        store[tid] = {'name': name, 'token': token, 'created_at': time.time()}
        _write_json_atomic(TEACHERS_FILE, store)
        return {'id': tid, 'name': name, 'token': token}


def delete_teacher(tid):
    """Elimina docente; sus materias quedan sin docente (solo admin)."""
    tid = str(tid)
    if _use_db():
        s = _db()
        try:
            Teacher, Subject = _models['Teacher'], _models['Subject']
            t = s.query(Teacher).filter_by(id=tid).first()
            if not t:
                return False
            for sub in s.query(Subject).filter_by(teacher_id=tid).all():
                sub.teacher_id = None
            s.delete(t)
            s.commit()
            return True
        finally:
            s.close()
    with _lock:
        store = _teachers_json()
        if tid not in store:
            return False
        del store[tid]
        _write_json_atomic(TEACHERS_FILE, store)
        subjects = _subjects_json()
        for sub in subjects.values():
            if sub.get('teacher_id') == tid:
                sub['teacher_id'] = None
        _write_json_atomic(SUBJECTS_FILE, subjects)
        return True


# ---------------------------------------------------------------------------
# API publica — subjects (materias)
# ---------------------------------------------------------------------------

def _subject_public(sid, sub):
    return {
        'id': sid, 'name': sub.get('name', ''),
        'description': sub.get('description', ''),
        'teacher_id': sub.get('teacher_id'),
        'qr_template': sub.get('qr_template'),
        'created_at': sub.get('created_at'),
        'students': list(sub.get('students') or []),
    }


def list_subjects():
    """{sid: {name, description, teacher_id, created_at, students}}"""
    if _use_db():
        s = _db()
        try:
            Subject, SubjectStudent = _models['Subject'], _models['SubjectStudent']
            out = {}
            for sub in s.query(Subject).all():
                enrolled = [
                    r.student_id for r in
                    s.query(SubjectStudent).filter_by(subject_id=sub.id).all()
                ]
                out[sub.id] = {
                    'name': sub.name, 'description': sub.description or '',
                    'teacher_id': sub.teacher_id,
                    'qr_template': sub.qr_template,
                    'created_at': sub.created_at,
                    'students': enrolled,
                }
            return out
        finally:
            s.close()
    return {sid: _subject_public(sid, sub) for sid, sub in _subjects_json().items()}


def get_subject(subject_id):
    subject_id = str(subject_id)
    sub = list_subjects().get(subject_id)
    return _subject_public(subject_id, sub) if sub else None


def create_subject(name, description='', teacher_id=None, qr_template=None):
    name = (name or '').strip()
    if not name:
        raise ValueError('El nombre es requerido')
    base = _slugify(name) or 'subject'
    qr_template = (qr_template or '').strip() or None

    if _use_db():
        s = _db()
        try:
            Subject = _models['Subject']
            existing = {x.id for x in s.query(Subject).all()}
            sid = _unique_id(existing, base)
            s.add(Subject(id=sid, name=name, description=description or '',
                          teacher_id=teacher_id, qr_template=qr_template,
                          created_at=time.time()))
            s.commit()
            return {'id': sid, 'name': name, 'description': description or '',
                    'teacher_id': teacher_id, 'qr_template': qr_template,
                    'created_at': time.time(), 'students': []}
        finally:
            s.close()

    with _lock:
        store = _subjects_json()
        sid = _unique_id(store, base)
        store[sid] = {
            'name': name, 'description': description or '',
            'teacher_id': teacher_id, 'qr_template': qr_template,
            'created_at': time.time(),
            'students': [],
        }
        _write_json_atomic(SUBJECTS_FILE, store)
        return {'id': sid, 'name': name, 'description': description or '',
                'teacher_id': teacher_id, 'qr_template': qr_template,
                'created_at': time.time(), 'students': []}


def update_subject(subject_id, fields):
    """Actualiza name/description/teacher_id/qr_template. None si no existe."""
    subject_id = str(subject_id)
    allowed = {'name', 'description', 'teacher_id', 'qr_template'}
    fields = {k: v for k, v in (fields or {}).items() if k in allowed}
    if _use_db():
        s = _db()
        try:
            sub = s.query(_models['Subject']).filter_by(id=subject_id).first()
            if not sub:
                return None
            for k, v in fields.items():
                setattr(sub, k, v)
            s.commit()
            return get_subject(subject_id)
        finally:
            s.close()
    with _lock:
        store = _subjects_json()
        if subject_id not in store:
            return None
        store[subject_id].update(fields)
        _write_json_atomic(SUBJECTS_FILE, store)
        return get_subject(subject_id)


def delete_subject(subject_id):
    """Elimina materia con sus examenes, preguntas, respuestas y matriculas."""
    subject_id = str(subject_id)
    if _use_db():
        s = _db()
        try:
            Subject, Exam, Question, Answer, SS = (
                _models['Subject'], _models['Exam'], _models['Question'],
                _models['Answer'], _models['SubjectStudent'])
            sub = s.query(Subject).filter_by(id=subject_id).first()
            if not sub:
                return False
            exam_ids = [e.id for e in s.query(Exam).filter_by(subject_id=subject_id).all()]
            for eid in exam_ids:
                qids = [q.id for q in s.query(Question).filter_by(exam_id=eid).all()]
                s.query(Answer).filter(Answer.exam_id == eid).delete()
                s.query(Question).filter_by(exam_id=eid).delete()
            s.query(Exam).filter_by(subject_id=subject_id).delete()
            s.query(SS).filter_by(subject_id=subject_id).delete()
            s.delete(sub)
            s.commit()
            return True
        finally:
            s.close()
    with _lock:
        subjects = _subjects_json()
        if subject_id not in subjects:
            return False
        exams = _exams_json()
        exam_ids = {eid for eid, e in exams.items()
                    if e.get('subject_id') == subject_id}
        del subjects[subject_id]
        _write_json_atomic(SUBJECTS_FILE, subjects)
        for eid in exam_ids:
            exams.pop(eid, None)
        _write_json_atomic(EXAMS_FILE, exams)
        questions = _questions_json()
        for qid in [qid for qid, q in questions.items() if q.get('exam_id') in exam_ids]:
            del questions[qid]
        _write_json_atomic(QUESTIONS_FILE, questions)
        answers = _answers_json()
        for eid in exam_ids:
            answers.pop(eid, None)
        _write_json_atomic(ANSWERS_FILE, answers)
        return True


# ---------------------------------------------------------------------------
# API publica — matricula (subject_students)
# ---------------------------------------------------------------------------

def enroll_student(subject_id, student_id):
    """Matricula un estudiante en una materia. False si ya estaba o no existe."""
    subject_id, student_id = str(subject_id), str(student_id)
    if get_subject(subject_id) is None or get_student(student_id) is None:
        raise ValueError('Materia o estudiante inexistente')
    if _use_db():
        s = _db()
        try:
            SS = _models['SubjectStudent']
            if s.query(SS).filter_by(subject_id=subject_id,
                                     student_id=student_id).first():
                return False
            s.add(SS(subject_id=subject_id, student_id=student_id))
            s.commit()
            return True
        finally:
            s.close()
    with _lock:
        subjects = _subjects_json()
        sub = subjects.get(subject_id)
        if sub is None:
            raise ValueError('Materia inexistente')
        if student_id in (sub.get('students') or []):
            return False
        sub.setdefault('students', []).append(student_id)
        _write_json_atomic(SUBJECTS_FILE, subjects)
        return True


def unenroll_student(subject_id, student_id):
    subject_id, student_id = str(subject_id), str(student_id)
    if _use_db():
        s = _db()
        try:
            SS = _models['SubjectStudent']
            row = s.query(SS).filter_by(subject_id=subject_id,
                                        student_id=student_id).first()
            if not row:
                return False
            s.delete(row)
            s.commit()
            return True
        finally:
            s.close()
    with _lock:
        subjects = _subjects_json()
        sub = subjects.get(subject_id)
        if not sub or student_id not in (sub.get('students') or []):
            return False
        sub['students'].remove(student_id)
        _write_json_atomic(SUBJECTS_FILE, subjects)
        return True


def student_subject_ids(student_id):
    """[subject_id, ...] — materias en las que esta matriculado."""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            SS = _models['SubjectStudent']
            return [r.subject_id for r in
                    s.query(SS).filter_by(student_id=student_id).all()]
        finally:
            s.close()
    return [
        sid for sid, sub in _subjects_json().items()
        if student_id in (sub.get('students') or [])
    ]


# ---------------------------------------------------------------------------
# API publica — exams
# ---------------------------------------------------------------------------

def _exam_public(eid, e):
    return {
        'id': eid, 'subject_id': e.get('subject_id'),
        'title': e.get('title'), 'description': e.get('description', ''),
        'opens_at': e.get('opens_at'), 'closes_at': e.get('closes_at'),
        'status': e.get('status'), 'created_at': e.get('created_at'),
    }


def list_exams(subject_id=None):
    """{exam_id: {...}} ordenados por creacion. subject_id filtra."""
    subject_id = str(subject_id) if subject_id else None
    if _use_db():
        s = _db()
        try:
            Exam = _models['Exam']
            q = s.query(Exam).order_by(Exam.created_at)
            if subject_id:
                q = q.filter_by(subject_id=subject_id)
            return {e.id: _exam_public(e.id, {
                'subject_id': e.subject_id, 'title': e.title,
                'description': e.description or '', 'opens_at': e.opens_at,
                'closes_at': e.closes_at, 'status': e.status,
                'created_at': e.created_at,
            }) for e in q.all()}
        finally:
            s.close()
    out = {}
    for eid, e in _exams_json().items():
        if subject_id and e.get('subject_id') != subject_id:
            continue
        out[eid] = _exam_public(eid, e)
    return dict(sorted(out.items(), key=lambda kv: kv[1].get('created_at') or 0))


def get_exam(exam_id):
    exam_id = str(exam_id)
    exam = list_exams().get(exam_id)
    return _exam_public(exam_id, exam) if exam else None


def exam_is_active(exam_id, now=None):
    exam = get_exam(exam_id)
    return _exam_active(exam, now)


def active_exam(subject_id=None, now=None):
    """Examen abierto actualmente. subject_id filtra por materia."""
    subject_id = str(subject_id) if subject_id else None
    for eid, exam in list_exams(subject_id).items():
        if _exam_active(exam, now):
            return {'id': eid, **exam}
    return None


def create_exam(title, subject_id, description='', opens_at=None, closes_at=None):
    title = (title or '').strip()
    subject_id = str(subject_id or '')
    if not title:
        raise ValueError('El título es requerido')
    if not subject_id:
        raise ValueError('subject_id es requerido')
    exam_id = _slugify(title)
    exam = {
        'subject_id': subject_id, 'title': title,
        'description': description or '',
        'opens_at': opens_at, 'closes_at': closes_at,
        'status': 'draft', 'created_at': time.time(),
    }
    if _use_db():
        s = _db()
        try:
            Exam = _models['Exam']
            existing = {e.id for e in s.query(Exam).all()}
            exam_id = _unique_id(existing, exam_id)
            s.add(Exam(id=exam_id, subject_id=subject_id, title=title,
                       description=description or '', opens_at=opens_at,
                       closes_at=closes_at, status='draft',
                       created_at=time.time()))
            s.commit()
            return {'id': exam_id, **exam}
        finally:
            s.close()
    with _lock:
        exams = _exams_json()
        exam_id = _unique_id(exams, exam_id)
        exam['id'] = exam_id
        exams[exam_id] = exam
        _write_json_atomic(EXAMS_FILE, exams)
        return {'id': exam_id, **exam}


def update_exam(exam_id, fields):
    """Actualiza campos permitidos del examen. None si no existe."""
    exam_id = str(exam_id)
    allowed = {'title', 'description', 'opens_at', 'closes_at', 'status'}
    fields = {k: v for k, v in (fields or {}).items() if k in allowed}
    if 'status' in fields and fields['status'] not in ('draft', 'open', 'closed'):
        raise ValueError('status debe ser draft|open|closed')
    if _use_db():
        s = _db()
        try:
            e = s.query(_models['Exam']).filter_by(id=exam_id).first()
            if not e:
                return None
            for k, v in fields.items():
                setattr(e, k, v)
            s.commit()
            return get_exam(exam_id)
        finally:
            s.close()
    with _lock:
        exams = _exams_json()
        if exam_id not in exams:
            return None
        exams[exam_id].update(fields)
        _write_json_atomic(EXAMS_FILE, exams)
        return get_exam(exam_id)


# ---------------------------------------------------------------------------
# API publica — questions
# ---------------------------------------------------------------------------

def _q_public(q, exam_id=None):
    return {
        'id': q['id'], 'exam_id': q.get('exam_id', exam_id),
        'section': q.get('section', ''), 'position': q.get('position', 0),
        'question': q.get('question', ''), 'points': q.get('points', 0),
        'type': q.get('type', 'text'),
        'answer_key': q.get('answer_key'), 'test_cases': q.get('test_cases'),
    }


def list_questions(exam_id=None):
    """{section: [questions]} ordenadas por position. None = todas."""
    exam_id = str(exam_id) if exam_id else None
    out = {}
    if _use_db():
        s = _db()
        try:
            Question = _models['Question']
            q = s.query(Question).order_by(Question.position)
            if exam_id:
                q = q.filter_by(exam_id=exam_id)
            for row in q.all():
                item = _q_public({
                    'id': row.id, 'exam_id': row.exam_id, 'section': row.section,
                    'position': row.position, 'question': row.question,
                    'points': row.points, 'type': row.type,
                    'answer_key': row.answer_key, 'test_cases': row.test_cases,
                })
                out.setdefault(row.section, []).append(item)
            return out
        finally:
            s.close()
    for qid, q in _questions_json().items():
        if exam_id and q.get('exam_id') != exam_id:
            continue
        item = _q_public({'id': qid, **q})
        out.setdefault(q.get('section', 'general'), []).append(item)
    for section in out:
        out[section].sort(key=lambda x: x.get('position', 0))
    return out


def get_question(qid):
    qid = str(qid)
    if _use_db():
        s = _db()
        try:
            row = s.query(_models['Question']).filter_by(id=qid).first()
            if not row:
                return None
            return _q_public({
                'id': row.id, 'exam_id': row.exam_id, 'section': row.section,
                'position': row.position, 'question': row.question,
                'points': row.points, 'type': row.type,
                'answer_key': row.answer_key, 'test_cases': row.test_cases,
            })
        finally:
            s.close()
    q = _questions_json().get(qid)
    return _q_public({'id': qid, **q}) if q else None


def valid_question_ids(exam_id=None):
    exam_id = str(exam_id) if exam_id else None
    ids = set()
    for questions in list_questions(exam_id).values():
        for q in questions:
            ids.add(str(q['id']))
    return ids


def create_question(exam_id, section, question, points, qtype='text',
                    answer_key=None, test_cases=None, qid=None):
    exam_id = str(exam_id)
    if get_exam(exam_id) is None:
        raise ValueError(f'Examen inexistente: {exam_id}')
    question = (question or '').strip()
    if not question:
        raise ValueError('La pregunta es requerida')
    points = float(points or 0)
    if points <= 0:
        raise ValueError('points debe ser > 0')
    if qtype not in ('text', 'code', 'choice'):
        raise ValueError('type debe ser text|code|choice')

    store_section = section or 'general'
    if _use_db():
        s = _db()
        try:
            Question = _models['Question']
            if not qid:
                existing = {q.id for q in s.query(Question).all()}
                qid = _unique_id(existing, _next_id(existing))
            max_pos = s.query(Question).filter_by(
                exam_id=exam_id, section=store_section).count()
            s.add(Question(id=str(qid), exam_id=exam_id, section=store_section,
                           position=max_pos, question=question, points=points,
                           type=qtype, answer_key=answer_key,
                           test_cases=test_cases))
            s.commit()
            return get_question(qid)
        finally:
            s.close()
    with _lock:
        store = _questions_json()
        if not qid:
            qid = _unique_id(store, _next_id(store))
        max_pos = sum(
            1 for q in store.values()
            if q.get('exam_id') == exam_id and q.get('section') == store_section
        )
        store[str(qid)] = {
            'exam_id': exam_id, 'section': store_section, 'position': max_pos,
            'question': question, 'points': points, 'type': qtype,
            'answer_key': answer_key, 'test_cases': test_cases,
        }
        _write_json_atomic(QUESTIONS_FILE, store)
        return get_question(qid)


def delete_question(qid):
    qid = str(qid)
    if _use_db():
        s = _db()
        try:
            row = s.query(_models['Question']).filter_by(id=qid).first()
            if not row:
                return False
            s.query(_models['Answer']).filter_by(question_id=qid).delete()
            s.delete(row)
            s.commit()
            return True
        finally:
            s.close()
    with _lock:
        store = _questions_json()
        if qid not in store:
            return False
        del store[qid]
        _write_json_atomic(QUESTIONS_FILE, store)
        answers = _answers_json()
        for exam in answers.values():
            for student_answers in exam.values():
                student_answers.pop(qid, None)
        _write_json_atomic(ANSWERS_FILE, answers)
        return True


# ---------------------------------------------------------------------------
# API publica — students (roster global)
# ---------------------------------------------------------------------------

def list_students():
    """{student_id: nombre}"""
    if _use_db():
        s = _db()
        try:
            return {st.id: st.name for st in s.query(_models['Student']).all()}
        finally:
            s.close()
    return {sid: r['name'] for sid, r in _roster_json().items()}


def _student_public(st):
    """Dict publico de estudiante (name/token + campos opcionales)."""
    out = {'id': st['id'], 'name': st.get('name', ''), 'token': st.get('token')}
    for k in _STUDENT_EXTRA_FIELDS:
        if st.get(k):
            out[k] = st[k]
    return out


def get_student(student_id):
    """{'id', 'name', 'token', ...} o None"""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            st = s.query(_models['Student']).filter_by(id=student_id).first()
            return _student_public({
                'id': st.id, 'name': st.name, 'token': st.token,
                'first_name': st.first_name, 'last_name': st.last_name,
                'email': st.email}) if st else None
        finally:
            s.close()
    r = _roster_json().get(student_id)
    return _student_public({'id': student_id, **r}) if r else None


def find_student_by_token(token):
    if not token:
        return None
    if _use_db():
        s = _db()
        try:
            st = s.query(_models['Student']).filter_by(token=token).first()
            return _student_public({
                'id': st.id, 'name': st.name, 'token': st.token,
                'first_name': st.first_name, 'last_name': st.last_name,
                'email': st.email}) if st else None
        finally:
            s.close()
    for sid, r in _roster_json().items():
        if r['token'] == token:
            return _student_public({'id': sid, **r})
    return None


def list_students_full():
    """{id: {name, token, first_name?, last_name?, email?}} — solo staff."""
    if _use_db():
        s = _db()
        try:
            return {
                st.id: _student_public({
                    'id': st.id, 'name': st.name, 'token': st.token,
                    'first_name': st.first_name, 'last_name': st.last_name,
                    'email': st.email})
                for st in s.query(_models['Student']).all()
            }
        finally:
            s.close()
    return {sid: _student_public({'id': sid, **r})
            for sid, r in _roster_json().items()}


def _next_student_id(existing_ids):
    ids = []
    for sid in existing_ids:
        try:
            ids.append(int(sid))
        except (TypeError, ValueError):
            pass
    return str(max(ids) + 1) if ids else '1'


def create_student(name, email=None, first_name=None, last_name=None):
    """Crea un estudiante con token autogenerado."""
    name = (name or '').strip()
    if not name:
        raise ValueError('El nombre es requerido')
    token = secrets.token_hex(8)
    extra = {
        'first_name': (first_name or '').strip() or None,
        'last_name': (last_name or '').strip() or None,
        'email': (email or '').strip() or None,
    }

    if _use_db():
        s = _db()
        try:
            Student = _models['Student']
            existing = {st.id for st in s.query(Student).all()}
            new_id = _next_student_id(existing)
            while new_id in existing:
                new_id = str(int(new_id) + 1)
            s.add(Student(id=new_id, name=name, token=token,
                          created_at=time.time(), **extra))
            s.commit()
            return {'id': new_id, 'name': name, 'token': token, **extra}
        finally:
            s.close()

    if ROSTER_JSON:
        raise ValueError(
            'No se pueden crear estudiantes con ROSTER_JSON definido; '
            'use ROSTER_FILE o base de datos'
        )
    with _lock:
        roster = _roster_json()
        new_id = _next_student_id(roster.keys())
        while new_id in roster:
            new_id = str(int(new_id) + 1)
        roster[new_id] = {'name': name, 'token': token, **extra}
        _write_json_atomic(ROSTER_FILE, roster)
        return {'id': new_id, 'name': name, 'token': token, **extra}


def update_student(student_id, fields):
    """Actualiza name/email/first_name/last_name. None si no existe."""
    student_id = str(student_id)
    allowed = {'name', 'email', 'first_name', 'last_name'}
    fields = {k: ((v or '').strip() or None if k != 'name' else (v or '').strip())
              for k, v in (fields or {}).items() if k in allowed}
    if 'name' in fields and not fields['name']:
        raise ValueError('El nombre no puede quedar vacío')
    fields = {k: v for k, v in fields.items() if v is not None or k != 'name'}

    if _use_db():
        s = _db()
        try:
            st = s.query(_models['Student']).filter_by(id=student_id).first()
            if not st:
                return None
            for k, v in fields.items():
                setattr(st, k, v)
            s.commit()
            return get_student(student_id)
        finally:
            s.close()
    if ROSTER_JSON:
        raise ValueError(
            'No se pueden editar estudiantes con ROSTER_JSON definido; '
            'use ROSTER_FILE o base de datos'
        )
    with _lock:
        roster = _roster_json()
        if student_id not in roster:
            return None
        for k, v in fields.items():
            if v is None:
                roster[student_id].pop(k, None)
            else:
                roster[student_id][k] = v
        _write_json_atomic(ROSTER_FILE, roster)
        return get_student(student_id)


def import_students(subject_id, entries):
    """Crea estudiantes y los matricula en la materia.

    entries: [{'name', 'first_name'?, 'last_name'?, 'email'?}]
    Devuelve {'created': [...], 'errors': [{'index', 'reason'}]}.
    """
    subject_id = str(subject_id)
    created, errors = [], []
    for i, entry in enumerate(entries or []):
        try:
            st = create_student(
                entry.get('name', ''),
                email=entry.get('email'),
                first_name=entry.get('first_name'),
                last_name=entry.get('last_name'),
            )
            enroll_student(subject_id, st['id'])
            created.append(st)
        except (ValueError, KeyError) as e:
            errors.append({'index': i, 'reason': str(e)})
        except Exception as e:
            errors.append({'index': i, 'reason': f'Error inesperado: {e}'})
    return {'created': created, 'errors': errors}


def delete_student(student_id):
    """Elimina estudiante, sus respuestas y sus matriculas."""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            Student, Answer, SS = (
                _models['Student'], _models['Answer'], _models['SubjectStudent'])
            st = s.query(Student).filter_by(id=student_id).first()
            if not st:
                return False
            s.query(Answer).filter_by(student_id=student_id).delete()
            s.query(SS).filter_by(student_id=student_id).delete()
            s.delete(st)
            s.commit()
            return True
        finally:
            s.close()
    if ROSTER_JSON:
        raise ValueError(
            'No se pueden eliminar estudiantes con ROSTER_JSON definido; '
            'use ROSTER_FILE o base de datos'
        )
    with _lock:
        roster = _roster_json()
        if student_id not in roster:
            return False
        del roster[student_id]
        _write_json_atomic(ROSTER_FILE, roster)
        answers = _answers_json()
        for exam_answers in answers.values():
            exam_answers.pop(student_id, None)
        _write_json_atomic(ANSWERS_FILE, answers)
        subjects = _subjects_json()
        for sub in subjects.values():
            if student_id in (sub.get('students') or []):
                sub['students'].remove(student_id)
        _write_json_atomic(SUBJECTS_FILE, subjects)
        return True


# ---------------------------------------------------------------------------
# API publica — answers (por examen)
# ---------------------------------------------------------------------------

def get_answers(student_id, exam_id):
    """{question_id: {answer, submitted_at, graded, score, ...}}"""
    student_id, exam_id = str(student_id), str(exam_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            return {
                a.question_id: {
                    'answer': a.answer,
                    'submitted_at': a.submitted_at,
                    'graded': bool(a.graded),
                    'score': a.score or 0,
                    'graded_by': a.graded_by,
                    'graded_at': a.graded_at,
                }
                for a in s.query(Answer).filter_by(
                    exam_id=exam_id, student_id=student_id).all()
            }
        finally:
            s.close()
    exam_answers = _answers_json().get(exam_id, {})
    return dict(exam_answers.get(student_id, {}))


def save_answers(student_id, exam_id, answers, timestamp):
    """answers: {question_id: texto}. Upsert por pregunta."""
    student_id, exam_id = str(student_id), str(exam_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            for qid, text in answers.items():
                row = s.query(Answer).filter_by(
                    exam_id=exam_id, student_id=student_id,
                    question_id=str(qid)).first()
                if row is None:
                    s.add(Answer(
                        exam_id=exam_id, student_id=student_id,
                        question_id=str(qid), answer=text,
                        submitted_at=timestamp, graded=False, score=0,
                    ))
                else:
                    row.answer = text
                    row.submitted_at = timestamp
                    row.graded = False
                    row.score = 0
                    row.graded_by = None
                    row.graded_at = None
            s.commit()
        finally:
            s.close()
        return
    with _lock:
        data = _answers_json()
        bucket = data.setdefault(exam_id, {}).setdefault(student_id, {})
        for qid, text in answers.items():
            bucket[str(qid)] = {
                'answer': text,
                'submitted_at': timestamp,
                'graded': False,
                'score': 0,
                'graded_by': None,
                'graded_at': None,
            }
        _write_json_atomic(ANSWERS_FILE, data)


def save_grades(student_id, exam_id, grades, graded_by=None):
    """grades: {question_id: {'score': x, 'graded': bool}}"""
    student_id, exam_id = str(student_id), str(exam_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            for qid, g in grades.items():
                row = s.query(Answer).filter_by(
                    exam_id=exam_id, student_id=student_id,
                    question_id=str(qid)).first()
                if row is not None:
                    row.score = g['score']
                    row.graded = g['graded']
                    if g['graded']:
                        row.graded_by = graded_by
                        row.graded_at = time.time()
            s.commit()
        finally:
            s.close()
        return
    with _lock:
        data = _answers_json()
        bucket = data.get(exam_id, {}).get(student_id, {})
        for qid, g in grades.items():
            if qid in bucket:
                bucket[qid]['score'] = g['score']
                bucket[qid]['graded'] = g['graded']
                if g['graded']:
                    bucket[qid]['graded_by'] = graded_by
                    bucket[qid]['graded_at'] = time.time()
        _write_json_atomic(ANSWERS_FILE, data)
