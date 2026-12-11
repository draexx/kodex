"""Blueprint con todos los endpoints de la API de KODEX (schema v3).

Jerarquia: materias -> examenes -> preguntas.
Auth:
- Alumno:   X-Auth-Token (token de students)
- Docente:  X-Admin-Token (token de teachers o ADMIN_TOKEN env = superadmin)
"""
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
    """Superadmin: ADMIN_TOKEN de entorno."""
    admin = os.environ.get('ADMIN_TOKEN')
    if not admin:
        return False
    return hmac.compare_digest(
        request.headers.get('X-Admin-Token', ''), admin
    )


def _staff_context():
    """Contexto de staff: {'admin': bool, 'teacher_id': str|None} o None.

    Acepta el ADMIN_TOKEN de entorno (superadmin, ve todo) o el token de un
    docente registrado (solo ve sus materias).
    """
    token = request.headers.get('X-Admin-Token', '')
    if not token:
        return None
    if _admin_token_ok():
        return {'admin': True, 'teacher_id': None}
    teacher = storage.find_teacher_by_token(token)
    if teacher:
        return {'admin': False, 'teacher_id': teacher['id'],
                'name': teacher['name']}
    return None


def _require_staff():
    ctx = _staff_context()
    if ctx:
        return ctx, None
    return None, (jsonify({'error': 'Se requiere token de administrador o docente'}), 403)


def _require_superadmin():
    """Solo el ADMIN_TOKEN de entorno (gestionar docentes, borrados)."""
    if _admin_token_ok():
        return None
    return jsonify({'error': 'Se requiere token de administrador'}), 403


def _student_from_request():
    token = request.headers.get('X-Auth-Token', '')
    return storage.find_student_by_token(token)


def _require_student():
    student = _student_from_request()
    if student:
        return student, None
    return None, (jsonify({'error': 'No autenticado'}), 401)


def _subject_visible(ctx, subject_id):
    """True si el staff puede gestionar esta materia."""
    if ctx['admin']:
        return True
    sub = storage.get_subject(subject_id)
    return bool(sub and sub.get('teacher_id') == ctx['teacher_id'])


def _exam_visible(ctx, exam_id):
    exam = storage.get_exam(exam_id)
    if not exam:
        return None
    if ctx['admin'] or _subject_visible(ctx, exam.get('subject_id')):
        return exam
    return None


def _enrolled(student_id, subject_id):
    return subject_id in storage.student_subject_ids(student_id)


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


def _subject_hint():
    hint = request.args.get('subject')
    if hint:
        return hint
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data.get('subject')
    return None


def _resolve_exam_for_student(student, hint=None):
    """(exam_id, error). Solo examenes activos de materias matriculadas."""
    enrolled = set(storage.student_subject_ids(student['id']))
    exams = storage.list_exams()
    visible = {
        eid: e for eid, e in exams.items()
        if e.get('subject_id') in enrolled
    }
    if not visible:
        return None, (jsonify({'error': 'No estás matriculado en ninguna materia'}), 403)

    if hint:
        if hint in visible and storage._exam_active(visible[hint]):
            return hint, None
        return None, (jsonify({'error': 'Examen no disponible'}), 403)

    actives = [eid for eid, e in visible.items() if storage._exam_active(e)]
    if len(actives) == 1:
        return actives[0], None
    if not actives:
        return None, (jsonify({'error': 'No hay examen activo en este momento'}), 403)
    return None, (jsonify({
        'error': 'Hay varios exámenes activos; especifica materia o examen',
        'exams': actives,
    }), 409)


def _resolve_exam_for_staff(ctx, hint=None):
    """(exam_id, error). Cualquier examen visible para el staff."""
    exams = storage.list_exams()
    visible = {eid: e for eid, e in exams.items()
               if ctx['admin'] or _subject_visible(ctx, e.get('subject_id'))}
    if not visible:
        return None, (jsonify({'error': 'No hay exámenes configurados'}), 404)

    if hint and hint in exams:
        if hint not in visible:
            return None, (jsonify({'error': 'Examen fuera de tu alcance'}), 403)
        return hint, None
    if hint:
        return None, (jsonify({'error': 'Examen no encontrado'}), 404)

    active = [eid for eid, e in visible.items() if storage._exam_active(e)]
    if active:
        return active[0], None
    # fallback: el mas reciente visible
    return max(visible, key=lambda e: visible[e].get('created_at') or 0), None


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
# Endpoints públicos (alumno)
# ---------------------------------------------------------------------------

