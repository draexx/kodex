import json

import pytest

from kodex import storage
from app import app


SAMPLE_QUESTIONS = {
    'theoretical': [
        {
            'id': 't1',
            'question': '¿Qué es un TAD?',
            'points': 10,
            'type': 'text',
            'answer_key': ['tipo abstracto', 'datos'],
        }
    ],
    'programming': [
        {
            'id': 'p1',
            'question': 'Implementa un deque',
            'points': 20,
            'type': 'code',
            'test_cases': [{'operations': ['push(1)'], 'expected': {}}],
        }
    ],
}

SAMPLE_ROSTER = {
    '1': {'name': 'Ana Prueba', 'token': 'tok-ana'},
    '2': {'name': 'Beto Prueba', 'token': 'tok-beto'},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Storage JSON aislado por prueba, forzando backend json."""
    q_file = tmp_path / 'questions.json'
    a_file = tmp_path / 'answers.json'
    r_file = tmp_path / 'students.json'
    q_file.write_text(json.dumps(SAMPLE_QUESTIONS), encoding='utf-8')
    r_file.write_text(json.dumps(SAMPLE_ROSTER), encoding='utf-8')

    monkeypatch.setattr(storage, 'QUESTIONS_FILE', str(q_file))
    monkeypatch.setattr(storage, 'ANSWERS_FILE', str(a_file))
    monkeypatch.setattr(storage, 'ROSTER_FILE', str(r_file))
    monkeypatch.setattr(storage, 'ROSTER_JSON', None)
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.delenv('STORAGE_BACKEND', raising=False)
    monkeypatch.delenv('ADMIN_TOKEN', raising=False)

    app.config['TESTING'] = True
    return {'questions_file': q_file, 'answers_file': a_file, 'roster_file': r_file}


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
    data = response.get_json()
    assert data == {'student_id': '1', 'name': 'Ana Prueba'}


def test_auth_invalid_token(client):
    response = client.post('/auth', json={'token': 'no-existe'})
    assert response.status_code == 401


def test_auth_missing_body(client):
    assert client.post('/auth', data='x', content_type='text/plain').status_code == 401


# --- GET /students ---

def test_get_students_requires_auth(client):
    assert client.get('/students').status_code == 401
    assert client.get('/students', headers=auth('bad')).status_code == 401
    assert client.get('/students', headers=auth('tok-ana')).status_code == 200
    data = client.get('/students', headers=auth('tok-ana')).get_json()
    assert data == {'1': 'Ana Prueba', '2': 'Beto Prueba'}


def test_get_students_requires_admin_when_configured(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    assert client.get('/students').status_code == 403
    # ni siquiera un token de alumno válido
    assert client.get('/students', headers=auth('tok-ana')).status_code == 403
    assert client.get(
        '/students', headers={'X-Admin-Token': 'admin-secret'}
    ).status_code == 200


# --- GET /questions ---

def test_questions_requires_auth(client):
    assert client.get('/questions').status_code == 401
    assert client.get('/questions', headers=auth('bad')).status_code == 401


def test_questions_student_gets_no_answer_keys(client):
    response = client.get('/questions', headers=auth('tok-ana'))
    assert response.status_code == 200
    data = response.get_json()
    assert set(data.keys()) == {'theoretical', 'programming'}
    for qs in data.values():
        for q in qs:
            assert 'answer_key' not in q
            assert 'test_cases' not in q
            assert set(q.keys()) == {'id', 'question', 'points', 'type'}


def test_questions_admin_gets_answer_keys(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    response = client.get('/questions', headers={'X-Admin-Token': 'admin-secret'})
    data = response.get_json()
    assert data['theoretical'][0]['answer_key'] == ['tipo abstracto', 'datos']


# --- POST /submit ---

def test_submit_valid(client):
    response = client.post('/submit', json={
        'answers': {'t1': 'Un TAD es un tipo abstracto de datos'}
    }, headers=auth('tok-ana'))
    assert response.status_code == 200
    assert '1 respuestas' in response.get_json()['message']

    saved = storage.get_answers('1')
    assert saved['t1']['answer'] == 'Un TAD es un tipo abstracto de datos'
    assert saved['t1']['graded'] is False


def test_submit_persists_to_disk(client, env):
    client.post('/submit', json={'answers': {'t1': 'hola'}}, headers=auth('tok-ana'))
    with open(env['answers_file'], encoding='utf-8') as f:
        on_disk = json.load(f)
    assert on_disk['1']['t1']['answer'] == 'hola'


def test_submit_requires_auth(client):
    assert client.post('/submit', json={'answers': {'t1': 'x'}}).status_code == 401
    assert client.post(
        '/submit', json={'answers': {'t1': 'x'}}, headers=auth('bad')
    ).status_code == 401


def test_submit_validates_payload(client):
    h = auth('tok-ana')
    assert client.post('/submit', data='x', content_type='text/plain', headers=h).status_code == 400
    assert client.post('/submit', json={}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {}}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {'nope': 'x'}}, headers=h).status_code == 400
    assert client.post('/submit', json={'answers': {'t1': 123}}, headers=h).status_code == 400
    assert client.post(
        '/submit', json={'answers': {'t1': 'x' * 20001}}, headers=h
    ).status_code == 400


# --- GET /grade/<student_id> ---

def _submit(client, token, answers):
    return client.post('/submit', json={'answers': answers}, headers=auth(token))


def test_grade_requires_auth_and_ownership(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto y datos'})

    # Sin token
    assert client.get('/grade/1').status_code == 403
    # Token de otro estudiante
    assert client.get('/grade/1', headers=auth('tok-beto')).status_code == 403
    # Token propio
    assert client.get('/grade/1', headers=auth('tok-ana')).status_code == 200
    # Admin
    assert client.get('/grade/1', headers={'X-Admin-Token': 'x'}).status_code == 403  # admin no configurado


def test_grade_admin_when_configured(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'admin-secret')
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto y datos'})
    response = client.get('/grade/1', headers={'X-Admin-Token': 'admin-secret'})
    assert response.status_code == 200


def test_grade_no_answers(client):
    response = client.get('/grade/1', headers=auth('tok-ana'))
    assert response.status_code == 404


def test_grade_text_question_scored(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    # ambas keywords -> puntaje completo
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
    assert on_disk['1']['t1']['score'] == 10
    assert on_disk['1']['t1']['graded'] is True


def test_resubmit_resets_grading(client):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    client.get('/grade/1', headers=auth('tok-ana'))
    _submit(client, 'tok-ana', {'t1': 'otra respuesta'})
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['t1']['graded'] is True  # re-calificada
    assert data['answers']['t1']['score'] == 0      # sin keywords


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
    data = client.get('/admin/overview', headers=ADMIN).get_json()
    assert len(data['students']) == 2
    ana = next(s for s in data['students'] if s['id'] == '1')
    assert ana['name'] == 'Ana Prueba'
    assert ana['token'] == 'tok-ana'
    assert ana['total_score'] == 10
    assert data['max_score'] == 30


def test_admin_create_student(client, admin_env):
    response = client.post('/admin/students', json={'name': 'Carlos Nuevo'}, headers=ADMIN)
    assert response.status_code == 201
    student = response.get_json()
    assert student['name'] == 'Carlos Nuevo'
    assert student['id'] == '3'  # max(1,2)+1
    assert len(student['token']) == 16

    # el token generado permite login
    auth_resp = client.post('/auth', json={'token': student['token']})
    assert auth_resp.status_code == 200
    assert auth_resp.get_json()['name'] == 'Carlos Nuevo'


def test_admin_create_student_empty_name(client, admin_env):
    response = client.post('/admin/students', json={'name': '   '}, headers=ADMIN)
    assert response.status_code == 400


def test_admin_delete_student(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos'})
    response = client.delete('/admin/students/1', headers=ADMIN)
    assert response.status_code == 200
    assert client.get('/grade/1', headers=auth('tok-ana')).status_code == 404
    # ya no puede autenticarse
    assert client.post('/auth', json={'token': 'tok-ana'}).status_code == 401


def test_admin_delete_student_not_found(client, admin_env):
    assert client.delete('/admin/students/999', headers=ADMIN).status_code == 404


def test_admin_student_detail(client, admin_env):
    _submit(client, 'tok-ana', {'t1': 'tipo abstracto de datos', 'p1': 'class Deque: pass'})
    data = client.get('/admin/students/1', headers=ADMIN).get_json()
    assert data['name'] == 'Ana Prueba'
    assert data['total_score'] == 10
    assert data['pending'] == 1
    answers = {a['question_id']: a for a in data['answers']}
    assert answers['t1']['graded'] is True
    assert answers['p1']['graded'] is False


def test_admin_manual_grade(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'class MiDeque: pass'})
    response = client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 'p1', 'score': 18
    }, headers=ADMIN)
    assert response.status_code == 200

    detail = client.get('/admin/students/1', headers=ADMIN).get_json()
    assert detail['total_score'] == 18
    p1 = next(a for a in detail['answers'] if a['question_id'] == 'p1')
    assert p1['graded'] is True
    assert p1['score'] == 18


def test_admin_manual_grade_validations(client, admin_env):
    _submit(client, 'tok-ana', {'p1': 'codigo'})
    h = ADMIN
    # score > puntos (20)
    assert client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 'p1', 'score': 25
    }, headers=h).status_code == 400
    # score negativo
    assert client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 'p1', 'score': -1
    }, headers=h).status_code == 400
    # pregunta inexistente
    assert client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 'xx', 'score': 5
    }, headers=h).status_code == 400
    # estudiante sin respuesta a esa pregunta
    assert client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 't1', 'score': 5
    }, headers=h).status_code == 404
    # pregunta sin responder por el alumno
    _submit(client, 'tok-beto', {'t1': 'tipo abstracto de datos'})
    assert client.post('/admin/grade', json={
        'student_id': '2', 'question_id': 'p1', 'score': 5
    }, headers=h).status_code == 404


def test_manual_grade_survives_student_grade_view(client, admin_env):
    """La calificación manual del profesor no se pierde al ver /grade."""
    _submit(client, 'tok-ana', {'p1': 'codigo deque'})
    client.post('/admin/grade', json={
        'student_id': '1', 'question_id': 'p1', 'score': 15
    }, headers=ADMIN)
    # el alumno consulta su nota
    data = client.get('/grade/1', headers=auth('tok-ana')).get_json()
    assert data['answers']['p1']['score'] == 15
    assert data['answers']['p1']['graded'] is True
    assert data['total_score'] == 15
