"""Blueprint con todos los endpoints de la API de KODEX (multi-examen)."""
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
# Resolución de examen
# ---------------------------------------------------------------------------

def _exam_hint():
    """exam_id pedido por query param o body JSON."""
    hint = request.args.get('exam')
    if hint:
        return hint
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data.get('exam')
    return None


def _resolve_exam_id(hint=None, admin=False):
    """Devuelve (exam_id, error_response).

    - Admin: cualquier examen existente; default = activo o el mas reciente.
    - Alumno: solo examenes actualmente activos.
    """
    exams = storage.list_exams()
    if not exams:
        return None, (jsonify({'error': 'No hay examenes configurados'}), 404)

    if admin:
        if hint and hint in exams:
            return hint, None
        active = storage.active_exam()
        if active:
            return active['id'], None
        # fallback: examen mas reciente
        return max(exams, key=lambda e: exams[e].get('created_at') or 0), None

    # alumno: solo activos
    if hint:
        if hint in exams and storage.exam_is_active(hint):
            return hint, None
        return None, (jsonify({'error': 'Examen no disponible'}), 403)
    active = storage.active_exam()
    if active:
        return active['id'], None
    return None, (jsonify({'error': 'No hay examen activo en este momento'}), 403)


# ---------------------------------------------------------------------------
# Calificación
# ---------------------------------------------------------------------------

def _grade_entry(question, entry):
    """Devuelve (score, graded) para una respuesta."""
    if question['type'] == 'text' and question.get('answer_key'):
        answer = (entry.get('answer') or '').lower()
        keywords = question['answer_key']
        found = sum(1 for k in keywords if str(k).lower() in answer)
        return round((found / len(keywords)) * question['points'], 2), True
    return entry.get('score', 0), bool(entry.get('graded'))


def _compute_grades(student_id, exam_id):
    """Calcula y persiste calificaciones automaticas de texto.

    Preserva calificaciones manuales (codigo u otros tipos).
    Devuelve (answers, total, max_score, graded, pending).
    """
    answers = storage.get_answers(student_id, exam_id)
    questions_db = storage.list_questions(exam_id)
    total = 0.0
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
                total += score
                grades_to_save[qid] = {'score': score, 'graded': True}
            else:
                manual_score = entry.get('score', 0)
                if entry.get('graded'):
                    total += manual_score
                grades_to_save[qid] = {
                    'score': manual_score,
                    'graded': bool(entry.get('graded')),
                }

    if grades_to_save:
        storage.save_grades(student_id, exam_id, grades_to_save)

    graded_count = sum(1 for g in grades_to_save.values() if g['graded'])
    return answers, total, max_score, graded_count, len(grades_to_save) - graded_count


def _question_map(exam_id):
    qmap = {}
    max_score = 0.0
    for qs in storage.list_questions(exam_id).values():
        for q in qs:
            qmap[str(q['id'])] = q
            max_score += q['points']
    return qmap, max_score


# ---------------------------------------------------------------------------
# Endpoints de examenes
# ---------------------------------------------------------------------------

@bp.route('/exams', methods=['GET'])
def list_exams_endpoint():
    """Lista de examenes con estado. Requiere auth (alumno o admin)."""
    is_admin = _admin_token_ok()
    if not is_admin and not _student_from_request():
        return jsonify({'error': 'No autenticado'}), 401
    now = time.time()
    out = []
    for eid, e in storage.list_exams().items():
        active = storage._exam_active(e, now)
        out.append({
            'id': eid, 'title': e.get('title'), 'description': e.get('description', ''),
            'status': e.get('status'), 'opens_at': e.get('opens_at'),
            'closes_at': e.get('closes_at'), 'active': active,
        })
    return jsonify({'exams': out})


@bp.route('/exam/active', methods=['GET'])
def active_exam_endpoint():
    """Examen activo actual (o 404)."""
    is_admin = _admin_token_ok()
    if not is_admin and not _student_from_request():
        return jsonify({'error': 'No autenticado'}), 401
    exam = storage.active_exam()
    if not exam:
        return jsonify({'error': 'No hay examen activo'}), 404
    return jsonify(exam)


# ---------------------------------------------------------------------------
# Endpoints de alumnos
# ---------------------------------------------------------------------------

@bp.route('/auth', methods=['POST'])
def auth_login():
    data = request.get_json(silent=True) or {}
    student = storage.find_student_by_token(data.get('token', ''))
    if not student:
        return jsonify({'error': 'Token inválido'}), 401
    return jsonify({'student_id': student['id'], 'name': student['name']})


@bp.route('/students', methods=['GET'])
def get_students():
    if os.environ.get('ADMIN_TOKEN'):
        if not _admin_token_ok():
            return jsonify({'error': 'Se requiere token de administrador'}), 403
    elif not _student_from_request():
        return jsonify({'error': 'No autenticado'}), 401
    return jsonify(storage.list_students())


