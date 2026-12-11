// Panel del profesor - KODEX (multi-examen)
const API_URL = window.API_URL || '';
const SESSION_KEY = 'kodex_admin';

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
}

class AdminApp {
    constructor() {
        this.token = sessionStorage.getItem(SESSION_KEY) || '';
        this.exams = {};
        this.currentExamId = null;
        this.init();
    }

    init() {
        this.setupEventListeners();
        if (this.token) {
            this.enterDashboard();
            this.loadExams();
        }
    }

    setupEventListeners() {
        document.getElementById('loginBtn').addEventListener('click', () => this.login());
        document.getElementById('adminToken').addEventListener('keydown', (e) => {
            if (e.key === 'Enter') this.login();
        });
        document.getElementById('logoutBtn').addEventListener('click', () => {
            sessionStorage.removeItem(SESSION_KEY);
            location.reload();
        });
        document.getElementById('examSelect').addEventListener('change', (e) => {
            this.currentExamId = e.target.value;
            this.refreshAll();
        });
        document.getElementById('refreshExamsBtn').addEventListener('click', () => this.loadExams());
        document.getElementById('addExamBtn').addEventListener('click', () => this.addExam());
        document.getElementById('addStudentBtn').addEventListener('click', () => this.addStudent());
        document.getElementById('addQuestionBtn').addEventListener('click', () => this.addQuestion());
        document.getElementById('closeDetailBtn').addEventListener('click', () => {
            document.getElementById('detailSection').style.display = 'none';
        });
    }

    headers(token) {
        return { 'X-Admin-Token': token || this.token, 'Content-Type': 'application/json' };
    }