@bp.route('/auth', methods=['POST'])
def auth_login():
    data = request.get_json(silent=True) or {}
    student = storage.find_student_by_token(data.get('token', ''))
    if not student:
        return jsonify({'error': 'Token inválido'}), 401
    return jsonify({'student_id': student['id'], 'name': student['name']})


@bp.route('/subjects', methods=['GET'])
def list_subjects_endpoint():
    """Materias con sus examenes.

    Alumno: solo las matriculadas. Staff: las de su alcance.
    """
    ctx = _staff_context()
    student = _student_from_request()
    if not ctx and not student:
        return jsonify({'error': 'No autenticado'}), 401

    exams = storage.list_exams()
    now = time.time()
    out = []
    for sid, sub in storage.list_subjects().items():
        if student and not ctx:
            if sid not in storage.student_subject_ids(student['id']):
                continue
        elif ctx and not ctx['admin']:
            if sub.get('teacher_id') != ctx['teacher_id']:
                continue

        subject_exams = []
        for eid, e in exams.items():
            if e.get('subject_id') != sid:
                continue
            subject_exams.append({
                'id': eid, 'title': e.get('title'),
                'description': e.get('description', ''),
                'status': e.get('status'),
                'opens_at': e.get('opens_at'), 'closes_at': e.get('closes_at'),
                'active': storage._exam_active(e, now),
            })
        subject_exams.sort(key=lambda e: e.get('title') or '')
        out.append({
            'id': sid, 'name': sub.get('name'),
            'description': sub.get('description', ''),
            'teacher_id': sub.get('teacher_id'),
            'exams': subject_exams,
        })
    out.sort(key=lambda s: s.get('name') or '')
    return jsonify({'subjects': out})


@bp.route('/exams', methods=['GET'])
def list_exams_endpoint():
    """Exámenes de una materia (?subject=) o todos los visibles."""
    ctx = _staff_context()
    student = _student_from_request()
    if not ctx and not student:
        return jsonify({'error': 'No autenticado'}), 401

    subject_id = _subject_hint()
    if subject_id and storage.get_subject(subject_id) is None:
        return jsonify({'error': 'Materia no encontrada'}), 404

    exams = storage.list_exams(subject_id)
    now = time.time()
    out = []
    for eid, e in exams.items():
        if student and not ctx:
            if e.get('subject_id') not in storage.student_subject_ids(student['id']):
                continue
            if not storage._exam_active(e, now):
                continue
        elif ctx and not ctx['admin']:
            if not _subject_visible(ctx, e.get('subject_id')):
                continue
        out.append({
            'id': eid, 'subject_id': e.get('subject_id'),
            'title': e.get('title'), 'description': e.get('description', ''),
            'status': e.get('status'), 'opens_at': e.get('opens_at'),
            'closes_at': e.get('closes_at'), 'active': storage._exam_active(e, now),
        })
    return jsonify({'exams': out})


@bp.route('/exam/active', methods=['GET'])
def active_exam_endpoint():
    """Examen activo actual. ?subject= filtra por materia."""
    ctx = _staff_context()
    student = _student_from_request()
    if not ctx and not student:
        return jsonify({'error': 'No autenticado'}), 401

    subject_id = _subject_hint()
    if subject_id:
        sub = storage.get_subject(subject_id)
        if not sub:
            return jsonify({'error': 'Materia no encontrada'}), 404
        if student and not ctx and subject_id not in storage.student_subject_ids(student['id']):
            return jsonify({'error': 'No estás matriculado en esta materia'}), 403
        if ctx and not ctx['admin'] and sub.get('teacher_id') != ctx['teacher_id']:
            return jsonify({'error': 'Materia fuera de tu alcance'}), 403
        exam = storage.active_exam(subject_id)
    elif student and not ctx:
        enrolled = storage.student_subject_ids(student['id'])
        exam = None
        for sid in enrolled:
            exam = storage.active_exam(sid)
            if exam:
                break
    elif ctx:
        exam = None
        for eid, e in storage.list_exams().items():
            if (ctx['admin'] or _subject_visible(ctx, e.get('subject_id'))) \
                    and storage._exam_active(e):
                exam = {'id': eid, **e}
                break
    else:
        exam = None

    if not exam:
        return jsonify({'error': 'No hay examen activo'}), 404
    return jsonify(exam)


