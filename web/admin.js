// Panel del profesor - KODEX (schema v3: materias -> examenes -> preguntas)
const API_URL = window.API_URL || '';
const SESSION_KEY = 'kodex_admin';

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
}

function fmtDate(ts) {
    return ts ? new Date(ts * 1000).toLocaleString() : '';
}

class AdminApp {
    constructor() {
        this.token = sessionStorage.getItem(SESSION_KEY) || '';
        this.isAdmin = false;          // superadmin (ADMIN_TOKEN) vs docente
        this.subjects = {};            // {sid: subject}
        this.currentSubjectId = null;
        this.exams = {};               // exams del subject actual {eid: exam}
        this.currentExamId = null;
        this.allStudents = {};         // {sid: name} roster global
        this.init();
    }

    init() {
        this.setupEventListeners();
        if (this.token) {
            this.enterDashboard();
            this.bootstrap();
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
        document.querySelectorAll('.nav-item').forEach(btn => {
            btn.addEventListener('click', () => this.showSection(btn.dataset.section));
        });
        document.getElementById('subjectSelect').addEventListener('change', (e) => {
            this.currentSubjectId = e.target.value;
            this.currentExamId = null;
            this.loadSubjects();  // recarga info + matrícula + exámenes + preguntas
        });
        document.getElementById('refreshSubjectsBtn').addEventListener('click', () => this.bootstrap());
        document.getElementById('addSubjectBtn').addEventListener('click', () => this.addSubject());
        document.getElementById('addExamBtn').addEventListener('click', () => this.addExam());
        document.getElementById('addStudentBtn').addEventListener('click', () => this.addStudent());
        document.getElementById('addQuestionBtn').addEventListener('click', () => this.addQuestion());
        document.getElementById('addTeacherBtn').addEventListener('click', () => this.addTeacher());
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
            const response = await fetch(`${API_URL}/admin/subjects`, { headers: this.headers(token) });
            if (response.status === 403) throw new Error('Token inválido');
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            this.token = token;
            sessionStorage.setItem(SESSION_KEY, token);
            this.enterDashboard();
            await this.bootstrap();
        } catch (error) {
            alert(`Error de acceso: ${error.message}`);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Ingresar';
        }
    }

    enterDashboard() {
        document.getElementById('loginBox').style.display = 'none';
        document.querySelector('.admin-entry').style.display = 'none';
        document.querySelector('.admin-brand-header').style.display = 'none';
        document.getElementById('adminWorkspace').style.display = 'flex';
        document.getElementById('sidebar').style.display = 'flex';
        document.getElementById('dashboard').style.display = 'block';
        document.querySelector('.skip-link').setAttribute('href', '#dashboard');
        this.showSection('materias');
    }