    async api(path, options = {}) {
        const response = await fetch(`${API_URL}${path}`, {
            ...options,
            headers: { ...this.headers(), ...(options.headers || {}) }
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
        return data;
    }

    async login() {
        const token = document.getElementById('adminToken').value.trim();
        if (!token) return;
        const btn = document.getElementById('loginBtn');
        btn.disabled = true;
        btn.textContent = 'Verificando...';
        try {
            const response = await fetch(`${API_URL}/admin/exams`, { headers: this.headers(token) });
            if (response.status === 403) throw new Error('Token de administrador inválido');
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            this.token = token;
            sessionStorage.setItem(SESSION_KEY, token);
            this.enterDashboard();
            await this.loadExams();
        } catch (error) {
            alert(`Error de acceso: ${error.message}`);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Ingresar';
        }
    }

    enterDashboard() {
        document.getElementById('loginBox').style.display = 'none';
        document.getElementById('adminBar').style.display = 'block';
        document.getElementById('dashboard').style.display = 'block';
    }

    // ---------- Exámenes ----------

    async loadExams() {
        try {
            const data = await this.api('/admin/exams');
            this.exams = {};
            data.exams.forEach(e => { this.exams[e.id] = e; });
            this.renderExamSelect();
            this.renderExamControls();
            if (!this.currentExamId || !this.exams[this.currentExamId]) {
                const active = data.exams.find(e => e.active) || data.exams[data.exams.length - 1];
                this.currentExamId = active ? active.id : null;
            }
            if (this.currentExamId) {
                document.getElementById('examSelect').value = this.currentExamId;
                this.refreshAll();
            }
        } catch (error) {
            alert(`Error cargando exámenes: ${error.message}`);
        }
    }

    renderExamSelect() {
        const sel = document.getElementById('examSelect');
        sel.innerHTML = '';
        Object.values(this.exams).forEach(e => {
            const opt = document.createElement('option');
            opt.value = e.id;
            opt.textContent = `${e.title} [${e.status}${e.active ? ' · activo' : ''}]`;
            sel.appendChild(opt);
        });
        if (this.currentExamId) sel.value = this.currentExamId;
    }

    renderExamControls() {
        const box = document.getElementById('examControls');
        box.innerHTML = '';
        const e = this.exams[this.currentExamId];
        if (!e) return;
        const div = document.createElement('div');
        div.className = 'exam-controls';
        div.innerHTML = `
            <span class="exam-status status-${escapeHtml(e.status)}">${escapeHtml(e.status.toUpperCase())}</span>
            <span>Ventana: ${e.opens_at ? new Date(e.opens_at * 1000).toLocaleString() : '—'} → ${e.closes_at ? new Date(e.closes_at * 1000).toLocaleString() : 'siempre'}</span>
            <button class="btn-copy" data-set-status="open">Abrir</button>
            <button class="btn-copy" data-set-status="closed">Cerrar</button>
            <button class="btn-copy" data-set-status="draft">Borrador</button>`;
        box.appendChild(div);
        div.querySelectorAll('[data-set-status]').forEach(btn => {
            btn.addEventListener('click', async () => {
                try {
                    await this.api(`/admin/exams/${encodeURIComponent(this.currentExamId)}`, {
                        method: 'POST',
                        body: JSON.stringify({ status: btn.dataset.setStatus })
                    });
                    await this.loadExams();
                } catch (error) {
                    alert(`Error: ${error.message}`);
                }
            });
        });
    }

    async addExam() {
        const title = document.getElementById('newExamTitle').value.trim();
        if (!title) { alert('Escribe el título del examen'); return; }
        const toEpoch = (id) => {
            const v = document.getElementById(id).value;
            return v ? new Date(v).getTime() / 1000 : null;
        };
        try {
            const exam = await this.api('/admin/exams', {
                method: 'POST',
                body: JSON.stringify({
                    title,
                    opens_at: toEpoch('newExamOpens'),
                    closes_at: toEpoch('newExamCloses')
                })
            });
            document.getElementById('newExamTitle').value = '';
            this.currentExamId = exam.id;
            await this.loadExams();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    refreshAll() {
        if (!this.currentExamId) return;
        this.renderExamControls();
        this.loadQuestions();
        this.loadOverview();
    }

    // ---------- Preguntas ----------

    async loadQuestions() {
        try {
            const data = await this.api(`/admin/exams/${encodeURIComponent(this.currentExamId)}/questions`);
            this.renderQuestions(data.questions || []);
        } catch (error) {
            console.error('Error cargando preguntas:', error);
        }
    }

    renderQuestions(questions) {
        const container = document.getElementById('questionsTable');
        container.innerHTML = '';
        if (questions.length === 0) {
            container.innerHTML = '<p>Este examen no tiene preguntas todavía.</p>';
            return;
        }
        const table = document.createElement('table');
        table.className = 'grade-table';
        table.innerHTML = '<thead><tr><th>ID</th><th>Sección</th><th>Pregunta</th><th>Puntos</th><th>Tipo</th><th></th></tr></thead><tbody></tbody>';
        const tbody = table.querySelector('tbody');
        questions.forEach(q => {
            const row = document.createElement('tr');
            row.innerHTML = `
                <td><code>${escapeHtml(q.id)}</code></td>
                <td>${escapeHtml(q.section)}</td>
                <td>${escapeHtml((q.question || '').slice(0, 100))}${(q.question || '').length > 100 ? '…' : ''}</td>
                <td>${q.points}</td>
                <td>${escapeHtml(q.type)}</td>
                <td><button class="btn-copy btn-danger" data-del-q="${escapeHtml(q.id)}">eliminar</button></td>`;
            tbody.appendChild(row);
        });
        container.appendChild(table);
        container.querySelectorAll('[data-del-q]').forEach(btn => {
            btn.addEventListener('click', async () => {
                if (!confirm('¿Eliminar esta pregunta y las respuestas asociadas?')) return;
                try {
                    await this.api(`/admin/questions/${encodeURIComponent(btn.dataset.delQ)}`, { method: 'DELETE' });
                    await this.loadQuestions();
                    await this.loadOverview();
                } catch (error) {
                    alert(`Error: ${error.message}`);
                }
            });
        });
    }

    async addQuestion() {
        const question = document.getElementById('newQText').value.trim();
        const points = parseFloat(document.getElementById('newQPoints').value);
        if (!question) { alert('Escribe el texto de la pregunta'); return; }
        if (!points || points <= 0) { alert('Ingresa puntos válidos'); return; }
        const keyRaw = document.getElementById('newQKey').value.trim();
        const answer_key = keyRaw ? keyRaw.split(',').map(k => k.trim()).filter(Boolean) : null;
        const qid = document.getElementById('newQId').value.trim();
        try {
            await this.api(`/admin/exams/${encodeURIComponent(this.currentExamId)}/questions`, {
                method: 'POST',
                body: JSON.stringify({
                    id: qid || undefined,
                    section: document.getElementById('newQSection').value,
                    type: document.getElementById('newQType').value,
                    question,
                    points,
                    answer_key
                })
            });
            document.getElementById('newQText').value = '';
            document.getElementById('newQKey').value = '';
            document.getElementById('newQId').value = '';
            await this.loadQuestions();
            await this.loadOverview();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    // ---------- Estudiantes ----------

    async loadOverview() {
        if (!this.currentExamId) return;
        try {
            const data = await this.api(`/admin/overview?exam=${encodeURIComponent(this.currentExamId)}`);
            this.renderStudents(data.students || []);
        } catch (error) {
            console.error('Error cargando overview:', error);
            alert(`Error: ${error.message}`);
        }
    }

    renderStudents(students) {
        const container = document.getElementById('studentsTable');
        container.innerHTML = '';
        if (students.length === 0) {
            container.innerHTML = '<p>No hay estudiantes registrados.</p>';
            return;
        }
        const table = document.createElement('table');
        table.className = 'grade-table';
        table.innerHTML = `
            <thead><tr>
                <th>ID</th><th>Nombre</th><th>Token</th><th>Respondidas</th>
                <th>Calificación</th><th>Pendientes</th><th>Acciones</th>
            </tr></thead><tbody></tbody>`;
        const tbody = table.querySelector('tbody');
        students.forEach(s => {
            const row = document.createElement('tr');
            row.innerHTML = `
                <td>${escapeHtml(s.id)}</td>
                <td>${escapeHtml(s.name)}</td>
                <td><code>${escapeHtml(s.token)}</code>
                    <button class="btn-copy" data-token="${escapeHtml(s.token)}">copiar</button></td>
                <td>${s.answered}</td>
                <td><strong>${s.total_score} / ${s.max_score}</strong> (${s.percentage}%)</td>
                <td>${s.pending || '—'}</td>
                <td>
                    <button class="btn-copy" data-detail="${escapeHtml(s.id)}">ver</button>
                    <button class="btn-copy btn-danger" data-delete="${escapeHtml(s.id)}" data-name="${escapeHtml(s.name)}">eliminar</button>
                </td>`;
            tbody.appendChild(row);
        });
        container.appendChild(table);
        container.querySelectorAll('[data-token]').forEach(btn => {
            btn.addEventListener('click', () => {
                navigator.clipboard.writeText(btn.dataset.token);
                btn.textContent = 'copiado';
                setTimeout(() => btn.textContent = 'copiar', 1500);
            });
        });
        container.querySelectorAll('[data-detail]').forEach(btn => {
            btn.addEventListener('click', () => this.showDetail(btn.dataset.detail));
        });
        container.querySelectorAll('[data-delete]').forEach(btn => {
            btn.addEventListener('click', () => this.deleteStudent(btn.dataset.delete, btn.dataset.name));
        });
    }

    async addStudent() {
        const input = document.getElementById('newStudentName');
        const name = input.value.trim();
        if (!name) { alert('Escribe el nombre del estudiante'); return; }
        try {
            const student = await this.api('/admin/students', {
                method: 'POST',
                body: JSON.stringify({ name })
            });
            input.value = '';
            const box = document.getElementById('newTokenBox');
            box.style.display = 'block';
            box.innerHTML = `
                <strong>${escapeHtml(student.name)}</strong> creado. Token de acceso:<br>
                <code>${escapeHtml(student.token)}</code>
                <button class="btn-copy" id="copyNewToken">copiar token</button>`;
            document.getElementById('copyNewToken').addEventListener('click', (e) => {
                navigator.clipboard.writeText(student.token);
                e.target.textContent = 'copiado';
            });
            await this.loadOverview();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    async deleteStudent(id, name) {
        if (!confirm(`¿Eliminar a ${name} y todas sus respuestas?`)) return;
        try {
            await this.api(`/admin/students/${encodeURIComponent(id)}`, { method: 'DELETE' });
            await this.loadOverview();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    async showDetail(id) {
        try {
            const data = await this.api(
                `/admin/students/${encodeURIComponent(id)}?exam=${encodeURIComponent(this.currentExamId)}`);
            const section = document.getElementById('detailSection');
            const content = document.getElementById('detailContent');
            document.getElementById('detailTitle').textContent =
                `Detalle: ${data.name} — ${data.total_score} / ${data.max_score} (${data.percentage}%)`;
            content.innerHTML = '';

            if (!data.answers || data.answers.length === 0) {
                content.innerHTML = '<p>Sin respuestas todavía.</p>';
            } else {
                const table = document.createElement('table');
                table.className = 'grade-table';
                table.innerHTML = '<thead><tr><th>Pregunta</th><th>Respuesta</th><th>Puntos</th><th>Nota</th><th>Estado</th></tr></thead><tbody></tbody>';
                const tbody = table.querySelector('tbody');
                data.answers.forEach(a => {
                    const row = document.createElement('tr');
                    const scoreCell = a.graded
                        ? `<strong>${a.score} / ${a.points}</strong>`
                        : `<input type="number" min="0" max="${a.points}" step="0.5" value="0" data-grade-qid="${escapeHtml(a.question_id)}" style="width:70px"> <button class="btn-copy" data-save-grade="${escapeHtml(a.question_id)}">guardar</button>`;
                    row.innerHTML = `
                        <td>${escapeHtml(a.question)}</td>
                        <td>${escapeHtml((a.answer || '').slice(0, 120))}${(a.answer || '').length > 120 ? '…' : ''}</td>
                        <td>${a.points}</td>
                        <td>${scoreCell}</td>
                        <td>${a.graded ? 'Calificada' : 'Pendiente'}</td>`;
                    tbody.appendChild(row);
                });
                content.appendChild(table);
                content.querySelectorAll('[data-save-grade]').forEach(btn => {
                    btn.addEventListener('click', async () => {
                        const input = content.querySelector(`[data-grade-qid="${btn.dataset.saveGrade}"]`);
                        const score = parseFloat(input.value);
                        if (isNaN(score)) { alert('Ingresa un número válido'); return; }
                        try {
                            await this.api('/admin/grade', {
                                method: 'POST',
                                body: JSON.stringify({
                                    exam: this.currentExamId,
                                    student_id: data.id,
                                    question_id: btn.dataset.saveGrade,
                                    score: score
                                })
                            });
                            await this.showDetail(data.id);
                            await this.loadOverview();
                        } catch (error) {
                            alert(`Error: ${error.message}`);
                        }
                    });
                });
            }
            section.style.display = 'block';
            section.scrollIntoView({ behavior: 'smooth' });
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }
}

document.addEventListener('DOMContentLoaded', () => {
    new AdminApp();
});