@bp.route('/questions', methods=['GET'])
def get_questions():
    """Preguntas de un examen. Alumno: ?exam= o resolución automática."""
    ctx = _staff_context()
    student = _student_from_request()
    if not ctx and not student:
        return jsonify({'error': 'No autenticado'}), 401

    hint = _exam_hint() or _subject_hint()
    if student and not ctx:
        exam_id, err = _resolve_exam_for_student(student, hint)
    else:
        exam_id, err = _resolve_exam_for_staff(ctx, hint)
    if err:
        return err

    exam = storage.get_exam(exam_id)
    questions_db = storage.list_questions(exam_id)
    return jsonify({
        'exam_id': exam_id,
        'exam_title': exam.get('title') if exam else '',
        'questions': {
            section: [_public_question(q, include_keys=bool(ctx)) for q in questions]
            for section, questions in questions_db.items()
        }
    })


@bp.route('/submit', methods=['POST'])
def submit_answers():
    student, err = _require_student()
    if err:
        return err

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Body JSON inválido o ausente'}), 400

    exam_id, err = _resolve_exam_for_student(student, data.get('exam'))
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

    ctx = _staff_context()
    is_admin = bool(ctx)  # staff (admin o docente del alcance)
    if not ctx:
        token = request.headers.get('X-Auth-Token', '')
        if not hmac.compare_digest(token, student['token']):
            return jsonify({'error': 'No autorizado para ver esta calificación'}), 403

    exam_id, err = (_resolve_exam_for_staff(ctx, _exam_hint())
                    if ctx else _resolve_exam_for_student(student, _exam_hint()))
    if err:
        return err

    if ctx and not _exam_visible(ctx, exam_id):
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403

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


@bp.route('/students', methods=['GET'])
def get_students():
    ctx = _staff_context()
    if ctx:
        return jsonify(storage.list_students())
    if _student_from_request():
        return jsonify(storage.list_students())
    return jsonify({'error': 'No autenticado'}), 401


def _public_question(q, include_keys=False):
    out = {
        'id': q['id'], 'exam_id': q.get('exam_id'),
        'question': q['question'], 'points': q['points'], 'type': q['type'],
    }
    if include_keys:
        out['answer_key'] = q.get('answer_key')
        out['test_cases'] = q.get('test_cases')
    return out


# ---------------------------------------------------------------------------
# Endpoints de staff — materias y docentes
# ---------------------------------------------------------------------------

@bp.route('/admin/subjects', methods=['GET'])
def admin_list_subjects():
    ctx, err = _require_staff()
    if err:
        return err
    out = []
    for sid, sub in storage.list_subjects().items():
        if not ctx['admin'] and sub.get('teacher_id') != ctx['teacher_id']:
            continue
        out.append({'id': sid, **sub})
    out.sort(key=lambda s: s.get('name') or '')
    return jsonify({'subjects': out})


@bp.route('/admin/subjects', methods=['POST'])
def admin_create_subject():
    ctx, err = _require_staff()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    teacher_id = data.get('teacher_id')
    if not ctx['admin']:
        teacher_id = ctx['teacher_id']  # docente: su materia es suya
    elif teacher_id and storage.get_teacher(teacher_id) is None:
        return jsonify({'error': 'Docente inexistente'}), 400
    try:
        subject = storage.create_subject(
            data.get('name', ''),
            description=data.get('description', ''),
            teacher_id=teacher_id,
        )
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(subject), 201


@bp.route('/admin/subjects/<subject_id>', methods=['POST'])
def admin_update_subject(subject_id):
    ctx, err = _require_staff()
    if err:
        return err
    if not _subject_visible(ctx, subject_id):
        return jsonify({'error': 'Materia fuera de tu alcance'}), 403
    data = request.get_json(silent=True) or {}
    fields = {}
    for k in ('name', 'description'):
        if k in data:
            fields[k] = data[k]
    if 'teacher_id' in data:
        if not ctx['admin']:
            return jsonify({'error': 'Solo el administrador puede reasignar docente'}), 403
        fields['teacher_id'] = data['teacher_id']
    subject = storage.update_subject(subject_id, fields)
    if not subject:
        return jsonify({'error': 'Materia no encontrada'}), 404
    return jsonify(subject)


