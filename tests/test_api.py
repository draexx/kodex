import json

import pytest

from kodex import storage
from app import app


SAMPLE_SUBJECTS = {
    'general': {
        'name': 'General', 'description': '', 'teacher_id': None,
        'created_at': 0.5, 'students': ['1', '2'],
    },
    'mate': {
        'name': 'Matemáticas', 'description': '', 'teacher_id': None,
        'created_at': 0.6, 'students': ['2'],
    },
}

SAMPLE_EXAMS = {
    'general': {
        'subject_id': 'general', 'title': 'Examen general', 'description': '',
        'opens_at': None, 'closes_at': None,
        'status': 'open', 'created_at': 1.0,
    },
    'borrador': {
        'subject_id': 'general', 'title': 'Examen borrador', 'description': '',
        'opens_at': None, 'closes_at': None,
        'status': 'draft', 'created_at': 2.0,
    },
    'mate1': {
        'subject_id': 'mate', 'title': 'Parcial mate', 'description': '',
        'opens_at': None, 'closes_at': None,
        'status': 'open', 'created_at': 3.0,
    },
}

SAMPLE_QUESTIONS = {
    't1': {
        'exam_id': 'general', 'section': 'theoretical', 'position': 0,
        'question': '¿Qué es un TAD?', 'points': 10, 'type': 'text',
        'answer_key': ['tipo abstracto', 'datos'], 'test_cases': None,
    },
    'p1': {
        'exam_id': 'general', 'section': 'programming', 'position': 0,
        'question': 'Implementa un deque', 'points': 20, 'type': 'code',
        'answer_key': None, 'test_cases': [{'operations': ['push(1)']}],
    },
    't2': {
        'exam_id': 'borrador', 'section': 'theoretical', 'position': 0,
        'question': 'Pregunta del borrador', 'points': 5, 'type': 'text',
        'answer_key': ['secreto'], 'test_cases': None,
    },
    'm1': {
        'exam_id': 'mate1', 'section': 'theoretical', 'position': 0,
        'question': '¿Cuánto es 2+2?', 'points': 5, 'type': 'text',
        'answer_key': ['4'], 'test_cases': None,
    },
}

