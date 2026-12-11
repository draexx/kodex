import json

import pytest

from kodex import storage
from app import app


SAMPLE_EXAMS = {
    'general': {
        'title': 'Examen general', 'description': '',
        'opens_at': None, 'closes_at': None,
        'status': 'open', 'created_at': 1.0,
    },
    'borrador': {
        'title': 'Examen borrador', 'description': '',
        'opens_at': None, 'closes_at': None,
        'status': 'draft', 'created_at': 2.0,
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
}

SAMPLE_ROSTER = {
    '1': {'name': 'Ana Prueba', 'token': 'tok-ana'},
    '2': {'name': 'Beto Prueba', 'token': 'tok-beto'},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Storage JSON aislado por prueba (schema v2), backend json forzado."""
    exams_file = tmp_path / 'exams.json'
    q_file = tmp_path / 'questions.json'
    a_file = tmp_path / 'answers.json'
    r_file = tmp_path / 'students.json'
    legacy_file = tmp_path / 'no-existe-legacy.json'

    exams_file.write_text(json.dumps(SAMPLE_EXAMS), encoding='utf-8')
    q_file.write_text(json.dumps(SAMPLE_QUESTIONS), encoding='utf-8')
    a_file.write_text('{}', encoding='utf-8')
    r_file.write_text(json.dumps(SAMPLE_ROSTER), encoding='utf-8')

    monkeypatch.setattr(storage, 'EXAMS_FILE', str(exams_file))
    monkeypatch.setattr(storage, 'QUESTIONS_FILE', str(q_file))
    monkeypatch.setattr(storage, 'ANSWERS_FILE', str(a_file))
    monkeypatch.setattr(storage, 'ROSTER_FILE', str(r_file))
    monkeypatch.setattr(storage, 'ROSTER_JSON', None)
    monkeypatch.setattr(storage, 'LEGACY_QUESTIONS_FILE', str(legacy_file))
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.delenv('STORAGE_BACKEND', raising=False)
    monkeypatch.delenv('ADMIN_TOKEN', raising=False)

    app.config['TESTING'] = True
    return {'exams_file': exams_file, 'questions_file': q_file,
            'answers_file': a_file, 'roster_file': r_file}


@pytest.fixture
def client(env):
    with app.test_client() as c:
        yield c


def auth(token):
    return {'X-Auth-Token': token}


# --- POST /auth ---

def test_auth_valid_token(client):
    response = client.post('/auth', json={'token': 'tok-ana'})
    assert response.status_code == 200
    assert response.get_json() == {'student_id': '1', 'name': 'Ana Prueba'}


def test_auth_invalid_token(client):
    assert client.post('/auth', json={'token': 'no-existe'}).status_code == 401


# --- GET /exams y /exam/active ---

def test_list_exams(client):
    response = client.get('/exams', headers=auth('tok-ana'))
    assert response.status_code == 200
    exams = {e['id']: e for e in response.get_json()['exams']}
    assert exams['general']['active'] is True
    assert exams['borrador']['active'] is False


def test_active_exam(client):
    data = client.get('/exam/active', headers=auth('tok-ana')).get_json()
    assert data['id'] == 'general'
    assert data['title'] == 'Examen general'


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
    response = client.get('/questions', headers=auth('tok-ana'))
    assert response.status_code == 200
    data = response.get_json()
    assert data['exam_id'] == 'general'
    sections = data['questions']
    assert 'theoretical' in sections and 'programming' in sections
    # el borrador no aparece
    all_ids = [q['id'] for qs in sections.values() for q in qs]
    assert 't2' not in all_ids


def test_questions_no_answer_keys_for_student(client):
    data = client.get('/questions', headers=auth('tok-ana')).get_json()
    for qs in data['questions'].values():
        for q in qs:
            assert 'answer_key' not in q
            assert 'test_cases' not in q
            assert set(q.keys()) == {'id', 'exam_id', 'question', 'points', 'type'}


def test_questions_draft_exam_blocked_for_student(client):
    response = client.get('/questions?exam=borrador', headers=auth('tok-ana'))
    assert response.status_code == 403


def test_questions_admin_sees_keys_and_any_exam(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    h = {'X-Admin-Token': 'admin-secret'}
    data = client.get('/questions?exam=borrador', headers=h).get_json()
    q = data['questions']['theoretical'][0]
    assert q['answer_key'] == ['secreto']


# --- POST /submit ---

def _submit(client, token, answers, exam=None):
    body = {'answers': answers}
    if exam:
        body['exam'] = exam
    return client.post('/submit', json=body, headers=auth(token))


def test_submit_valid(client):
    response = _submit(client, 'tok-ana', {'t1': 'Un TAD es un tipo abstracto de datos'})
    assert response.status_code == 200
    data = response.get_json()
    assert data['exam_id'] == 'general'

    saved = storage.get_answers('1', 'general')
    assert saved['t1']['answer'] == 'Un TAD es un tipo abstracto de datos'
    assert saved['t1']['graded'] is False
    assert 'submitted_at' in saved['t1']


def test_submit_persists_to_disk(client, env):
    _submit(client, 'tok-ana', {'t1': 'hola'})
    with open(env['answers_file'], encoding='utf-8') as f:
        on_disk = json.load(f)
    assert on_disk['general']['1']['t1']['answer'] == 'hola'


def test_submit_requires_auth(client):
    assert client.post('/submit', json={'answers': {'t1': 'x'}}).status_code == 401


def test_submit_validates_payload(client):
    h = auth('tok-ana')
    assert client.post('/submit', data='x', content_type='text/plain', headers=h).status_code == 400
    assert client.post('/submit', json={}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {}}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {'nope': 'x'}}, headers=h).status_code == 400
    # pregunta de otro examen no es válida aquí
    assert client.post('/submit', json={'answers': {'t2': 'x'}}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {'t1': 123}}, headers=h).status_code == 400
    assert client.post(
        '/submit', json={'answers': {'t1': 'x' * 20001}}, headers=h
    ).status_code == 400


# --- GET /grade/<student_id> ---

def test_grade_requires_auth_and_ownership(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto y datos'})
    assert client.get('/grade/1').status_code == 403
    assert client.get('/grade/1', headers=auth('tok-beto')).status_code == 403
    assert client.get('/grade/1', headers=auth('tok-ana')).status_code == 200


def test_grade_no_answers(client):
    assert client.get('/grade/1', headers=auth('tok-ana')).status_code == 404


def test_grade_text_question_scored(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['exam_id'] == 'general'
    assert data['answers']['t1']['score'] == 10
    assert data['answers']['t1']['graded'] is True
    assert data['total_score'] == 10
    assert data['max_score'] == 30
    assert data['percentage'] == pytest.approx(33.33, abs=0.01)


def test_grade_partial_keywords(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['t1']['score'] == 5


def test_grade_code_question_pending(client):
    _submit(client, 'tok-ana', {'p1': 'class Deque: pass'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['p1']['graded'] is False
    assert data['answers']['p1']['score'] == 0
    assert data['pending_questions'] == 1


def test_grade_persists_scores(client, env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    client.get('/grade/1', headers=auth('tok-ana'))
    with open(env['answers_file'], encoding='utf-8') as f:
        on_disk = json.load(f)
    assert on_disk['general']['1']['t1']['score'] == 10
    assert on_disk['general']['1']['t1']['graded'] is True


def test_resubmit_resets_grading(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    client.get('/grade/1', headers=auth('tok-ana'))
    _submit(client, 'tok-ana', {'t1': 'otra respuesta'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['t1']['graded'] is True
    assert data['answers']['t1']['score'] == 0


# --- Panel de administrador ---

ADMIN = {'X-Admin-Token': 'admin-secret'}


@pytest.fixture
def admin_env(env, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    return env


def test_admin_requires_token(client, admin_env):
    assert client.get('/admin/overview').status_code == 403
    assert client.get('/admin/overview', headers={'X-Admin-Token': 'wrong'}).status_code == 403
    assert client.get('/admin/overview', headers=ADMIN).status_code == 200


def test_admin_overview(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    data = client.get('/admin/overview?exam=general', headers=ADMIN).get_json()
    assert len(data['students']) == 2
    ana = next(s for s in data['students'] if s['id'] == '1')
    assert ana['name'] == 'Ana Prueba'
    assert ana['token'] == 'tok-ana'
    assert ana['total_score'] == 10
    assert data['max_score'] == 30
    assert data['exam_id'] == 'general'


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
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    assert client.delete('/admin/students/1', headers=ADMIN).status_code == 200
    assert client.get('/grade/1', headers=auth('tok-ana')).status_code == 404
    assert client.post('/auth', json={'token': 'tok-ana'}).status_code == 401


def test_admin_student_detail(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos', 'p1': 'class Deque: pass'})
    data = client.get('/admin/students/1?exam=general', headers=ADMIN).get_json()
    assert data['name'] == 'Ana Prueba'
    assert data['total_score'] == 10
    assert data['pending'] == 1
    answers = {a['question_id']: a for a in data['answers']}
    assert answers['t1']['graded'] is True
    assert answers['p1']['graded'] is False


def test_admin_manual_grade(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'class MiDeque: pass'})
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
    _submit(client, 'tok-ana', {'p1': 'codigo'})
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
    _submit(client, 'tok-ana', {'p1': 'codigo deque'})
    client.post('/admin/grade', json={
        'exam': 'general', 'student_id': '1', 'question_id': 'p1', 'score': 15
    }, headers=ADMIN)
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['p1']['score'] == 15
    assert data['answers']['p1']['graded'] is True
    assert data['total_score'] == 15


# --- Gestión de exámenes (admin) ---

def test_admin_create_exam(client, admin_env):
    response = client.post('/admin/exams', json={'title': 'Segundo Parcial'}, headers=ADMIN)
    assert response.status_code == 201
    exam = response.get_json()
    assert exam['id'] == 'segundo-parcial'
    assert exam['status'] == 'draft'


def test_admin_update_exam_status(client, admin_env):
    exam = client.post('/admin/exams', json={'title': 'Tercer Examen'}, headers=ADMIN).get_json()
    # borrador: alumno no puede ver preguntas
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403
    # abrirlo
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    response = client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana'))
    assert response.status_code == 200
    # cerrarlo
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'closed'}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403


def test_admin_exam_window(client, admin_env):
    past = 1000.0
    future = 9999999999.0
    exam = client.post('/admin/exams', json={
        'title': 'Examen Ventana', 'opens_at': past, 'closes_at': future
    }, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 200
    # cerrar la ventana manualmente quedando status open pero closes_at pasado
    client.post(f"/admin/exams/{exam['id']}", json={'closes_at': past}, headers=ADMIN)
    assert client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).status_code == 403


def test_admin_create_question(client, admin_env):
    exam = client.post('/admin/exams', json={'title': 'Examen Preguntas'}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    response = client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': '¿Qué es una pila?',
        'points': 8, 'type': 'text', 'answer_key': ['pila', 'lifo']
    }, headers=ADMIN)
    assert response.status_code == 201
    q = response.get_json()
    assert q['exam_id'] == exam['id']
    # aparece en /questions del alumno
    data = client.get('/questions?exam=' + exam['id'], headers=auth('tok-ana')).get_json()
    assert any(qq['id'] == q['id'] for qq in data['questions']['theoretical'])


def test_admin_delete_question(client, admin_env):
    exam = client.post('/admin/exams', json={'title': 'Examen Borrar'}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam['id']}", json={'status': 'open'}, headers=ADMIN)
    q = client.post(f"/admin/exams/{exam['id']}/questions", json={
        'section': 'theoretical', 'question': 'P?', 'points': 5, 'type': 'text',
        'answer_key': ['x']
    }, headers=ADMIN).get_json()
    assert client.delete(f"/admin/questions/{q['id']}", headers=ADMIN).status_code == 200
    assert client.delete(f"/admin/questions/{q['id']}", headers=ADMIN).status_code == 404


def test_answers_isolated_per_exam(client, admin_env):
    """Respuestas de un examen no aparecen en otro."""
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    exam2 = client.post('/admin/exams', json={'title': 'Otro'}, headers=ADMIN).get_json()
    client.post(f"/admin/exams/{exam2['id']}", json={'status': 'open'}, headers=ADMIN)
    client.post(f"/admin/exams/{exam2['id']}/questions", json={
        'section': 'theoretical', 'question': 'P2', 'points': 5,
        'type': 'text', 'answer_key': ['x']
    }, headers=ADMIN)
    # el alumno responde en el segundo examen (queda activo? no: general sigue open)
    # forzar: general sigue siendo el activo; exam2 tambien open -> active_exam devuelve el primero
    # verificar que grade de general no incluye nada del otro
    data = client.get('/grade/1?exam=general', headers=auth('tok-ana')).get_json()
    assert data['exam_id'] == 'general'
    assert data['answers']['t1']['score'] == 10