@bp.route('/admin/subjects/<subject_id>', methods=['DELETE'])
def admin_delete_subject(subject_id):
    err = _require_superadmin()
    if err:
        return err
    try:
        deleted = storage.delete_subject(subject_id)
    except Exception as e:
        return jsonify({'error': str(e)}), 400
    if not deleted:
        return jsonify({'error': 'Materia no encontrada'}), 404
    return jsonify({'status': 'success', 'message': 'Materia eliminada'})


@bp.route('/admin/subjects/<subject_id>/students', methods=['GET'])
def admin_subject_students(subject_id):
    ctx, err = _require_staff()
    if err:
        return err
    if not _subject_visible(ctx, subject_id):
        return jsonify({'error': 'Materia fuera de tu alcance'}), 403
    sub = storage.get_subject(subject_id)
    if not sub:
        return jsonify({'error': 'Materia no encontrada'}), 404
    roster = storage.list_students()
    enrolled = [
        {'id': sid, 'name': roster.get(sid, sid)}
        for sid in (sub.get('students') or [])
    ]
    return jsonify({'subject_id': subject_id, 'students': enrolled})


@bp.route('/admin/subjects/<subject_id>/students', methods=['POST'])
def admin_enroll_student(subject_id):
    ctx, err = _require_staff()
    if err:
        return err
    if not _subject_visible(ctx, subject_id):
        return jsonify({'error': 'Materia fuera de tu alcance'}), 403
    data = request.get_json(silent=True) or {}
    student_id = str(data.get('student_id', ''))
    try:
        added = storage.enroll_student(subject_id, student_id)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'status': 'success', 'enrolled': added}), 201 if added else 200


@bp.route('/admin/subjects/<subject_id>/students/<student_id>', methods=['DELETE'])
def admin_unenroll_student(subject_id, student_id):
    ctx, err = _require_staff()
    if err:
        return err
    if not _subject_visible(ctx, subject_id):
        return jsonify({'error': 'Materia fuera de tu alcance'}), 403
    if not storage.unenroll_student(subject_id, student_id):
        return jsonify({'error': 'Matrícula no encontrada'}), 404
    return jsonify({'status': 'success', 'message': 'Estudiante desmatriculado'})


@bp.route('/admin/teachers', methods=['GET'])
def admin_list_teachers():
    err = _require_superadmin()
    if err:
        return err
    return jsonify({'teachers': list(storage.list_teachers().values())})


@bp.route('/admin/teachers', methods=['POST'])
def admin_create_teacher():
    err = _require_superadmin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    try:
        teacher = storage.create_teacher(data.get('name', ''))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(teacher), 201


@bp.route('/admin/teachers/<teacher_id>', methods=['DELETE'])
def admin_delete_teacher(teacher_id):
    err = _require_superadmin()
    if err:
        return err
    if not storage.delete_teacher(teacher_id):
        return jsonify({'error': 'Docente no encontrado'}), 404
    return jsonify({'status': 'success', 'message': 'Docente eliminado'})


# ---------------------------------------------------------------------------
# Endpoints de staff — examenes y preguntas
# ---------------------------------------------------------------------------

@bp.route('/admin/exams', methods=['GET'])
def admin_list_exams():
    ctx, err = _require_staff()
    if err:
        return err
    out = []
    for eid, e in storage.list_exams().items():
        if not ctx['admin'] and not _subject_visible(ctx, e.get('subject_id')):
            continue
        out.append({'id': eid, **e, 'active': storage._exam_active(e)})
    out.sort(key=lambda e: e.get('created_at') or 0)
    return jsonify({'exams': out})


