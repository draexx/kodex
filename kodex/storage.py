"""
Capa de almacenamiento para KODEX.

Dos backends transparentes:
- JSON: archivos locales (desarrollo, tests). Activo por defecto.
- PostgreSQL: activo cuando DATABASE_URL esta definida (produccion, ej. Neon).
  Forzar con STORAGE_BACKEND=json|db.
"""
import json
import os
import secrets
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')

QUESTIONS_FILE = os.environ.get('QUESTIONS_FILE', os.path.join(DATA_DIR, 'questions_data.json'))
ANSWERS_FILE = os.environ.get('STUDENTS_FILE', os.path.join(DATA_DIR, 'students_data.json'))
ROSTER_FILE = os.environ.get('ROSTER_FILE', os.path.join(DATA_DIR, 'students.json'))
ROSTER_JSON = os.environ.get('ROSTER_JSON')

_lock = threading.RLock()


# ---------------------------------------------------------------------------
# Backend: JSON (archivos locales)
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


def _normalize_roster(raw):
    """Devuelve {id: {'name', 'token'}}; genera tokens cuando faltan."""
    roster = {}
    for sid, val in (raw or {}).items():
        sid = str(sid)
        if isinstance(val, dict):
            name = str(val.get('name', ''))
            token = val.get('token')
        else:
            name, token = str(val), None
        if not token or token == sid:
            token = secrets.token_hex(8)
        roster[sid] = {'name': name, 'token': token}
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
                    sid: {'name': r['name'], 'token': r['token']}
                    for sid, r in roster.items()
                }
                _write_json_atomic(ROSTER_FILE, out)
    return roster


def _questions_json():
    return _read_json(QUESTIONS_FILE, {})


def _answers_json():
    return _read_json(ANSWERS_FILE, {})


# ---------------------------------------------------------------------------
# Backend: PostgreSQL (SQLAlchemy)
# ---------------------------------------------------------------------------

_engine = None
_Session = None
_Base = None
_models = None


def _db():
    """Devuelve una sesion SQLAlchemy, creando tablas y seed si es necesario."""
    global _engine, _Session, _Base, _models
    if _engine is None:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import declarative_base, sessionmaker

        _Base = declarative_base()
        from sqlalchemy import Column, String, Float, Boolean, Text, JSON, ForeignKey

        class Student(_Base):
            __tablename__ = 'students'
            id = Column(String(32), primary_key=True)
            name = Column(String(200), nullable=False)
            token = Column(String(64), unique=True, nullable=False, index=True)

        class Question(_Base):
            __tablename__ = 'questions'
            id = Column(String(64), primary_key=True)
            section = Column(String(50), nullable=False)
            question = Column(Text, nullable=False)
            points = Column(Float, nullable=False)
            type = Column(String(20), nullable=False)
            answer_key = Column(JSON)
            test_cases = Column(JSON)

        class Answer(_Base):
            __tablename__ = 'answers'
            student_id = Column(String(32), ForeignKey('students.id'), primary_key=True)
            question_id = Column(String(64), ForeignKey('questions.id'), primary_key=True)
            answer = Column(Text)
            timestamp = Column(Float)
            graded = Column(Boolean, default=False)
            score = Column(Float, default=0)

        _models = {'Student': Student, 'Question': Question, 'Answer': Answer}
        _engine = create_engine(os.environ['DATABASE_URL'], pool_pre_ping=True)
        _Base.metadata.create_all(_engine)
        _Session = sessionmaker(bind=_engine)
        _seed_if_empty()
    return _Session()


def _seed_questions_source():
    """Preguntas semilla: init_questions.py o questions_data.json."""
    try:
        from init_questions import questions_db
        if questions_db:
            return questions_db
    except Exception:
        pass
    return _questions_json()


def _seed_if_empty():
    s = _Session()
    try:
        Student, Question = _models['Student'], _models['Question']
        if s.query(Student).count() == 0:
            for sid, r in _normalize_roster(_raw_roster()).items():
                s.add(Student(id=sid, name=r['name'], token=r['token']))
            s.commit()
        if s.query(Question).count() == 0:
            for section, questions in _seed_questions_source().items():
                for q in questions:
                    s.add(Question(
                        id=str(q['id']),
                        section=section,
                        question=q.get('question', ''),
                        points=q.get('points', 0),
                        type=q.get('type', 'text'),
                        answer_key=q.get('answer_key'),
                        test_cases=q.get('test_cases'),
                    ))
            s.commit()
    finally:
        s.close()


# ---------------------------------------------------------------------------
# API publica de almacenamiento
# ---------------------------------------------------------------------------

def _use_db():
    forced = os.environ.get('STORAGE_BACKEND')
    if forced in ('json', 'db'):
        return forced == 'db'
    return bool(os.environ.get('DATABASE_URL'))


def list_students():
    """{student_id: nombre}"""
    if _use_db():
        s = _db()
        try:
            return {st.id: st.name for st in s.query(_models['Student']).all()}
        finally:
            s.close()
    return {sid: r['name'] for sid, r in _roster_json().items()}


def get_student(student_id):
    """{'id', 'name', 'token'} o None"""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            st = s.query(_models['Student']).filter_by(id=student_id).first()
            return {'id': st.id, 'name': st.name, 'token': st.token} if st else None
        finally:
            s.close()
    r = _roster_json().get(student_id)
    return {'id': student_id, 'name': r['name'], 'token': r['token']} if r else None