    showSection(name) {
        document.querySelectorAll('.admin-section').forEach(sec => {
            sec.classList.toggle('active', sec.dataset.panel === name);
        });
        document.querySelectorAll('.nav-item').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.section === name);
        });
        if (name === 'estudiantes' && this.currentExamId) {
            this.loadOverview();
        }
    }

    async bootstrap() {
        // Detectar si es superadmin: /admin/teachers solo responde al ADMIN_TOKEN
        try {
            await this.api('/admin/teachers');
            this.isAdmin = true;
        } catch (e) {
            this.isAdmin = false;
        }
        document.getElementById('adminLabel').textContent =
            this.isAdmin ? 'Administrador' : 'Docente';
        document.getElementById('navDocentes').style.display =
            this.isAdmin ? '' : 'none';
        document.getElementById('newSubjectTeacher').style.display =
            this.isAdmin ? 'inline-block' : 'none';

        await Promise.all([
            this.loadSubjects(),
            this.loadStudents(),
        ]);
        if (this.isAdmin) {
            this.loadTeachers();
            this.loadTeacherOptions();
        }
    }

    // ---------- Materias ----------

    async loadSubjects() {
        try {
            const data = await this.api('/admin/subjects');
            this.subjects = {};
            data.subjects.forEach(s => { this.subjects[s.id] = s; });
            this.renderSubjectSelect();
            if (!this.currentSubjectId || !this.subjects[this.currentSubjectId]) {
                this.currentSubjectId = Object.keys(this.subjects)[0] || null;
            }
            document.getElementById('subjectSelect').value = this.currentSubjectId || '';
            this.renderSubjectInfo();
            await this.loadSubjectStudents();
            await this.loadExams();
        } catch (error) {
            alert(`Error cargando materias: ${error.message}`);
        }
    }

    renderSubjectSelect() {
        const sel = document.getElementById('subjectSelect');
        sel.innerHTML = '';
        Object.values(this.subjects).forEach(s => {
            const opt = document.createElement('option');
            opt.value = s.id;
            opt.textContent = s.name;
            sel.appendChild(opt);
        });
        if (this.currentSubjectId) sel.value = this.currentSubjectId;
    }

    renderSubjectInfo() {
        const box = document.getElementById('subjectInfo');
        box.innerHTML = '';
        const s = this.subjects[this.currentSubjectId];
        if (!s) return;
        const div = document.createElement('div');
        div.className = 'exam-controls';
        const teacherName = this.isAdmin && s.teacher_id
            ? (this.teacherNames ? this.teacherNames[s.teacher_id] : s.teacher_id)
            : (s.teacher_id ? 'asignada' : 'sin docente');
        div.innerHTML = `
            <span><strong>${escapeHtml(s.name)}</strong> — ${escapeHtml(s.description || '')}</span>
            <span>Docente: ${escapeHtml(teacherName)}</span>
            <span>Matriculados: ${(s.students || []).length}</span>
            ${this.isAdmin ? '<button class="btn-copy btn-danger" id="deleteSubjectBtn">eliminar materia</button>' : ''}`;
        box.appendChild(div);

        const tplRow = document.createElement('div');
        tplRow.className = 'admin-add';
        tplRow.innerHTML = `
            <label style="font-size:12px;color:var(--text-dim,#8aa);">Plantilla QR:</label>
            <input type="text" id="qrTemplateInput" style="flex:1;max-width:340px;"
                placeholder="{subject}_{last}_{first}  · vars: {subject} {last} {first} {name} {email} {index}">
            <button class="btn secondary" id="saveQrTemplateBtn">Guardar</button>`;
        box.appendChild(tplRow);
        const tplInput = tplRow.querySelector('#qrTemplateInput');
        tplInput.value = s.qr_template || '';
        tplRow.querySelector('#saveQrTemplateBtn').addEventListener('click', async () => {
            try {
                await this.api(`/admin/subjects/${encodeURIComponent(s.id)}`, {
                    method: 'POST',
                    body: JSON.stringify({ qr_template: tplInput.value.trim() || null })
                });
                s.qr_template = tplInput.value.trim() || null;
                tplInput.style.borderColor = 'var(--ok,#3fb950)';
                setTimeout(() => tplInput.style.borderColor = '', 1200);
            } catch (error) {
                alert(`Error: ${error.message}`);
            }
        });
        const del = document.getElementById('deleteSubjectBtn');
        if (del) {
            del.addEventListener('click', async () => {
                if (!confirm(`¿Eliminar la materia "${s.name}" con todos sus exámenes y respuestas?`)) return;
                try {
                    await this.api(`/admin/subjects/${encodeURIComponent(s.id)}`, { method: 'DELETE' });
                    this.currentSubjectId = null;
                    await this.loadSubjects();
                } catch (error) {
                    alert(`Error: ${error.message}`);
                }
            });
        }
    }

    async loadSubjectStudents() {
        const box = document.getElementById('subjectStudents');
        box.innerHTML = '';
        const s = this.subjects[this.currentSubjectId];
        if (!s) return;
        try {
            const data = await this.api(`/admin/subjects/${encodeURIComponent(s.id)}/students`);
            const enrolled = data.students || [];
            const h = document.createElement('h3');
            h.textContent = 'Matrícula';
            box.appendChild(h);

            const list = document.createElement('div');
            list.className = 'enroll-list';
            enrolled.forEach(st => {
                const chip = document.createElement('span');
                chip.className = 'enroll-chip';
                chip.innerHTML = `${escapeHtml(st.name)}
                    <button class="btn-copy btn-qr" data-qr="${escapeHtml(st.id)}" title="Ver QR">QR</button>
                    <button class="btn-copy btn-danger" data-unenroll="${escapeHtml(st.id)}" title="Quitar">×</button>`;
                list.appendChild(chip);
            });
            box.appendChild(list);
            list.querySelectorAll('[data-qr]').forEach(btn => {
                btn.addEventListener('click', () =>
                    this.openStudentQr(s.id, btn.dataset.qr));
            });
            list.querySelectorAll('[data-unenroll]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    try {
                        await this.api(
                            `/admin/subjects/${encodeURIComponent(s.id)}/students/${encodeURIComponent(btn.dataset.unenroll)}`,
                            { method: 'DELETE' });
                        await this.loadSubjectStudents();
                        await this.loadSubjects();
                    } catch (error) {
                        alert(`Error: ${error.message}`);
                    }
                });
            });

            const addRow = document.createElement('div');
            addRow.className = 'admin-add';
            const sel = document.createElement('select');
            sel.id = 'enrollSelect';
            const enrolledIds = new Set(enrolled.map(x => x.id));
            Object.entries(this.allStudents).forEach(([sid, name]) => {
                if (enrolledIds.has(sid)) return;
                const opt = document.createElement('option');
                opt.value = sid;
                opt.textContent = `${name} (#${sid})`;
                sel.appendChild(opt);
            });
            const addBtn = document.createElement('button');
            addBtn.className = 'btn secondary';
            addBtn.textContent = 'Matricular';
            addBtn.addEventListener('click', async () => {
                if (!sel.value) { alert('No hay estudiantes disponibles'); return; }
                try {
                    await this.api(`/admin/subjects/${encodeURIComponent(s.id)}/students`, {
                        method: 'POST',
                        body: JSON.stringify({ student_id: sel.value })
                    });
                    await this.loadSubjectStudents();
                    await this.loadSubjects();
                } catch (error) {
                    alert(`Error: ${error.message}`);
                }
            });
            addRow.appendChild(sel);
            addRow.appendChild(addBtn);
            box.appendChild(addRow);

            const credRow = document.createElement('div');
            credRow.className = 'admin-add';
            credRow.style.marginTop = '10px';
            credRow.innerHTML = `
                <button class="btn secondary" id="downloadCredsBtn">Descargar credenciales (ZIP con QR)</button>`;
            box.appendChild(credRow);
            credRow.querySelector('#downloadCredsBtn').addEventListener('click', () => {
                this.downloadCredentials(s.id);
            });

            const imp = document.createElement('div');
            imp.style.marginTop = '10px';
            imp.innerHTML = `
                <label style="font-size:12px;color:var(--text-dim,#8aa);">
                    Importar alumnos — un por línea: <code>Apellido, Nombre, email</code>
                    o <code>Nombre completo, email</code> o solo <code>Nombre</code></label>
                <textarea id="importStudentsText" rows="4"
                    placeholder="Pérez, Juan, juan@correo.com&#10;García María, maria@correo.com&#10;Solo Nombre"
                    style="width:100%;margin-top:6px"></textarea>
                <button class="btn primary" id="importStudentsBtn" style="margin-top:6px">Importar y matricular</button>
                <span id="importStudentsMsg" style="margin-left:10px;font-size:13px"></span>`;
            box.appendChild(imp);
            imp.querySelector('#importStudentsBtn').addEventListener('click', async () => {
                const text = imp.querySelector('#importStudentsText').value;
                const msg = imp.querySelector('#importStudentsMsg');
                msg.textContent = 'Importando...';
                try {
                    const res = await this.api(
                        `/admin/subjects/${encodeURIComponent(s.id)}/students/import`,
                        { method: 'POST', body: JSON.stringify({ text }) });
                    const errs = (res.errors || []).length;
                    msg.textContent = `${res.imported || 0} importados` +
                        (errs ? `, ${errs} con error` : '');
                    if (errs) console.warn('Errores de importación:', res.errors);
                    imp.querySelector('#importStudentsText').value = '';
                    await this.loadSubjectStudents();
                    await this.loadSubjects();
                    await this.loadStudents();
                } catch (error) {
                    msg.textContent = '';
                    alert(`Error: ${error.message}`);
                }
            });
        } catch (error) {
            console.error('Error cargando matrícula:', error);
        }
    }

    async openStudentQr(subjectId, studentId) {
        try {
            const response = await fetch(
                `${API_URL}/admin/subjects/${encodeURIComponent(subjectId)}` +
                `/students/${encodeURIComponent(studentId)}/qr.png`,
                { headers: this.headers() });
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                throw new Error(data.error || `HTTP ${response.status}`);
            }
            const blob = await response.blob();
            window.open(URL.createObjectURL(blob), '_blank');
        } catch (error) {
            alert(`Error generando QR: ${error.message}`);
        }
    }

    async downloadCredentials(subjectId) {
        try {
            const response = await fetch(
                `${API_URL}/admin/subjects/${encodeURIComponent(subjectId)}/credentials.zip`,
                { headers: this.headers() });
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                throw new Error(data.error || `HTTP ${response.status}`);
            }
            const blob = await response.blob();
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = `credenciales-${subjectId}.zip`;
            a.click();
            URL.revokeObjectURL(a.href);
        } catch (error) {
            alert(`Error descargando credenciales: ${error.message}`);
        }
    }

    async addSubject() {
        const name = document.getElementById('newSubjectName').value.trim();
        if (!name) { alert('Escribe el nombre de la materia'); return; }
        const teacherSel = document.getElementById('newSubjectTeacher');
        const body = {
            name,
            description: document.getElementById('newSubjectDesc').value.trim(),
            qr_template: document.getElementById('newSubjectQr').value.trim() || null
        };
        if (this.isAdmin && teacherSel.value) body.teacher_id = teacherSel.value;
        try {
            const subject = await this.api('/admin/subjects', {
                method: 'POST',
                body: JSON.stringify(body)
            });
            document.getElementById('newSubjectName').value = '';
            document.getElementById('newSubjectDesc').value = '';
            document.getElementById('newSubjectQr').value = '';
            this.currentSubjectId = subject.id;
            await this.loadSubjects();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    // ---------- Docentes (solo superadmin) ----------

    async loadTeachers() {
        try {
            const data = await this.api('/admin/teachers');
            this.teacherNames = {};
            const box = document.getElementById('teachersTable');
            box.innerHTML = '';
            if (!data.teachers || data.teachers.length === 0) {
                box.innerHTML = '<p>No hay docentes registrados.</p>';
                return;
            }
            const table = document.createElement('table');
            table.className = 'grade-table';
            table.innerHTML = '<thead><tr><th>ID</th><th>Nombre</th><th>Token</th><th></th></tr></thead><tbody></tbody>';
            const tbody = table.querySelector('tbody');
            data.teachers.forEach(t => {
                this.teacherNames[t.id] = t.name;
                const row = document.createElement('tr');
                row.innerHTML = `
                    <td><code>${escapeHtml(t.id)}</code></td>
                    <td>${escapeHtml(t.name)}</td>
                    <td><code>${escapeHtml(t.token)}</code>
                        <button class="btn-copy" data-token="${escapeHtml(t.token)}">copiar</button></td>
                    <td><button class="btn-copy btn-danger" data-del-t="${escapeHtml(t.id)}" data-name="${escapeHtml(t.name)}">eliminar</button></td>`;
                tbody.appendChild(row);
            });
            box.appendChild(table);
            box.querySelectorAll('[data-token]').forEach(btn => {
                btn.addEventListener('click', () => {
                    navigator.clipboard.writeText(btn.dataset.token);
                    btn.textContent = 'copiado';
                    setTimeout(() => btn.textContent = 'copiar', 1500);
                });
            });
            box.querySelectorAll('[data-del-t]').forEach(btn => {
                btn.addEventListener('click', async () => {
                    if (!confirm(`¿Eliminar al docente ${btn.dataset.name}? Sus materias quedarán sin docente.`)) return;
                    try {
                        await this.api(`/admin/teachers/${encodeURIComponent(btn.dataset.delT)}`, { method: 'DELETE' });
                        await this.loadTeachers();
                        await this.loadTeacherOptions();
                        await this.loadSubjects();
                    } catch (error) {
                        alert(`Error: ${error.message}`);
                    }
                });
            });
        } catch (error) {
            console.error('Error cargando docentes:', error);
        }
    }

    async loadTeacherOptions() {
        try {
            const data = await this.api('/admin/teachers');
            const sel = document.getElementById('newSubjectTeacher');
            sel.innerHTML = '<option value="">— Sin docente —</option>';
            (data.teachers || []).forEach(t => {
                const opt = document.createElement('option');
                opt.value = t.id;
                opt.textContent = t.name;
                sel.appendChild(opt);
            });
            this.teacherNames = this.teacherNames || {};
            (data.teachers || []).forEach(t => { this.teacherNames[t.id] = t.name; });
            this.renderSubjectInfo();
        } catch (error) {
            console.error('Error cargando opciones de docente:', error);
        }
    }

    async addTeacher() {
        const name = document.getElementById('newTeacherName').value.trim();
        if (!name) { alert('Escribe el nombre del docente'); return; }
        try {
            const teacher = await this.api('/admin/teachers', {
                method: 'POST',
                body: JSON.stringify({ name })
            });
            document.getElementById('newTeacherName').value = '';
            const box = document.getElementById('newTeacherToken');
            box.style.display = 'block';
            box.innerHTML = `
                <strong>${escapeHtml(teacher.name)}</strong> creado. Token de acceso:<br>
                <code>${escapeHtml(teacher.token)}</code>
                <button class="btn-copy" id="copyNewTeacherToken">copiar token</button>`;
            document.getElementById('copyNewTeacherToken').addEventListener('click', (e) => {
                navigator.clipboard.writeText(teacher.token);
                e.target.textContent = 'copiado';
            });
            await this.loadTeachers();
            await this.loadTeacherOptions();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    // ---------- Exámenes ----------

    async loadExams() {
        this.exams = {};
        if (this.currentSubjectId) {
            try {
                const data = await this.api('/admin/exams');
                data.exams
                    .filter(e => e.subject_id === this.currentSubjectId)
                    .forEach(e => { this.exams[e.id] = e; });
            } catch (error) {
                alert(`Error cargando exámenes: ${error.message}`);
            }
        }
        if (!this.currentExamId || !this.exams[this.currentExamId]) {
            const active = Object.values(this.exams).find(e => e.active)
                || Object.values(this.exams).pop();
            this.currentExamId = active ? active.id : null;
        }
        this.renderExamContext();
        this.renderExamList();
        this.renderExamControls();
        this.renderQuestionsContext();
        this.refreshAll();
    }

    currentSubjectName() {
        const s = this.subjects[this.currentSubjectId];
        return s ? s.name : '—';
    }

    renderExamContext() {
        const el = document.getElementById('examContext');
        el.textContent = this.currentSubjectId
            ? `Materia: ${this.currentSubjectName()}`
            : 'Selecciona una materia en la sección Materias';
    }

    renderQuestionsContext() {
        const el = document.getElementById('questionsContext');
        if (!this.currentExamId) {
            el.textContent = 'Sin examen seleccionado — crea o elige uno en Exámenes';
            el.className = 'exam-context exam-context-empty';
            return;
        }
        const e = this.exams[this.currentExamId];
        el.textContent = `Materia: ${this.currentSubjectName()} · Examen: ${e ? e.title : this.currentExamId} [${e ? e.status : ''}]`;
        el.className = 'exam-context';
    }

    renderExamList() {
        const box = document.getElementById('examList');
        box.innerHTML = '';
        const exams = Object.values(this.exams);
        if (!this.currentSubjectId) {
            box.innerHTML = '<p class="empty-msg">Selecciona una materia primero.</p>';
            return;
        }
        if (exams.length === 0) {
            box.innerHTML = '<p class="empty-msg">Esta materia no tiene exámenes todavía.</p>';
            return;
        }
        exams.forEach(e => {
            const row = document.createElement('div');
            row.className = 'exam-row' + (e.id === this.currentExamId ? ' exam-row-active' : '');
            row.innerHTML = `
                <div class="exam-info">
                    <strong>${escapeHtml(e.title)}</strong>
                    <span class="exam-meta">${escapeHtml(e.status)}${e.active ? ' · activo' : ''}
                        ${e.opens_at ? ' · ' + fmtDate(e.opens_at) : ''}
                        ${e.closes_at ? ' → ' + fmtDate(e.closes_at) : ''}</span>
                </div>`;
            row.addEventListener('click', () => {
                this.currentExamId = e.id;
                this.renderExamList();
                this.renderExamControls();
                this.renderQuestionsContext();
                this.refreshAll();
            });
            box.appendChild(row);
        });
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
        if (!this.currentSubjectId) { alert('Selecciona una materia primero'); return; }
        const toEpoch = (id) => {
            const v = document.getElementById(id).value;
            return v ? new Date(v).getTime() / 1000 : null;
        };
        try {
            const exam = await this.api('/admin/exams', {
                method: 'POST',
                body: JSON.stringify({
                    subject_id: this.currentSubjectId,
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
        this.renderExamControls();
        if (this.currentExamId) {
            this.loadQuestions();
            this.loadOverview();
        } else {
            document.getElementById('questionsTable').innerHTML = '';
            document.getElementById('studentsTable').innerHTML = '';
        }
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

    async loadStudents() {
        try {
            const data = await fetch(`${API_URL}/students`, { headers: this.headers() });
            if (data.ok) {
                this.allStudents = await data.json();
            }
        } catch (error) {
            console.error('Error cargando estudiantes:', error);
        }
    }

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
            container.innerHTML = '<p>No hay estudiantes matriculados en esta materia.</p>';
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
                    <button class="btn-copy btn-qr" data-qr="${escapeHtml(s.id)}" title="Ver QR">QR</button>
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
        container.querySelectorAll('[data-qr]').forEach(btn => {
            btn.addEventListener('click', () =>
                this.openStudentQr(this.currentSubjectId, btn.dataset.qr));
        });
        container.querySelectorAll('[data-delete]').forEach(btn => {
            btn.addEventListener('click', () => this.deleteStudent(btn.dataset.delete, btn.dataset.name));
        });
    }

    async addStudent() {
        const input = document.getElementById('newStudentName');
        const name = input.value.trim();
        if (!name) { alert('Escribe el nombre del estudiante'); return; }
        const val = (id) => document.getElementById(id).value.trim() || null;
        try {
            const student = await this.api('/admin/students', {
                method: 'POST',
                body: JSON.stringify({
                    name,
                    first_name: val('newStudentFirst'),
                    last_name: val('newStudentLast'),
                    email: val('newStudentEmail'),
                })
            });
            input.value = '';
            ['newStudentFirst', 'newStudentLast', 'newStudentEmail']
                .forEach(id => document.getElementById(id).value = '');
            this.allStudents[student.id] = student.name;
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
            await this.loadSubjectStudents();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    async deleteStudent(id, name) {
        if (!confirm(`¿Eliminar a ${name} y todas sus respuestas?`)) return;
        try {
            await this.api(`/admin/students/${encodeURIComponent(id)}`, { method: 'DELETE' });
            delete this.allStudents[id];
            await this.loadOverview();
            await this.loadSubjectStudents();
        } catch (error) {
            alert(`Error: ${error.message}`);
        }
    }

    async showDetail(id) {
        this.showSection('estudiantes');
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
