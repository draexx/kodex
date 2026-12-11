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
    student = _student_from_request()
    if student:
        return student, None
    return None, (jsonify({'error': 'No autenticado'}), 401)


def _require_admin():
    if _admin_token_ok():
        return None
    return jsonify({'error': 'Se requiere token de administrador'}), 403


# ---------------------------------------------------------------------------
# Calificación
# ---------------------------------------------------------------------------

def _grade_entry(question, entry):
    """Califica una entrada de respuesta. Devuelve (score, graded)."""
    if question['type'] == 'text' and question.get('answer_key'):
        answer = (entry.get('answer') or '').lower()
        keywords = question['answer_key']
        found = sum(1 for k in keywords if str(k).lower() in answer)
        return round((found / len(keywords)) * question['points'], 2), True
    return entry.get('score', 0), bool(entry.get('graded'))


def _compute_grades(student_id):
    """Calcula y persiste calificaciones automáticas de texto.

    Devuelve (answers, total_score, max_score, graded_count, pending_count).
    Preserva calificaciones manuales existentes (ej. preguntas de código).
    """
    answers = storage.get_answers(student_id)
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
                # Preserva score/graded manuales (código u otros tipos)
                manual_score = entry.get('score', 0)
                if entry.get('graded'):
                    total_score += manual_score
                grades_to_save[qid] = {
                    'score': manual_score,
                    'graded': bool(entry.get('graded')),
                }

    if grades_to_save:
        storage.save_grades(student_id, grades_to_save)

    graded_count = sum(1 for g in grades_to_save.values() if g['graded'])
    return answers, total_score, max_score, graded_count, len(grades_to_save) - graded_count


def _question_maps():
    """{qid: question} y max_score total."""
    qmap = {}
    max_score = 0.0
    for section_questions in storage.list_questions().values():
        for q in section_questions:
            qmap[str(q['id'])] = q
            max_score += q['points']
    return qmap, max_score


# ---------------------------------------------------------------------------
# Endpoints públicos (alumnos)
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

    answers, total, max_score, graded_count, pending = _compute_grades(student_id)
    return jsonify({
        'student_id': student_id,
        'answers': answers,
        'total_score': round(total, 2),
        'max_score': round(max_score, 2),
        'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        'graded_questions': graded_count,
        'pending_questions': pending,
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


# ---------------------------------------------------------------------------
# Endpoints de administrador (profesor)
# ---------------------------------------------------------------------------

@bp.route('/admin/overview', methods=['GET'])
def admin_overview():
    """Resumen de todos los estudiantes con calificaciones."""
    err = _require_admin()
    if err:
        return err

    _, max_score = _question_maps()
    students = []
    roster = storage.list_students_full()

    def _sort_key(item):
        sid = item[0]
        return int(sid) if str(sid).isdigit() else 0

    for sid, info in sorted(roster.items(), key=_sort_key):
        answers = storage.get_answers(sid)
        if answers:
            answers, total, _, graded_n, pending = _compute_grades(sid)
        else:
            total, graded_n, pending = 0.0, 0, 0
        students.append({
            'id': sid,
            'name': info['name'],
            'token': info['token'],
            'answered': len(answers),
            'graded': graded_n,
            'pending': pending,
            'total_score': round(total, 2),
            'max_score': round(max_score, 2),
            'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        })

    return jsonify({'students': students, 'max_score': round(max_score, 2)})


@bp.route('/admin/students', methods=['POST'])
def admin_create_student():
    """Crea un estudiante. Body: {name}. Devuelve el token generado."""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        student = storage.create_student(data.get('name', ''))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(student), 201


@bp.route('/admin/students/<student_id>', methods=['DELETE'])
def admin_delete_student(student_id):
    """Elimina un estudiante y sus respuestas."""
    err = _require_admin()
    if err:
        return err
    try:
        deleted = storage.delete_student(student_id)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if not deleted:
        return jsonify({'error': 'Estudiante no encontrado'}), 404
    return jsonify({'status': 'success', 'message': 'Estudiante eliminado'})


@bp.route('/admin/students/<student_id>', methods=['GET'])
def admin_student_detail(student_id):
    """Detalle de un estudiante: respuestas con texto de pregunta y puntos."""
    err = _require_admin()
    if err:
        return err
    info = storage.get_student(student_id)
    if not info:
        return jsonify({'error': 'Estudiante no encontrado'}), 404

    qmap, max_score = _question_maps()
    answers, total, _, graded_n, pending = (
        _compute_grades(student_id) if storage.get_answers(student_id)
        else ({}, 0.0, max_score, 0, 0)
    )

    detail = []
    for qid, entry in answers.items():
        q = qmap.get(qid, {})
        detail.append({
            'question_id': qid,
            'question': q.get('question', qid),
            'points': q.get('points', 0),
            'type': q.get('type', ''),
            'answer': entry.get('answer', ''),
            'score': entry.get('score', 0),
            'graded': bool(entry.get('graded')),
            'timestamp': entry.get('timestamp'),
        })
    detail.sort(key=lambda d: str(d['question_id']))

    return jsonify({
        'id': student_id,
        'name': info['name'],
        'token': info['token'],
        'answers': detail,
        'total_score': round(total, 2),
        'max_score': round(max_score, 2),
        'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        'graded': graded_n,
        'pending': pending,
    })


@bp.route('/admin/grade', methods=['POST'])
def admin_manual_grade():
    """Calificación manual. Body: {student_id, question_id, score}"""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    student_id = str(data.get('student_id', ''))
    qid = str(data.get('question_id', ''))
    score = data.get('score')

    if storage.get_student(student_id) is None:
        return jsonify({'error': 'Estudiante no encontrado'}), 404
    qmap, _ = _question_maps()
    if qid not in qmap:
        return jsonify({'error': f'Pregunta inexistente: {qid}'}), 400
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return jsonify({'error': 'score debe ser un número'}), 400
    max_pts = qmap[qid]['points']
    if score < 0 or score > max_pts:
        return jsonify({'error': f'score debe estar entre 0 y {max_pts}'}), 400
    if qid not in storage.get_answers(student_id):
        return jsonify({'error': 'El estudiante no tiene respuesta para esa pregunta'}), 404

    storage.save_grades(student_id, {qid: {'score': float(score), 'graded': True}})
    return jsonify({'status': 'success', 'message': 'Calificación guardada'})