@bp.route('/submit', methods=['POST'])
def submit_answers():
    student, err = _require_student()
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Body JSON inválido o ausente'}), 400

    exam_id, err = _resolve_exam_id(data.get('exam'), admin=False)
    if err:
        return err

    answers = data.get('answers')
    if not isinstance(answers, dict) or not answers:
        return jsonify({'error': 'answers es requerido y debe ser un objeto no vacío'}), 400
    if len(answers) > MAX_ANSWERS_PER_SUBMIT:
        return jsonify({'error': f'Máximo {MAX_ANSWERS_PER_SUBMIT} respuestas por envío'}), 400

    valid_ids = storage.valid_question_ids(exam_id)
    clean = {}
    for question_id, answer in answers.items():
        qid = str(question_id)
        if qid not in valid_ids:
            return jsonify({'error': f'Pregunta inexistente en este examen: {qid}'}), 400
        if not isinstance(answer, str):
            return jsonify({'error': f'La respuesta de {qid} debe ser texto'}), 400
        if len(answer) > MAX_ANSWER_LENGTH:
            return jsonify({'error': f'La respuesta de {qid} excede {MAX_ANSWER_LENGTH} caracteres'}), 400
        clean[qid] = answer

    storage.save_answers(student['id'], exam_id, clean, time.time())
    return jsonify({
        'status': 'success',
        'exam_id': exam_id,
        'message': f'{len(clean)} respuestas guardadas correctamente'
    })


@bp.route('/grade/<student_id>', methods=['GET'])
def grade_student(student_id):
    student = storage.get_student(student_id)
    if not student:
        return jsonify({'error': 'Estudiante no encontrado'}), 404

    is_admin = _admin_token_ok()
    if not is_admin:
        token = request.headers.get('X-Auth-Token', '')
        if not hmac.compare_digest(token, student['token']):
            return jsonify({'error': 'No autorizado para ver esta calificación'}), 403

    exam_id, err = _resolve_exam_id(_exam_hint(), admin=is_admin)
    if err:
        return err

    if not storage.get_answers(student_id, exam_id):
        return jsonify({'error': 'El estudiante no tiene respuestas en este examen'}), 404

    answers, total, max_score, graded_count, pending = _compute_grades(student_id, exam_id)
    return jsonify({
        'student_id': student_id,
        'exam_id': exam_id,
        'answers': answers,
        'total_score': round(total, 2),
        'max_score': round(max_score, 2),
        'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        'graded_questions': graded_count,
        'pending_questions': pending,
    })


def _public_question(q, include_keys=False):
    out = {
        'id': q['id'], 'exam_id': q.get('exam_id'),
        'question': q['question'], 'points': q['points'], 'type': q['type'],
    }
    if include_keys:
        out['answer_key'] = q.get('answer_key')
        out['test_cases'] = q.get('test_cases')
    return out


@bp.route('/questions', methods=['GET'])
def get_questions():
    """Preguntas del examen activo (o ?exam=<id> para admin)."""
    is_admin = _admin_token_ok()
    if not is_admin and not _student_from_request():
        return jsonify({'error': 'No autenticado'}), 401

    exam_id, err = _resolve_exam_id(_exam_hint(), admin=is_admin)
    if err:
        return err

    questions_db = storage.list_questions(exam_id)
    return jsonify({
        'exam_id': exam_id,
        'questions': {
            section: [_public_question(q, include_keys=is_admin) for q in questions]
            for section, questions in questions_db.items()
        }
    })


# ---------------------------------------------------------------------------
# Endpoints de administrador
# ---------------------------------------------------------------------------

@bp.route('/admin/exams', methods=['GET'])
def admin_list_exams():
    err = _require_admin()
    if err:
        return err
    now = time.time()
    out = []
    for eid, e in storage.list_exams().items():
        out.append({'id': eid, **e, 'active': storage._exam_active(e, now)})
    out.sort(key=lambda e: e.get('created_at') or 0)
    return jsonify({'exams': out})


@bp.route('/admin/exams', methods=['POST'])
def admin_create_exam():
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        exam = storage.create_exam(
            data.get('title', ''),
            description=data.get('description', ''),
            opens_at=data.get('opens_at'),
            closes_at=data.get('closes_at'),
        )
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(exam), 201


