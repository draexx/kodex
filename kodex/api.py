"""Blueprint con todos los endpoints de la API de KODEX."""
import os
import time
import hmac

from flask import Blueprint, request, jsonify

from . import storage

bp = Blueprint('api', __name__)

MAX_ANSWER_LENGTH = 20000
MAX_ANSWERS_PER_SUBMIT = 100


# ---------------------------------------------------------------------------
# Autenticación
# ---------------------------------------------------------------------------

def _admin_token_ok():
    admin = os.environ.get('ADMIN_TOKEN')
    if not admin:
        return False
    return hmac.compare_digest(
        request.headers.get('X-Admin-Token', ''), admin
    )


def _student_from_request():
    """Estudiante autenticado via header X-Auth-Token, o None."""
    token = request.headers.get('X-Auth-Token', '')
    return storage.find_student_by_token(token)


def _require_student():
    """Solo estudiantes (no admin). Para enviar respuestas."""
    student = _student_from_request()
    if student:
        return student, None
    return None, (jsonify({'error': 'No autenticado'}), 401)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@bp.route('/auth', methods=['POST'])
def auth_login():
    """Intercambia un token de estudiante por su identidad."""
    data = request.get_json(silent=True) or {}
    token = data.get('token', '')
    student = storage.find_student_by_token(token)
    if not student:
        return jsonify({'error': 'Token inválido'}), 401
    return jsonify({'student_id': student['id'], 'name': student['name']})


@bp.route('/students', methods=['GET'])
def get_students():
    """Lista de estudiantes. Admin-only si ADMIN_TOKEN esta configurado."""
    if os.environ.get('ADMIN_TOKEN'):
        if not _admin_token_ok():
            return jsonify({'error': 'Se requiere token de administrador'}), 403
    elif not _student_from_request():
        return jsonify({'error': 'No autenticado'}), 401
    return jsonify(storage.list_students())


@bp.route('/submit', methods=['POST'])
def submit_answers():
    """Envía respuestas en lote. Body: {answers: {qid: texto}} + X-Auth-Token"""
    student, err = _require_student()
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Body JSON inválido o ausente'}), 400

    answers = data.get('answers')
    if not isinstance(answers, dict) or not answers:
        return jsonify({'error': 'answers es requerido y debe ser un objeto no vacío'}), 400
    if len(answers) > MAX_ANSWERS_PER_SUBMIT:
        return jsonify({'error': f'Máximo {MAX_ANSWERS_PER_SUBMIT} respuestas por envío'}), 400

    valid_ids = storage.valid_question_ids()
    clean = {}
    for question_id, answer in answers.items():
        qid = str(question_id)
        if qid not in valid_ids:
            return jsonify({'error': f'Pregunta inexistente: {qid}'}), 400
        if not isinstance(answer, str):
            return jsonify({'error': f'La respuesta de {qid} debe ser texto'}), 400
        if len(answer) > MAX_ANSWER_LENGTH:
            return jsonify({'error': f'La respuesta de {qid} excede {MAX_ANSWER_LENGTH} caracteres'}), 400
        clean[qid] = answer

    storage.save_answers(student['id'], clean, time.time())
    return jsonify({
        'status': 'success',
        'message': f'{len(clean)} respuestas guardadas correctamente'
    })


def _grade_entry(question, entry):
    """Califica una entrada de respuesta. Devuelve (score, graded)."""
    if question['type'] == 'text' and question.get('answer_key'):
        answer = (entry.get('answer') or '').lower()
        keywords = question['answer_key']
        found = sum(1 for k in keywords if str(k).lower() in answer)
        return round((found / len(keywords)) * question['points'], 2), True
    return entry.get('score', 0), bool(entry.get('graded'))


@bp.route('/grade/<student_id>', methods=['GET'])
def grade_student(student_id):
    """Calificación de un estudiante. El propio alumno o un admin."""
    student = storage.get_student(student_id)
    if not student:
        return jsonify({'error': 'Estudiante no encontrado'}), 404

    if not _admin_token_ok():
        token = request.headers.get('X-Auth-Token', '')
        if not hmac.compare_digest(token, student['token']):
            return jsonify({'error': 'No autorizado para ver esta calificación'}), 403

    answers = storage.get_answers(student_id)
    if not answers:
        return jsonify({'error': 'El estudiante no tiene respuestas'}), 404

    questions_db = storage.list_questions()
    total_score = 0.0
    max_score = 0.0
    grades_to_save = {}

    for section_questions in questions_db.values():
        for question in section_questions:
            qid = str(question['id'])
            max_score += question['points']
            if qid not in answers:
                continue
            entry = answers[qid]
            score, graded = _grade_entry(question, entry)
            if graded and question['type'] == 'text':
                entry['score'] = score
                entry['graded'] = True
                total_score += score
                grades_to_save[qid] = {'score': score, 'graded': True}
            else:
                grades_to_save[qid] = {'score': entry.get('score', 0), 'graded': False}

    if grades_to_save:
        storage.save_grades(student_id, grades_to_save)

    graded_count = sum(1 for g in grades_to_save.values() if g['graded'])
    return jsonify({
        'student_id': student_id,
        'answers': answers,
        'total_score': round(total_score, 2),
        'max_score': round(max_score, 2),
        'percentage': round((total_score / max_score) * 100, 2) if max_score else 0.0,
        'graded_questions': graded_count,
        'pending_questions': len(grades_to_save) - graded_count,
    })


def _public_question(q, include_keys=False):
    out = {
        'id': q['id'],
        'question': q['question'],
        'points': q['points'],
        'type': q['type'],
    }
    if include_keys:
        out['answer_key'] = q.get('answer_key')
        out['test_cases'] = q.get('test_cases')
    return out


@bp.route('/questions', methods=['GET'])
def get_questions():
    """Preguntas del examen. Requiere autenticación (alumno o admin)."""
    is_admin = _admin_token_ok()
    student = None if is_admin else _student_from_request()
    if not is_admin and not student:
        return jsonify({'error': 'No autenticado'}), 401

    questions_db = storage.list_questions()
    return jsonify({
        section: [_public_question(q, include_keys=is_admin) for q in questions]
        for section, questions in questions_db.items()
    })
