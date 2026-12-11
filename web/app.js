// URL base de la API.
// - Dev local (file://, localhost:8000, live server): http://127.0.0.1:5000
// - Producción (Flask sirve el frontend, mismo origen): ''
// Se puede sobreescribir con <script>window.API_URL = '...'</script> antes de app.js
const _isLocalDev = location.protocol === 'file:' ||
    (['localhost', '127.0.0.1'].includes(location.hostname) && location.port !== '5000');
const API_URL = window.API_URL || (_isLocalDev ? 'http://127.0.0.1:5000' : '');
const SESSION_KEY = 'kodex_session';

const SECTION_TITLES = {
    theoretical: 'Preguntas Teóricas',
    problem_solving: 'Resolución de Problemas',
    programming: 'Programación',
    general: 'Preguntas'
};

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
}

function fmtDate(ts) {
    return ts ? new Date(ts * 1000).toLocaleString() : '';
}

class ExamApp {
    constructor() {
        this.questions = {};
        this.currentStudent = null;
        this.subjects = [];
        this.currentExam = null;
        this.init();
    }

    init() {
        this.setupEventListeners();
        const saved = sessionStorage.getItem(SESSION_KEY);
        if (saved) {
            try {
                this.currentStudent = JSON.parse(saved);
                this.enterExamMode();
                this.loadSubjects();
                return;
            } catch (e) {
                sessionStorage.removeItem(SESSION_KEY);
            }
        }
        // Autologin via ?token= (links de credenciales/QR)
        const urlToken = new URLSearchParams(location.search).get('token');
        if (urlToken) {
            history.replaceState(null, '', location.pathname);
            this.loginWithToken(urlToken);
        }
    }