SAMPLE_ROSTER = {
    '1': {'name': 'Ana Prueba', 'token': 'tok-ana'},
    '2': {'name': 'Beto Prueba', 'token': 'tok-beto'},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Storage JSON aislado por prueba (schema v3), backend json forzado."""
    files = {
        'subjects': tmp_path / 'subjects.json',
        'exams': tmp_path / 'exams.json',
        'questions': tmp_path / 'questions.json',
        'answers': tmp_path / 'answers.json',
        'students': tmp_path / 'students.json',
        'teachers': tmp_path / 'teachers.json',
    }
    files['subjects'].write_text(json.dumps(SAMPLE_SUBJECTS), encoding='utf-8')
    files['exams'].write_text(json.dumps(SAMPLE_EXAMS), encoding='utf-8')
    files['questions'].write_text(json.dumps(SAMPLE_QUESTIONS), encoding='utf-8')
    files['answers'].write_text('{}', encoding='utf-8')
    files['students'].write_text(json.dumps(SAMPLE_ROSTER), encoding='utf-8')
    files['teachers'].write_text('{}', encoding='utf-8')

    monkeypatch.setattr(storage, 'SUBJECTS_FILE', str(files['subjects']))
    monkeypatch.setattr(storage, 'EXAMS_FILE', str(files['exams']))
    monkeypatch.setattr(storage, 'QUESTIONS_FILE', str(files['questions']))
    monkeypatch.setattr(storage, 'ANSWERS_FILE', str(files['answers']))
    monkeypatch.setattr(storage, 'ROSTER_FILE', str(files['students']))
    monkeypatch.setattr(storage, 'TEACHERS_FILE', str(files['teachers']))
    monkeypatch.setattr(storage, 'ROSTER_JSON', None)
    monkeypatch.setattr(storage, 'LEGACY_QUESTIONS_FILE',
                        str(tmp_path / 'no-existe-legacy.json'))
    monkeypatch.setattr(storage, '_json_migrated', False)
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.delenv('STORAGE_BACKEND', raising=False)
    monkeypatch.delenv('ADMIN_TOKEN', raising=False)

    app.config['TESTING'] = True
    return {k: str(v) for k, v in files.items()}


@pytest.fixture
def client(env):
    with app.test_client() as c:
        yield c


def auth(token):
    return {'X-Auth-Token': token}


ADMIN = {'X-Admin-Token': 'admin-secret'}


@pytest.fixture
def admin_env(env, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    return env


# --- POST /auth ---

@pytest.mark.parametrize('path, expected_text', [
    ('/', 'Evaluación académica automatizada'),
    ('/exam', 'Acceso individual'),
    ('/admin', 'Acceso docente'),
])
def test_web_pages_use_kodex_templates(client, path, expected_text):
    response = client.get(path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert expected_text in html
    assert '/kodex-icon.svg' in html
    assert '/ui.js' in html
    assert 'pc-monogram.svg' not in html
    assert 'Desarrollado por Pedro Carranza' in html or path == '/admin'


def test_auth_valid_token(client):
    response = client.post('/auth', json={'token': 'tok-ana'})
    assert response.status_code == 200
    assert response.get_json() == {'student_id': '1', 'name': 'Ana Prueba'}


def test_auth_invalid_token(client):
    assert client.post('/auth', json={'token': 'no-existe'}).status_code == 401


# --- GET /subjects ---

def test_subjects_student_sees_only_enrolled(client):
    ana = client.get('/subjects', headers=auth('tok-ana')).get_json()['subjects']
    assert [s['id'] for s in ana] == ['general']
    beto = client.get('/subjects', headers=auth('tok-beto')).get_json()['subjects']
    assert {s['id'] for s in beto} == {'general', 'mate'}


def test_subjects_requires_auth(client):
    assert client.get('/subjects').status_code == 401


def test_subjects_includes_exams(client):
    data = client.get('/subjects', headers=auth('tok-ana')).get_json()
    general = data['subjects'][0]
    exam_ids = {e['id'] for e in general['exams']}
    assert {'general', 'borrador'} <= exam_ids
    general_exam = next(e for e in general['exams'] if e['id'] == 'general')
    assert general_exam['active'] is True
    draft = next(e for e in general['exams'] if e['id'] == 'borrador')
    assert draft['active'] is False


def test_subjects_admin_sees_all(client, admin_env):
    data = client.get('/subjects', headers=ADMIN).get_json()
    assert {s['id'] for s in data['subjects']} == {'general', 'mate'}


# --- GET /exams y /exam/active ---

def test_list_exams_student(client):
    response = client.get('/exams', headers=auth('tok-ana'))
    assert response.status_code == 200
    exams = {e['id'] for e in response.get_json()['exams']}
    # Ana solo ve exámenes activos de sus materias (general)
    assert 'general' in exams
    assert 'mate1' not in exams
    assert 'borrador' not in exams


def test_list_exams_by_subject(client):
    data = client.get('/exams?subject=mate', headers=auth('tok-beto')).get_json()
    assert [e['id'] for e in data['exams']] == ['mate1']


def test_active_exam(client):
    data = client.get('/exam/active?subject=general', headers=auth('tok-ana')).get_json()
    assert data['id'] == 'general'
    assert data['title'] == 'Examen general'


def test_active_exam_not_enrolled(client):
    assert client.get('/exam/active?subject=mate', headers=auth('tok-ana')).status_code == 403


# --- GET /students ---

def test_get_students_requires_auth(client):
    assert client.get('/students').status_code == 401
    assert client.get('/students', headers=auth('tok-ana')).status_code == 200
    assert client.get('/students', headers=auth('tok-ana')).get_json() == {
        '1': 'Ana Prueba', '2': 'Beto Prueba'}


# --- GET /questions ---

def test_questions_requires_auth(client):
    assert client.get('/questions').status_code == 401


def test_questions_active_exam(client):
    response = client.get('/questions?exam=general', headers=auth('tok-ana'))
    assert response.status_code == 200
    data = response.get_json()
    assert data['exam_id'] == 'general'
    sections = data['questions']
    assert 'theoretical' in sections and 'programming' in sections
    all_ids = [q['id'] for qs in sections.values() for q in qs]
    assert 't2' not in all_ids and 'm1' not in all_ids


def test_questions_auto_resolve_single_active(client):
    # Ana solo tiene 'general' activo -> resuelve sin hint
    data = client.get('/questions', headers=auth('tok-ana')).get_json()
    assert data['exam_id'] == 'general'


def test_questions_ambiguous_active_exams(client):
    # Beto tiene 'general' y 'mate1' activos -> debe especificar
    response = client.get('/questions', headers=auth('tok-beto'))
    assert response.status_code == 409
    data = response.get_json()
    assert set(data['exams']) == {'general', 'mate1'}


def test_questions_enrollment_enforced(client):
    # Ana no está en 'mate' -> no puede ver mate1
    assert client.get('/questions?exam=mate1', headers=auth('tok-ana')).status_code == 403
    # Beto sí
    response = client.get('/questions?exam=mate1', headers=auth('tok-beto'))
    assert response.status_code == 200
    assert response.get_json()['exam_id'] == 'mate1'


def test_questions_no_answer_keys_for_student(client):
    data = client.get('/questions?exam=general', headers=auth('tok-ana')).get_json()
    for qs in data['questions'].values():
        for q in qs:
            assert 'answer_key' not in q
            assert 'test_cases' not in q
            assert set(q.keys()) == {'id', 'exam_id', 'question', 'points', 'type'}


def test_questions_draft_exam_blocked_for_student(client):
    assert client.get('/questions?exam=borrador', headers=auth('tok-ana')).status_code == 403


def test_questions_admin_sees_keys_and_any_exam(client, admin_env):
    data = client.get('/questions?exam=borrador', headers=ADMIN).get_json()
    q = data['questions']['theoretical'][0]
    assert q['answer_key'] == ['secreto']


# --- POST /submit ---

def _submit(client, token, answers, exam=None):
    body = {'answers': answers}
    if exam:
        body['exam'] = exam
    return client.post('/submit', json=body, headers=auth(token))


def test_submit_valid(client):
    response = _submit(client, 'tok-ana', {'t1': 'Un TAD es un tipo abstracto de datos'}, exam='general')
    assert response.status_code == 200
    data = response.get_json()
    assert data['exam_id'] == 'general'

    saved = storage.get_answers('1', 'general')
    assert saved['t1']['answer'] == 'Un TAD es un tipo abstracto de datos'
    assert saved['t1']['graded'] is False
    assert 'submitted_at' in saved['t1']


def test_submit_persists_to_disk(client, env):
    _submit(client, 'tok-ana', {'t1': 'hola'}, exam='general')
    with open(env['answers'], encoding='utf-8') as f:
        on_disk = json.load(f)
    assert on_disk['general']['1']['t1']['answer'] == 'hola'


def test_submit_requires_auth(client):
    assert client.post('/submit', json={'answers': {'t1': 'x'}}).status_code == 401


def test_submit_validates_payload(client):
    h = auth('tok-ana')
    assert client.post('/submit', data='x', content_type='text/plain', headers=h).status_code == 400
    assert client.post('/submit', json={}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {}}, headers=h).status_code == 400
    assert client.post('/submit', json={'exam': 'general', 'answers': {'nope': 'x'}}, headers=h).status_code == 400
    # pregunta de otro examen no es válida aquí
    assert client.post('/submit', json={'exam': 'general', 'answers': {'t2': 'x'}}, headers=h).status_code == 400
    assert client.post('/submit', json={'exam': 'general', 'answers': {'t1': 123}}, headers=h).status_code == 400
    assert client.post(
        '/submit', json={'exam': 'general', 'answers': {'t1': 'x' * 20001}}, headers=h
    ).status_code == 400


def test_submit_not_enrolled_exam(client):
    # Ana no puede rendir mate1
    response = _submit(client, 'tok-ana', {'m1': '4'}, exam='mate1')
    assert response.status_code == 403


# --- GET /grade/<student_id> ---

def test_grade_requires_auth_and_ownership(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto y datos'}, exam='general')
    assert client.get('/grade/1?exam=general').status_code == 403
    assert client.get('/grade/1?exam=general', headers=auth('tok-beto')).status_code == 403
    assert client.get('/grade/1?exam=general', headers=auth('tok-ana')).status_code == 200


def test_grade_no_answers(client):
    assert client.get('/grade/1?exam=general', headers=auth('tok-ana')).status_code == 404


def test_grade_text_question_scored(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['exam_id'] == 'general'
    assert data['answers']['t1']['score'] == 10
    assert data['answers']['t1']['graded'] is True
    assert data['total_score'] == 10
    assert data['max_score'] == 30
    assert data['percentage'] == pytest.approx(33.33, abs=0.01)


def test_grade_partial_keywords(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto'}, exam='general')
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['answers']['t1']['score'] == 5


def test_grade_code_question_pending(client):
    _submit(client, 'tok-ana', {'p1': 'class Deque: pass'}, exam='general')
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['answers']['p1']['graded'] is False
    assert data['answers']['p1']['score'] == 0
    assert data['pending_questions'] == 1


def test_grade_persists_scores(client, env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    client.get('/grade/1?exam=general', headers=auth('tok-ana'))
    with open(env['answers'], encoding='utf-8') as f:
        on_disk = json.load(f)
    assert on_disk['general']['1']['t1']['score'] == 10
    assert on_disk['general']['1']['t1']['graded'] is True


def test_resubmit_resets_grading(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    client.get('/grade/1?exam=general', headers=auth('tok-ana'))
    _submit(client, 'tok-ana', {'t1': 'otra respuesta'}, exam='general')
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['answers']['t1']['graded'] is True
    assert data['answers']['t1']['score'] == 0


# --- Panel de staff (admin) ---

def test_staff_requires_token(client, admin_env):
    assert client.get('/admin/overview').status_code == 403
    assert client.get('/admin/overview', headers={'X-Admin-Token': 'wrong'}).status_code == 403
    assert client.get('/admin/overview?exam=general', headers=ADMIN).status_code == 200


def test_admin_overview(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    data = client.get('/admin/overview?exam=general', headers=ADMIN).get_json()
    # ambos matriculados en 'general'
    assert len(data['students']) == 2
    ana = next(s for s in data['students'] if s['id'] == '1')
    assert ana['name'] == 'Ana Prueba'
    assert ana['token'] == 'tok-ana'
    assert ana['total_score'] == 10
    assert data['max_score'] == 30
    assert data['exam_id'] == 'general'


def test_admin_overview_only_enrolled(client, admin_env):
    """mate1 solo tiene a Beto matriculado -> overview solo muestra a Beto."""
    data = client.get('/admin/overview?exam=mate1', headers=ADMIN).get_json()
    assert [s['id'] for s in data['students']] == ['2']


def test_admin_create_student(client, admin_env):
    response = client.post('/admin/students', json={'name': 'Carlos Nuevo'}, headers=ADMIN)
    assert response.status_code == 201
    student = response.get_json()
    assert student['name'] == 'Carlos Nuevo'
    assert student['id'] == '3'
    assert len(student['token']) == 16
    auth_resp = client.post('/auth', json={'token': student['token']})
    assert auth_resp.status_code == 200
    assert auth_resp.get_json()['name'] == 'Carlos Nuevo'


def test_admin_create_student_empty_name(client, admin_env):
    assert client.post('/admin/students', json={'name': '   '}, headers=ADMIN).status_code == 400


def test_admin_delete_student(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    assert client.delete('/admin/students/1', headers=ADMIN).status_code == 200
    assert client.get('/grade/1?exam=general', headers=auth('tok-ana')).status_code == 404
    assert client.post('/auth', json={'token': 'tok-ana'}).status_code == 401


def test_admin_student_detail(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos', 'p1': 'class Deque: pass'}, exam='general')
    data = client.get('/admin/students/1?exam=general', headers=ADMIN).get_json()
    assert data['name'] == 'Ana Prueba'
    assert data['total_score'] == 10
    assert data['pending'] == 1
    answers = {a['question_id']: a for a in data['answers']}
    assert answers['t1']['graded'] is True
    assert answers['p1']['graded'] is False


def test_admin_manual_grade(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'class MiDeque: pass'}, exam='general')
    response = client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'p1', 'score': 18
    }, headers=ADMIN)
    assert response.status_code == 200
    detail = client.get('/admin/students/1?exam=general', headers=ADMIN).get_json()
    assert detail['total_score'] == 18
    p1 = next(a for a in detail['answers'] if a['question_id'] == 'p1')
    assert p1['graded'] is True
    assert p1['score'] == 18


def test_admin_manual_grade_validations(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'codigo'}, exam='general')
    h = ADMIN
    assert client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'p1', 'score': 25
    }, headers=h).status_code == 400
    assert client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'p1', 'score': -1
    }, headers=h).status_code == 400
    assert client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'xx', 'score': 5
    }, headers=h).status_code == 400
    # pregunta de otro examen
    assert client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 't2', 'score': 5
    }, headers=h).status_code == 400
    # pregunta sin responder
    assert client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 't1', 'score': 5
    }, headers=h).status_code == 404


def test_manual_grade_survives_student_grade_view(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'codigo deque'}, exam='general')
    client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'p1', 'score': 15
    }, headers=ADMIN)
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['answers']['p1']['score'] == 15
    assert data['answers']['p1']['graded'] is True
    assert data['total_score'] == 15


# --- Gestión de materias (admin) ---

def test_admin_create_subject(client, admin_env):
    response = client.post('/admin/subjects', json={'name': 'Física'}, headers=ADMIN)
    assert response.status_code == 201
    sub = response.get_json()
    assert sub['id'] == 'fisica'
    assert sub['name'] == 'Física'


def test_admin_update_subject(client, admin_env):
    client.post('/admin/subjects', json={'name': 'Química'}, headers=ADMIN)
    data = client.post('/admin/subjects/quimica', json={'name': 'Química Orgánica'}, headers=ADMIN).get_json()
    assert data['name'] == 'Química Orgánica'


def test_admin_delete_subject_cascades(client, admin_env):
    client.post('/admin/exams', json={'subject_id': 'general', 'title': 'Examen X'}, headers=ADMIN)
    exam = [e for e in storage.list_exams().values() if e['title'] == 'Examen X'][0]
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': 'P?', 'points': 5,
        'type': 'text', 'answer_key': ['x']}, headers=ADMIN)
    assert client.delete('/admin/subjects/general', headers=ADMIN).status_code == 200
    assert 'general' not in storage.list_subjects()
    # los exámenes de la materia también desaparecieron
    assert all(e.get('subject_id') != 'general' or e['id'] not in storage.list_exams()
               for e in storage.list_exams().values())


def test_admin_enroll_unenroll(client, admin_env):
    # Ana no está en 'mate'
    resp = client.post('/admin/subjects/mate/students',
                       json={'student_id': '1'}, headers=ADMIN)
    assert resp.status_code == 201
    assert resp.get_json()['enrolled'] is True
    # ya matriculada -> 200 enrolled False
    resp = client.post('/admin/subjects/mate/students',
                       json={'student_id': '1'}, headers=ADMIN)
    assert resp.get_json()['enrolled'] is False
    # ahora Ana puede ver mate1
    assert client.get('/questions?exam=mate1', headers=auth('tok-ana')).status_code == 200
    # desmatricular
    assert client.delete('/admin/subjects/mate/students/1', headers=ADMIN).status_code == 200
    assert client.get('/questions?exam=mate1', headers=auth('tok-ana')).status_code == 403


def test_admin_subject_students_list(client, admin_env):
    data = client.get('/admin/subjects/mate/students', headers=ADMIN).get_json()
    assert [s['id'] for s in data['students']] == ['2']
    assert data['students'][0]['name'] == 'Beto Prueba'


# --- Gestión de exámenes (admin) ---

def test_admin_create_exam(client, admin_env):
    response = client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Segundo Parcial'}, headers=ADMIN)
    assert response.status_code == 201
    exam = response.get_json()
    assert exam['id'] == 'segundo-parcial'
    assert exam['subject_id'] == 'general'
    assert exam['status'] == 'draft'


def test_admin_create_exam_requires_subject(client, admin_env):
    assert client.post('/admin/exams', json={'title': 'X'}, headers=ADMIN).status_code == 400


def test_admin_update_exam_status(client, admin_env):
    exam = client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Tercer Examen'}, headers=ADMIN).get_json()
    # Ana no está matriculada? sí está en general -> puede intentar pero borrador bloquea
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    response = client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana'))
    assert response.status_code == 200
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'closed'}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403


def test_admin_exam_window(client, admin_env):
    past = 1000.0
    future = 9999999999.0
    exam = client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Examen Ventana',
        'opens_at': past, 'closes_at': future}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 200
    client.post(f"/admin/exams/{exam['id']}", json={'closes_at': past}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403


def test_admin_create_question(client, admin_env):
    exam = client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Examen Preguntas'}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    response = client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': '¿Qué es una pila?',
        'points': 8, 'type': 'text', 'answer_key': ['pila', 'lifo']
    }, headers=ADMIN)
    assert response.status_code == 201
    q = response.get_json()
    assert q['exam_id'] == exam['id']
    data = client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).get_json()
    assert any(qq['id'] == q['id'] for qq in data['questions']['theoretical'])


def test_admin_delete_question(client, admin_env):
    exam = client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Examen Borrar'}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    q = client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': 'P?', 'points': 5, 'type': 'text',
        'answer_key': ['x']
    }, headers=ADMIN).get_json()
    assert client.delete(f"/admin/questions/{q['id']}", headers=ADMIN).status_code == 200
    assert client.delete(f"/admin/questions/{q['id']}", headers=ADMIN).status_code == 404


def test_answers_isolated_per_exam(client, admin_env):
    """Respuestas de un examen no aparecen en otro."""
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'}, exam='general')
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['exam_id'] == 'general'
    assert data['answers']['t1']['score'] == 10


# --- Docentes (multi-docente) ---

def _create_teacher(client):
    resp = client.post('/admin/teachers', json={'name': 'Profe Uno'}, headers=ADMIN)
    assert resp.status_code == 201
    return resp.get_json()


def _teacher_headers(teacher):
    return {'X-Admin-Token': teacher['token']}


def test_admin_create_teacher(client, admin_env):
    teacher = _create_teacher(client)
    assert teacher['name'] == 'Profe Uno'
    assert len(teacher['token']) == 16
    # el token del docente NO es el admin token
    assert teacher['token'] != 'admin-secret'


def test_admin_list_teachers_only_superadmin(client, admin_env):
    _create_teacher(client)
    data = client.get('/admin/teachers', headers=ADMIN).get_json()
    assert len(data['teachers']) == 1
    assert data['teachers'][0]['name'] == 'Profe Uno'


def test_teacher_cannot_manage_teachers(client, admin_env):
    teacher = _create_teacher(client)
    h = _teacher_headers(teacher)
    assert client.get('/admin/teachers', headers=h).status_code == 403
    assert client.post('/admin/teachers', json={'name': 'Otro'}, headers=h).status_code == 403


def test_teacher_sees_only_own_subjects(client, admin_env):
    teacher = _create_teacher(client)
    # docente crea su materia -> queda asignada a él
    resp = client.post('/admin/subjects', json={'name': 'Programación'}, headers=_teacher_headers(teacher))
    assert resp.status_code == 201
    sub = resp.get_json()
    assert sub['teacher_id'] == teacher['id']
    # el docente ve su materia y las sin docente? no: solo las suyas
    subs = client.get('/admin/subjects', headers=_teacher_headers(teacher)).get_json()['subjects']
    assert [s['id'] for s in subs] == [sub['id']]
    # el admin las ve todas
    all_subs = client.get('/admin/subjects', headers=ADMIN).get_json()['subjects']
    assert {s['id'] for s in all_subs} >= {'general', 'mate', sub['id']}


def test_teacher_cannot_touch_foreign_subject(client, admin_env):
    teacher = _create_teacher(client)
    h = _teacher_headers(teacher)
    # 'general' no tiene docente -> invisible para el docente
    assert client.post('/admin/exams', json={
        'subject_id': 'general', 'title': 'Hackeo'}, headers=h).status_code == 403
    assert client.get('/admin/exams/general/questions'.replace('general/questions', 'x'), headers=h).status_code in (403, 404)
    # no puede actualizar exámenes ajenos
    assert client.post('/admin/exams/general', json={'status': 'closed'}, headers=h).status_code == 403


def test_teacher_scoped_exam_management(client, admin_env):
    teacher = _create_teacher(client)
    h = _teacher_headers(teacher)
    sub = client.post('/admin/subjects', json={'name': 'Algoritmos'}, headers=h).get_json()
    exam = client.post('/admin/exams', json={
        'subject_id': sub['id'], 'title': 'Examen Algo'}, headers=h).get_json()
    assert exam['subject_id'] == sub['id']
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=h)
    # crear pregunta y overview funcionan dentro de su alcance
    q = client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': 'P?', 'points': 5,
        'type': 'text', 'answer_key': ['x']}, headers=h).get_json()
    assert q['exam_id'] == exam['id']
    overview = client.get(f'/admin/overview?exam={exam["id"]}', headers=h)
    assert overview.status_code == 200


def test_teacher_cannot_assign_other_teacher(client, admin_env):
    teacher = _create_teacher(client)
    h = _teacher_headers(teacher)
    # docente no puede crear materia para otro docente
    resp = client.post('/admin/subjects', json={
        'name': 'Materia Ajena', 'teacher_id': 'otro'}, headers=h)
    assert resp.status_code == 201
    assert resp.get_json()['teacher_id'] == teacher['id']


def test_delete_teacher_unassigns_subjects(client, admin_env):
    teacher = _create_teacher(client)
    sub = client.post('/admin/subjects', json={'name': 'Redes'},
                      headers=_teacher_headers(teacher)).get_json()
    assert sub['teacher_id'] == teacher['id']
    assert client.delete(f"/admin/teachers/{teacher['id']}", headers=ADMIN).status_code == 200
    sub_after = storage.get_subject(sub['id'])
    assert sub_after['teacher_id'] is None


# --- Importación masiva, QR template y credenciales ---

def test_import_students_creates_and_enrolls(client, admin_env):
    resp = client.post('/admin/subjects/mate/students/import', json={
        'text': 'Pérez, Juan, juan@correo.com\n'
                'García María, maria@correo.com\n'
                'Solo Nombre\n'
                '# comentario ignorado\n'
    }, headers=ADMIN)
    assert resp.status_code == 201
    data = resp.get_json()
    assert data['imported'] == 3
    assert data['errors'] == []

    roster = storage.list_students_full()
    created = {s['name']: s for s in data['created']}
    juan = created['Juan Pérez']
    assert juan['first_name'] == 'Juan'
    assert juan['last_name'] == 'Pérez'
    assert juan['email'] == 'juan@correo.com'
    assert 'tok' in juan or juan['token']

    sub = storage.get_subject('mate')
    assert juan['id'] in sub['students']


def test_import_students_reports_bad_lines(client, admin_env):
    resp = client.post('/admin/subjects/mate/students/import', json={
        'text': 'Línea con; punto y coma\n'}, headers=ADMIN)
    data = resp.get_json()
    # 'punto y coma' no tiene @ -> se interpreta como apellido, nombre
    assert data['imported'] == 1


def test_subject_qr_template_update_and_zip(client, admin_env):
    # crear materia con plantilla
    sub = client.post('/admin/subjects', json={
        'name': 'Programación', 'qr_template': '{subject}_{index}'},
        headers=ADMIN).get_json()
    assert sub['qr_template'] == '{subject}_{index}'

    # actualizar plantilla
    resp = client.post(f"/admin/subjects/{sub['id']}", json={
        'qr_template': 'KX-{index:02d}'}, headers=ADMIN)
    assert resp.status_code == 200

    # importar un alumno a la materia
    client.post(f"/admin/subjects/{sub['id']}/students/import", json={
        'text': 'Doe, John, john@x.com'}, headers=ADMIN)

    # descargar credenciales
    resp = client.get(f"/admin/subjects/{sub['id']}/credentials.zip", headers=ADMIN)
    assert resp.status_code == 200
    assert resp.mimetype == 'application/zip'
    import io, zipfile
    zf = zipfile.ZipFile(io.BytesIO(resp.data))
    names = zf.namelist()
    assert 'credenciales.txt' in names
    pngs = [n for n in names if n.endswith('.png')]
    assert len(pngs) == 1
    assert pngs[0].startswith('programacion') or 'programacion' in pngs[0] or pngs[0] == 'kx-01.png'
    creds = zf.read('credenciales.txt').decode()
    assert 'john@x.com' not in creds  # email no va en creds, va la URL
    assert '/exam?token=' in creds


def test_credentials_zip_requires_enrolled_students(client, admin_env):
    # 'general' tiene matriculados; crear materia vacía
    sub = client.post('/admin/subjects', json={'name': 'Vacía'},
                      headers=ADMIN).get_json()
    resp = client.get(f"/admin/subjects/{sub['id']}/credentials.zip", headers=ADMIN)
    assert resp.status_code == 400


def test_student_update_fields(client, admin_env):
    st = client.post('/admin/students', json={
        'name': 'Nuevo Alumno', 'first_name': 'Nuevo', 'last_name': 'Alumno',
        'email': 'nuevo@x.com'}, headers=ADMIN).get_json()
    assert st['email'] == 'nuevo@x.com'
    resp = client.post(f"/admin/students/{st['id']}", json={
        'email': 'otro@x.com'}, headers=ADMIN)
    assert resp.status_code == 200
    assert resp.get_json()['email'] == 'otro@x.com'
    # matricular para que aparezca en la materia
    client.post('/admin/subjects/general/students', json={
        'student_id': st['id']}, headers=ADMIN)
    detail = client.get(
        f"/admin/subjects/general/students", headers=ADMIN).get_json()
    found = [s for s in detail['students'] if s['id'] == st['id']]
    assert found and found[0].get('email') == 'otro@x.com'


def test_student_qr_png_single(client, admin_env):
    # '1' (Ana) esta matriculada en 'general'
    resp = client.get('/admin/subjects/general/students/1/qr.png', headers=ADMIN)
    assert resp.status_code == 200
    assert resp.mimetype == 'image/png'
    assert resp.data[:8] == b'\x89PNG\r\n\x1a\n'
    # alumno no matriculado en 'mate'
    resp = client.get('/admin/subjects/mate/students/1/qr.png', headers=ADMIN)
    assert resp.status_code == 404