def find_student_by_token(token):
    """Busca estudiante por token. None si no existe."""
    if not token:
        return None
    if _use_db():
        s = _db()
        try:
            st = s.query(_models['Student']).filter_by(token=token).first()
            return {'id': st.id, 'name': st.name, 'token': st.token} if st else None
        finally:
            s.close()
    for sid, r in _roster_json().items():
        if r['token'] == token:
            return {'id': sid, 'name': r['name'], 'token': r['token']}
    return None


def list_questions():
    """{seccion: [preguntas completas, con answer_key/test_cases]}"""
    if _use_db():
        s = _db()
        try:
            out = {}
            for q in s.query(_models['Question']).all():
                out.setdefault(q.section, []).append({
                    'id': q.id,
                    'question': q.question,
                    'points': q.points,
                    'type': q.type,
                    'answer_key': q.answer_key,
                    'test_cases': q.test_cases,
                })
            return out
        finally:
            s.close()
    raw = _questions_json()
    return {
        section: [
            {
                'id': str(q['id']),
                'question': q.get('question', ''),
                'points': q.get('points', 0),
                'type': q.get('type', 'text'),
                'answer_key': q.get('answer_key'),
                'test_cases': q.get('test_cases'),
            }
            for q in questions
        ]
        for section, questions in raw.items()
    }


def valid_question_ids():
    ids = set()
    for questions in list_questions().values():
        for q in questions:
            ids.add(str(q['id']))
    return ids


def get_answers(student_id):
    """{question_id: {answer, timestamp, graded, score}}"""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            return {
                a.question_id: {
                    'answer': a.answer,
                    'timestamp': a.timestamp,
                    'graded': bool(a.graded),
                    'score': a.score or 0,
                }
                for a in s.query(Answer).filter_by(student_id=student_id).all()
            }
        finally:
            s.close()
    return dict(_answers_json().get(student_id, {}))


def save_answers(student_id, answers, timestamp):
    """answers: {question_id: texto}. Upsert por pregunta."""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            for qid, text in answers.items():
                row = s.query(Answer).filter_by(
                    student_id=student_id, question_id=str(qid)
                ).first()
                if row is None:
                    s.add(Answer(
                        student_id=student_id, question_id=str(qid),
                        answer=text, timestamp=timestamp,
                        graded=False, score=0,
                    ))
                else:
                    row.answer = text
                    row.timestamp = timestamp
                    row.graded = False
                    row.score = 0
            s.commit()
        finally:
            s.close()
        return
    with _lock:
        data = _answers_json()
        bucket = data.setdefault(student_id, {})
        for qid, text in answers.items():
            bucket[str(qid)] = {
                'answer': text,
                'timestamp': timestamp,
                'graded': False,
                'score': 0,
            }
        _write_json_atomic(ANSWERS_FILE, data)


def save_grades(student_id, grades):
    """grades: {question_id: {'score': x, 'graded': bool}}"""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            Answer = _models['Answer']
            for qid, g in grades.items():
                row = s.query(Answer).filter_by(
                    student_id=student_id, question_id=str(qid)
                ).first()
                if row is not None:
                    row.score = g['score']
                    row.graded = g['graded']
            s.commit()
        finally:
            s.close()
        return
    with _lock:
        data = _answers_json()
        bucket = data.get(student_id, {})
        for qid, g in grades.items():
            if qid in bucket:
                bucket[qid]['score'] = g['score']
                bucket[qid]['graded'] = g['graded']
        _write_json_atomic(ANSWERS_FILE, data)


# ---------------------------------------------------------------------------
# Administración de estudiantes (dashboard del profesor)
# ---------------------------------------------------------------------------

def list_students_full():
    """{id: {'name', 'token'}} — incluye tokens (solo admin)."""
    if _use_db():
        s = _db()
        try:
            return {
                st.id: {'name': st.name, 'token': st.token}
                for st in s.query(_models['Student']).all()
            }
        finally:
            s.close()
    return dict(_roster_json())


def _next_student_id(roster):
    ids = []
    for sid in roster:
        try:
            ids.append(int(sid))
        except (TypeError, ValueError):
            pass
    return str(max(ids) + 1) if ids else '1'


def create_student(name):
    """Crea un estudiante con token autogenerado. Devuelve {'id','name','token'}."""
    name = (name or '').strip()
    if not name:
        raise ValueError('El nombre es requerido')
    token = secrets.token_hex(8)

    if _use_db():
        s = _db()
        try:
            Student = _models['Student']
            new_id = _next_student_id({st.id: {} for st in s.query(Student).all()})
            while s.query(Student).filter_by(id=new_id).first():
                new_id = str(int(new_id) + 1)
            s.add(Student(id=new_id, name=name, token=token))
            s.commit()
            return {'id': new_id, 'name': name, 'token': token}
        finally:
            s.close()

    if ROSTER_JSON:
        raise ValueError(
            'No se pueden crear estudiantes con ROSTER_JSON definido; '
            'use ROSTER_FILE o base de datos'
        )
    with _lock:
        roster = _roster_json()
        new_id = _next_student_id(roster)
        while new_id in roster:
            new_id = str(int(new_id) + 1)
        roster[new_id] = {'name': name, 'token': token}
        _write_json_atomic(ROSTER_FILE, roster)
        return {'id': new_id, 'name': name, 'token': token}


def delete_student(student_id):
    """Elimina estudiante y sus respuestas. False si no existe."""
    student_id = str(student_id)
    if _use_db():
        s = _db()
        try:
            Student, Answer = _models['Student'], _models['Answer']
            st = s.query(Student).filter_by(id=student_id).first()
            if not st:
                return False
            s.query(Answer).filter_by(student_id=student_id).delete()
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
        answers.pop(student_id, None)
        _write_json_atomic(ANSWERS_FILE, answers)
        return True