@bp.route('/admin/exams', methods=['POST'])
def admin_create_exam():
    ctx, err = _require_staff()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    subject_id = str(data.get('subject_id', ''))
    if not subject_id:
        return jsonify({'error': 'subject_id es requerido'}), 400
    if not _subject_visible(ctx, subject_id):
        return jsonify({'error': 'Materia fuera de tu alcance'}), 403
    try:
        exam = storage.create_exam(
            data.get('title', ''),
            subject_id=subject_id,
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
    ctx, err = _require_staff()
    if err:
        return err
    exam = _exam_visible(ctx, exam_id)
    if not exam:
        existing = storage.get_exam(exam_id)
        if not existing:
            return jsonify({'error': 'Examen no encontrado'}), 404
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403
    data = request.get_json(silent=True) or {}
    try:
        exam = storage.update_exam(exam_id, data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(exam)


@bp.route('/admin/exams/<exam_id>/questions', methods=['GET'])
def admin_exam_questions(exam_id):
    ctx, err = _require_staff()
    if err:
        return err
    exam = _exam_visible(ctx, exam_id)
    if not exam:
        if storage.get_exam(exam_id) is None:
            return jsonify({'error': 'Examen no encontrado'}), 404
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403
    questions_db = storage.list_questions(exam_id)
    flat = [q for qs in questions_db.values() for q in qs]
    flat.sort(key=lambda q: (q.get('section', ''), q.get('position', 0)))
    return jsonify({'exam_id': exam_id, 'questions': flat})


@bp.route('/admin/exams/<exam_id>/questions', methods=['POST'])
def admin_create_question(exam_id):
    ctx, err = _require_staff()
    if err:
        return err
    exam = _exam_visible(ctx, exam_id)
    if not exam:
        if storage.get_exam(exam_id) is None:
            return jsonify({'error': 'Examen no encontrado'}), 404
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403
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
    ctx, err = _require_staff()
    if err:
        return err
    q = storage.get_question(question_id)
    if not q:
        return jsonify({'error': 'Pregunta no encontrada'}), 404
    if not _exam_visible(ctx, q.get('exam_id')):
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403
    if not storage.delete_question(question_id):
        return jsonify({'error': 'Pregunta no encontrada'}), 404
    return jsonify({'status': 'success', 'message': 'Pregunta eliminada'})


# ---------------------------------------------------------------------------
# Endpoints de staff — estudiantes
# ---------------------------------------------------------------------------

def _exam_for_staff(ctx, hint=None):
    exam_id, err = _resolve_exam_for_staff(ctx, hint)
    return exam_id, err


@bp.route('/admin/overview', methods=['GET'])
def admin_overview():
    """Resumen de estudiantes en un examen."""
    ctx, err = _require_staff()
    if err:
        return err

    exams = storage.list_exams()
    if not exams:
        return jsonify({'error': 'No hay exámenes configurados'}), 404
    hint = _exam_hint()
    if hint and hint in exams:
        exam_id = hint
    else:
        exam_id, err = _resolve_exam_for_staff(ctx, hint)
        if err:
            return err
    if not _exam_visible(ctx, exam_id):
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403

    _, max_score = _question_map(exam_id)
    students = []
    roster = storage.list_students_full()

    # Solo estudiantes matriculados en la materia del examen
    exam = storage.get_exam(exam_id)
    subject_id = exam.get('subject_id') if exam else None
    enrolled_ids = set(storage.get_subject(subject_id).get('students', [])) \
        if subject_id else set()

    def _sort_key(item):
        sid = item[0]
        return int(sid) if str(sid).isdigit() else 0

    for sid, info in sorted(roster.items(), key=_sort_key):
        if enrolled_ids and sid not in enrolled_ids:
            continue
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
    ctx, err = _require_staff()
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
    ctx, err = _require_staff()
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
    ctx, err = _require_staff()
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
        exam_id, err = _resolve_exam_for_staff(ctx, hint)
        if err:
            return err
    if not _exam_visible(ctx, exam_id):
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403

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
    ctx, err = _require_staff()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    student_id = str(data.get('student_id', ''))
    qid = str(data.get('question_id', ''))
    score = data.get('score')

    exams = storage.list_exams()
    hint = data.get('exam')
    if hint and hint in exams:
        exam_id = hint
    else:
        exam_id, err = _resolve_exam_for_staff(ctx, hint)
        if err:
            return err
    if not _exam_visible(ctx, exam_id):
        return jsonify({'error': 'Examen fuera de tu alcance'}), 403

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
                        graded_by=ctx.get('name') or 'admin')
    return jsonify({'status': 'success', 'message': 'Calificación guardada'})
