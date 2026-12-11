// Panel del profesor - KODEX
// Misma lógica de API_URL que app.js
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
        this.init();
    }

    init() {
        this.setupEventListeners();
        if (this.token) {
            this.enterDashboard();
            this.loadOverview();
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
        document.getElementById('addStudentBtn').addEventListener('click', () => this.addStudent());
        document.getElementById('closeDetailBtn').addEventListener('click', () => {
            document.getElementById('detailSection').style.display = 'none';
        });
    }

    headers(token) {
        return { 'X-Admin-Token': token || this.token, 'Content-Type': 'application/json' };
    }

    async login() {
        const token = document.getElementById('adminToken').value.trim();
        if (!token) return;
        const btn = document.getElementById('loginBtn');
        btn.disabled = true;
        btn.textContent = 'Verificando...';
        try {
            const response = await fetch(`${API_URL}/admin/overview`, { headers: this.headers(token) });
            if (response.status === 403) throw new Error('Token de administrador inválido');
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            this.token = token;
            sessionStorage.setItem(SESSION_KEY, token);
            this.enterDashboard();
            await this.loadOverview();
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

    async api(path, options = {}) {
        const response = await fetch(`${API_URL}${path}`, {
            ...options,
            headers: { ...this.headers(), ...(options.headers || {}) }
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
        return data;
    }

    async loadOverview() {
        try {
            const data = await this.api('/admin/overview');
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
        if (!name) {
            alert('Escribe el nombre del estudiante');
            return;
        }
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
            const data = await this.api(`/admin/students/${encodeURIComponent(id)}`);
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
                        : `<input type="number" min="0" max="${a.points}" step="0.5" value="0" data-grade-qid="${escapeHtml(a.question_id)}" data-grade-sid="${escapeHtml(data.id)}" data-grade-max="${a.points}" style="width:70px"> <button class="btn-copy" data-save-grade="${escapeHtml(a.question_id)}">guardar</button>`;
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