@bp.route('/admin/exams/<exam_id>', methods=['POST'])
def admin_update_exam(exam_id):
    """Actualiza status/ventana/titulo. Body: {status?, opens_at?, closes_at?, title?, description?}"""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        exam = storage.update_exam(exam_id, data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if not exam:
        return jsonify({'error': 'Examen no encontrado'}), 404
    return jsonify(exam)


@bp.route('/admin/exams/<exam_id>/questions', methods=['GET'])
def admin_exam_questions(exam_id):
    err = _require_admin()
    if err:
        return err
    if storage.get_exam(exam_id) is None:
        return jsonify({'error': 'Examen no encontrado'}), 404
    questions_db = storage.list_questions(exam_id)
    flat = [q for qs in questions_db.values() for q in qs]
    flat.sort(key=lambda q: (q.get('section', ''), q.get('position', 0)))
    return jsonify({'exam_id': exam_id, 'questions': flat})


@bp.route('/admin/exams/<exam_id>/questions', methods=['POST'])
def admin_create_question(exam_id):
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        q = storage.create_question(
            exam_id,
            section=data.get('section', 'general'),
            question=data.get('question', ''),
            points=data.get('points', 0),
            qtype=data.get('type', 'text'),
            answer_key=data.get('answer_key'),
            test_cases=data.get('test_cases'),
            qid=data.get('id'),
        )
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(q), 201


@bp.route('/admin/questions/<question_id>', methods=['DELETE'])
def admin_delete_question(question_id):
    err = _require_admin()
    if err:
        return err
    if not storage.delete_question(question_id):
        return jsonify({'error': 'Pregunta no encontrada'}), 404
    return jsonify({'status': 'success', 'message': 'Pregunta eliminada'})


@bp.route('/admin/overview', methods=['GET'])
def admin_overview():
    """Resumen de todos los estudiantes en un examen."""
    err = _require_admin()
    if err:
        return err

    exams = storage.list_exams()
    if not exams:
        return jsonify({'error': 'No hay examenes configurados'}), 404
    hint = _exam_hint()
    if hint and hint in exams:
        exam_id = hint
    else:
        active = storage.active_exam()
        exam_id = active['id'] if active else max(
            exams, key=lambda e: exams[e].get('created_at') or 0)

    _, max_score = _question_map(exam_id)
    students = []
    roster = storage.list_students_full()

    def _sort_key(item):
        sid = item[0]
        return int(sid) if str(sid).isdigit() else 0

    for sid, info in sorted(roster.items(), key=_sort_key):
        answers = storage.get_answers(sid, exam_id)
        if answers:
            answers, total, _, graded_n, pending = _compute_grades(sid, exam_id)
        else:
            total, graded_n, pending = 0.0, 0, 0
        students.append({
            'id': sid, 'name': info['name'], 'token': info['token'],
            'answered': len(answers), 'graded': graded_n, 'pending': pending,
            'total_score': round(total, 2), 'max_score': round(max_score, 2),
            'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        })

    return jsonify({'exam_id': exam_id, 'students': students,
                    'max_score': round(max_score, 2)})


@bp.route('/admin/students', methods=['POST'])
def admin_create_student():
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
    err = _require_admin()
    if err:
        return err
    info = storage.get_student(student_id)
    if not info:
        return jsonify({'error': 'Estudiante no encontrado'}), 404

    exams = storage.list_exams()
    hint = _exam_hint()
    if hint and hint in exams:
        exam_id = hint
    else:
        active = storage.active_exam()
        exam_id = active['id'] if active else max(
            exams, key=lambda e: exams[e].get('created_at') or 0)

    qmap, max_score = _question_map(exam_id)
    raw_answers = storage.get_answers(student_id, exam_id)
    if raw_answers:
        answers, total, _, graded_n, pending = _compute_grades(student_id, exam_id)
    else:
        answers, total, graded_n, pending = {}, 0.0, 0, 0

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
            'submitted_at': entry.get('submitted_at') or entry.get('timestamp'),
        })
    detail.sort(key=lambda d: str(d['question_id']))

    return jsonify({
        'id': student_id, 'name': info['name'], 'token': info['token'],
        'exam_id': exam_id, 'answers': detail,
        'total_score': round(total, 2), 'max_score': round(max_score, 2),
        'percentage': round((total / max_score) * 100, 2) if max_score else 0.0,
        'graded': graded_n, 'pending': pending,
    })


@bp.route('/admin/grade', methods=['POST'])
def admin_manual_grade():
    """Calificación manual. Body: {student_id, question_id, score, exam?}"""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    student_id = str(data.get('student_id', ''))
    qid = str(data.get('question_id', ''))
    score = data.get('score')

    exams = storage.list_exams()
    if data.get('exam') and data['exam'] in exams:
        exam_id = data['exam']
    else:
        active = storage.active_exam()
        exam_id = active['id'] if active else max(
            exams, key=lambda e: exams[e].get('created_at') or 0)

    if storage.get_student(student_id) is None:
        return jsonify({'error': 'Estudiante no encontrado'}), 404
    q = storage.get_question(qid)
    if not q or q.get('exam_id') != exam_id:
        return jsonify({'error': f'Pregunta inexistente en este examen: {qid}'}), 400
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return jsonify({'error': 'score debe ser un número'}), 400
    if score < 0 or score > q['points']:
        return jsonify({'error': f'score debe estar entre 0 y {q["points"]}'}), 400
    if qid not in storage.get_answers(student_id, exam_id):
        return jsonify({'error': 'El estudiante no tiene respuesta para esa pregunta'}), 404

    storage.save_grades(student_id, exam_id,
                        {qid: {'score': float(score), 'graded': True}},
                        graded_by='admin')
    return jsonify({'status': 'success', 'message': 'Calificación guardada'})