    async loginWithToken(token) {
        const btn = document.getElementById('loginBtn');
        btn.disabled = true;
        btn.textContent = 'Verificando...';
        try {
            const response = await fetch(`${API_URL}/auth`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: token })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Token inválido');
            this.currentStudent = { student_id: data.student_id, name: data.name, token: token };
            sessionStorage.setItem(SESSION_KEY, JSON.stringify(this.currentStudent));
            this.enterExamMode();
            await this.loadSubjects();
        } catch (error) {
            alert(`Error de acceso: ${error.message}`);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Ingresar';
        }
    }

    setupEventListeners() {
        document.getElementById('loginBtn').addEventListener('click', () => this.login());
        document.getElementById('authToken').addEventListener('keydown', (e) => {
            if (e.key === 'Enter') this.login();
        });
        document.getElementById('logoutBtn').addEventListener('click', () => this.logout());
        document.getElementById('backBtn').addEventListener('click', () => this.showSubjects());
        document.getElementById('submitBtn').addEventListener('click', () => this.submitAnswers());
        document.getElementById('gradeBtn').addEventListener('click', () => this.getGrade());
    }

    authHeaders() {
        return { 'X-Auth-Token': this.currentStudent.token };
    }

    async login() {
        const token = document.getElementById('authToken').value.trim();
        if (!token) {
            alert('Ingresa tu token de acceso');
            return;
        }
        const btn = document.getElementById('loginBtn');
        btn.disabled = true;
        btn.textContent = 'Verificando...';
        try {
            const response = await fetch(`${API_URL}/auth`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: token })
            });
            const data = await response.json();
            if (!response.ok) {
                throw new Error(data.error || 'Token inválido');
            }
            this.currentStudent = { student_id: data.student_id, name: data.name, token: token };
            sessionStorage.setItem(SESSION_KEY, JSON.stringify(this.currentStudent));
            this.enterExamMode();
            await this.loadSubjects();
        } catch (error) {
            alert(`Error de acceso: ${error.message}`);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Ingresar';
        }
    }

    enterExamMode() {
        document.getElementById('loginBox').style.display = 'none';
        document.getElementById('studentBar').style.display = 'flex';
        document.getElementById('studentName').textContent = this.currentStudent.name;
    }

    logout() {
        sessionStorage.removeItem(SESSION_KEY);
        location.reload();
    }

    // ---------- Materias y exámenes ----------

    async loadSubjects() {
        const container = document.getElementById('subjectsContainer');
        container.innerHTML = '<p>Cargando materias...</p>';
        try {
            const response = await fetch(`${API_URL}/subjects`, { headers: this.authHeaders() });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            this.subjects = data.subjects || [];
            this.renderSubjects();
        } catch (error) {
            container.innerHTML = `<p>Error al cargar materias: ${escapeHtml(error.message)}</p>`;
        }
    }

    renderSubjects() {
        const container = document.getElementById('subjectsContainer');
        container.innerHTML = '';
        document.getElementById('examView').style.display = 'none';
        document.getElementById('actionsBar').style.display = 'none';
        document.getElementById('gradeContainer').style.display = 'none';

        if (this.subjects.length === 0) {
            container.innerHTML = '<p class="empty-msg">No estás matriculado en ninguna materia.</p>';
            return;
        }

        this.subjects.forEach(subject => {
            const card = document.createElement('div');
            card.className = 'section subject-card';
            const h = document.createElement('h2');
            h.textContent = subject.name;
            card.appendChild(h);
            if (subject.description) {
                const d = document.createElement('p');
                d.className = 'subject-desc';
                d.textContent = subject.description;
                card.appendChild(d);
            }
            if (!subject.exams || subject.exams.length === 0) {
                const p = document.createElement('p');
                p.className = 'empty-msg';
                p.textContent = 'Sin exámenes todavía.';
                card.appendChild(p);
            }
            (subject.exams || []).forEach(exam => {
                const row = document.createElement('div');
                row.className = 'exam-row';
                const info = document.createElement('div');
                info.className = 'exam-info';
                info.innerHTML = `<strong>${escapeHtml(exam.title)}</strong>
                    <span class="exam-meta">${escapeHtml(exam.status)}${exam.active ? ' · disponible ahora' : ''}</span>`;
                row.appendChild(info);
                if (exam.active) {
                    const btn = document.createElement('button');
                    btn.className = 'btn primary';
                    btn.textContent = 'Rendir examen';
                    btn.addEventListener('click', () => this.openExam(exam, subject));
                    row.appendChild(btn);
                }
                card.appendChild(row);
            });
            container.appendChild(card);
        });
    }

    async openExam(exam, subject) {
        this.currentExam = { ...exam, subject_name: subject.name };
        document.getElementById('examBanner').style.display = 'block';
        document.getElementById('examBanner').textContent =
            `${subject.name} — ${exam.title}`;
        document.getElementById('subjectsContainer').style.display = 'none';
        document.getElementById('examView').style.display = 'block';
        document.getElementById('actionsBar').style.display = 'flex';
        await this.loadQuestions();
        this.renderQuestions();
    }

    showSubjects() {
        this.currentExam = null;
        this.questions = {};
        document.getElementById('examBanner').style.display = 'none';
        document.getElementById('examView').style.display = 'none';
        document.getElementById('actionsBar').style.display = 'none';
        document.getElementById('gradeContainer').style.display = 'none';
        document.getElementById('subjectsContainer').style.display = 'block';
        document.getElementById('backBtn').style.display = 'none';
        this.renderSubjects();
    }

    // ---------- Preguntas ----------

    async loadQuestions() {
        const container = document.getElementById('questionsContainer');
        container.innerHTML = '<p>Cargando preguntas...</p>';
        document.getElementById('backBtn').style.display = 'inline-block';
        try {
            const response = await fetch(
                `${API_URL}/questions?exam=${encodeURIComponent(this.currentExam.id)}`,
                { headers: this.authHeaders() }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            this.questions = data.questions || {};
        } catch (error) {
            container.innerHTML = `<p>Error al cargar las preguntas: ${escapeHtml(error.message)}</p>`;
            this.questions = {};
        }
    }

    renderQuestions() {
        const container = document.getElementById('questionsContainer');
        container.innerHTML = '';
        const sections = Object.keys(this.questions);
        if (sections.length === 0) {
            container.innerHTML = '<p class="empty-msg">Este examen no tiene preguntas todavía.</p>';
            return;
        }
        sections.forEach(section => {
            const questions = this.questions[section];
            if (!questions || questions.length === 0) return;
            const sectionDiv = document.createElement('div');
            sectionDiv.className = 'section';
            const heading = document.createElement('h2');
            heading.textContent = SECTION_TITLES[section] || section;
            sectionDiv.appendChild(heading);

            questions.forEach(question => {
                const card = document.createElement('div');
                card.className = 'question-card';

                const text = document.createElement('div');
                text.className = 'question-text';
                text.textContent = question.question;

                const points = document.createElement('div');
                points.className = 'points';
                points.textContent = `Puntos: ${question.points}`;

                const textarea = document.createElement('textarea');
                textarea.id = `answer-${question.id}`;
                textarea.placeholder = 'Escribe tu respuesta aquí...';

                card.appendChild(text);
                card.appendChild(points);
                card.appendChild(textarea);
                sectionDiv.appendChild(card);
            });
            container.appendChild(sectionDiv);
        });
    }

    async submitAnswers() {
        const answers = this.collectAnswers();
        if (Object.keys(answers).length === 0) {
            alert('No hay respuestas para enviar');
            return;
        }

        this.disableForm();
        const submitBtn = document.getElementById('submitBtn');
        submitBtn.textContent = 'Enviando...';

        try {
            const response = await fetch(`${API_URL}/submit`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', ...this.authHeaders() },
                body: JSON.stringify({ exam: this.currentExam.id, answers: answers })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);

            alert(data.message || 'Respuestas enviadas correctamente');
            submitBtn.style.display = 'none';
            document.getElementById('gradeBtn').style.display = 'inline-block';
        } catch (error) {
            console.error('Error al enviar respuestas:', error);
            this.enableForm();
            submitBtn.textContent = 'Enviar Respuestas';
            alert(`Error al enviar las respuestas: ${error.message}`);
        }
    }

    disableForm() {
        document.querySelectorAll('textarea').forEach(t => { t.disabled = true; });
        document.getElementById('submitBtn').disabled = true;
    }

    enableForm() {
        document.querySelectorAll('textarea').forEach(t => { t.disabled = false; });
        document.getElementById('submitBtn').disabled = false;
    }

    collectAnswers() {
        const answers = {};
        document.querySelectorAll('textarea').forEach(textarea => {
            const questionId = textarea.id.replace('answer-', '');
            if (textarea.value.trim() !== '') {
                answers[questionId] = textarea.value;
            }
        });
        return answers;
    }

    async getGrade() {
        try {
            const response = await fetch(
                `${API_URL}/grade/${encodeURIComponent(this.currentStudent.student_id)}?exam=${encodeURIComponent(this.currentExam.id)}`,
                { headers: this.authHeaders() }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
            this.displayGrade(data);
        } catch (error) {
            console.error('Error al obtener la calificación:', error);
            alert(`Error al obtener la calificación: ${error.message}`);
        }
    }

    displayGrade(grade) {
        const gradeContainer = document.getElementById('gradeContainer');
        const gradeDetails = document.getElementById('gradeDetails');
        gradeDetails.innerHTML = '';

        const summary = document.createElement('div');
        summary.className = 'grade-summary';
        summary.textContent = grade.percentage != null
            ? `Calificación: ${grade.total_score} / ${grade.max_score} (${grade.percentage}%)`
            : `Calificación parcial: ${grade.total_score} / ${grade.max_score}`;
        gradeDetails.appendChild(summary);

        const table = document.createElement('table');
        table.className = 'grade-table';
        const thead = document.createElement('thead');
        thead.innerHTML = '<tr><th>Pregunta</th><th>Tu Respuesta</th><th>Puntuación</th></tr>';
        table.appendChild(thead);

        const tbody = document.createElement('tbody');
        for (const questionId in grade.answers) {
            const answer = grade.answers[questionId];
            const question = this.findQuestionById(questionId);
            const row = document.createElement('tr');

            const qCell = document.createElement('td');
            qCell.textContent = question ? question.question : questionId;

            const aCell = document.createElement('td');
            aCell.textContent = answer.answer || '';

            const sCell = document.createElement('td');
            sCell.textContent = answer.graded
                ? `${answer.score} / ${question ? question.points : '?'}`
                : 'Pendiente de revisión';

            row.appendChild(qCell);
            row.appendChild(aCell);
            row.appendChild(sCell);
            tbody.appendChild(row);
        }
        table.appendChild(tbody);
        gradeDetails.appendChild(table);

        gradeContainer.style.display = 'block';
        gradeContainer.scrollIntoView({ behavior: 'smooth' });
    }

    findQuestionById(id) {
        for (const section in this.questions) {
            const question = (this.questions[section] || []).find(q => String(q.id) === String(id));
            if (question) return question;
        }
        return null;
    }
}

// Inicializar la aplicación
document.addEventListener('DOMContentLoaded', () => {
    new ExamApp();
});
