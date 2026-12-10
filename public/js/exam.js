const examUser = JSON.parse(localStorage.getItem('user'));
const examToken = localStorage.getItem('token');
if (!examUser || !examToken || !['exam_section', 'admin'].includes((examUser.role || '').toLowerCase())) {
    window.location.href = 'index.html';
}

const isExamOfficer = (examUser?.role || '').toLowerCase() === 'exam_section';
let currentYearId = null;
let currentYearObj = null;
let branchesList = [];
let examStudentsCache = [];
let examSearchTimer = null;

function esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function showExamToast(msg, type = 'info') {
    const c = document.getElementById('examToast');
    const el = document.createElement('div');
    const bg = type === 'success' ? '#dcfce7' : type === 'error' ? '#fee2e2' : '#eff6ff';
    const col = type === 'success' ? '#166534' : type === 'error' ? '#991b1b' : '#1e40af';
    el.style.cssText = `background:${bg};color:${col};padding:12px 16px;border-radius:10px;font-size:0.86rem;font-weight:600;box-shadow:0 4px 12px rgba(0,0,0,0.12);max-width:400px;`;
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => el.remove(), 4500);
}

function toggleExamDark() {
    const dark = document.documentElement.getAttribute('data-theme') === 'dark';
    const next = dark ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('examTheme', next);
    document.getElementById('examDarkIcon').className = next === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
    document.getElementById('examDarkLabel').textContent = next === 'dark' ? 'Light Mode' : 'Dark Mode';
}

function logout() {
    localStorage.clear();
    window.location.href = 'index.html';
}

document.addEventListener('DOMContentLoaded', async () => {
    const saved = localStorage.getItem('examTheme') || 'light';
    document.documentElement.setAttribute('data-theme', saved);
    if (saved === 'dark') {
        document.getElementById('examDarkIcon').className = 'fas fa-sun';
        document.getElementById('examDarkLabel').textContent = 'Light Mode';
    }
    document.getElementById('examUserName').textContent = examUser.full_name || 'Exam Officer';
    if (!isExamOfficer) {
        document.getElementById('btnOpenCsvModal')?.classList.add('hidden');
    }
    await loadBranches();
    await loadExamFolders();
});

async function loadBranches() {
    try {
        const res = await authenticatedFetch('/branches');
        const json = await safeJson(res);
        branchesList = Array.isArray(json.data) ? json.data : [];
        const filterSel = document.getElementById('examBranchFilter');
        const inspSel = document.getElementById('inspBranch');
        if (filterSel) {
            filterSel.innerHTML = '<option value="">All Branches</option>' +
                branchesList.map(b => `<option value="${b.id}">${esc(b.code)} – ${esc(b.name)}</option>`).join('');
        }
        if (inspSel) {
            inspSel.innerHTML = branchesList.map(b => `<option value="${b.id}">${esc(b.code)} – ${esc(b.name)}</option>`).join('');
        }
    } catch (_) {}
}

async function loadExamFolders() {
    const grid = document.getElementById('examFoldersGrid');
    grid.innerHTML = '<div class="loading-state"><i class="fas fa-spinner fa-spin fa-2x"></i></div>';
    try {
        const res = await authenticatedFetch('/academic-years');
        const json = await safeJson(res);
        const years = Array.isArray(json.data) ? json.data : [];
        if (!years.length) {
            grid.innerHTML = '<div class="empty-state">No Academic Years found. Ask Placement Admin to create one.</div>';
            return;
        }
        grid.innerHTML = years.map(y => `
            <div class="year-folder-card ${y.is_active ? 'active-year' : ''}" onclick="openYearFolder('${y.id}', '${esc(y.label)}', ${y.is_active})">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                    <i class="fas fa-folder fa-2x" style="color:${y.is_active ? 'var(--primary)' : '#f59e0b'};"></i>
                    ${y.is_active ? '<span class="tag">Active Year</span>' : '<span class="tag" style="background:#f1f5f9;color:#64748b;border-color:#cbd5e1;">Archive</span>'}
                </div>
                <h3 style="font-size:1.25rem;margin-bottom:6px;">AY ${esc(y.label)}</h3>
                <div style="font-size:0.85rem;color:var(--text-muted);display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px;">
                    <span><i class="fas fa-users"></i> Total: <b>${y.total_students}</b></span>
                    <span style="color:#16a34a;"><i class="fas fa-check-circle"></i> Verified: <b>${y.verified_count}</b></span>
                    <span style="color:#d97706;"><i class="fas fa-clock"></i> Pending: <b>${y.pending_count}</b></span>
                    <span style="color:#dc2626;"><i class="fas fa-times-circle"></i> Rejected: <b>${y.rejected_count}</b></span>
                </div>
            </div>
        `).join('');
    } catch (e) {
        grid.innerHTML = '<div class="empty-state" style="color:#ef4444;">Failed to load academic year folders.</div>';
    }
}

function showFolderDirectory() {
    document.getElementById('view-workspace').classList.add('hidden');
    document.getElementById('view-folders').classList.remove('hidden');
    loadExamFolders();
}

function openYearFolder(yearId, label, isActive) {
    currentYearId = yearId;
    currentYearObj = { id: yearId, label, is_active: isActive };
    document.getElementById('view-folders').classList.add('hidden');
    document.getElementById('view-workspace').classList.remove('hidden');
    document.getElementById('workspaceYearTitle').textContent = `AY ${label}`;
    const badge = document.getElementById('workspaceActiveBadge');
    if (isActive) badge.classList.remove('hidden'); else badge.classList.add('hidden');
    loadExamStudents();
}

function loadExamStudentsDebounced() {
    clearTimeout(examSearchTimer);
    examSearchTimer = setTimeout(loadExamStudents, 250);
}

async function loadExamStudents() {
    if (!currentYearId) return;
    const tbody = document.getElementById('examStudentRows');
    tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;padding:2rem;"><i class="fas fa-spinner fa-spin fa-2x"></i></td></tr>';

    const params = new URLSearchParams({ academic_year_id: currentYearId });
    const branch = document.getElementById('examBranchFilter').value;
    const studyYr = document.getElementById('examYearFilter').value;
    const dse = document.getElementById('examDseFilter').value;
    const st = document.getElementById('examStatusFilter').value;
    const atkt = document.getElementById('examAtktFilter').value;
    const q = document.getElementById('examSearch').value.trim();

    if (branch) params.append('branch_id', branch);
    if (studyYr) params.append('study_year', studyYr);
    if (dse) params.append('is_dse', dse);
    if (st) params.append('verification_status', st);
    if (atkt) params.append('atkt_filter', atkt);
    if (q) params.append('q', q);

    try {
        const res = await authenticatedFetch(`/exam/students?${params.toString()}`);
        const json = await safeJson(res);
        examStudentsCache = Array.isArray(json.data) ? json.data : [];
        document.getElementById('examQueueStats').textContent = `${examStudentsCache.length} student record(s) in view`;

        if (!examStudentsCache.length) {
            tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;padding:2.5rem;color:var(--text-muted);">No matching student records found.</td></tr>';
            return;
        }

        tbody.innerHTML = examStudentsCache.map(s => {
            const secMark = s.is_dse ? (s.diploma_pct != null ? `${s.diploma_pct}% (Dip)` : '—') : (s.twelfth_pct != null ? `${s.twelfth_pct}% (12th)` : '—');
            const stCls = s.verification_status === 'Verified' ? 'st-verified' : s.verification_status === 'Rejected' ? 'st-rejected' : 'st-pending';
            const stIcon = s.verification_status === 'Verified' ? 'fa-lock' : s.verification_status === 'Rejected' ? 'fa-times-circle' : 'fa-clock';
            return `
            <tr>
                <td>
                    <strong>${esc(s.full_name)}</strong>
                    <div style="font-size:0.78rem;color:var(--text-muted);">${esc(s.email)} ${s.roll_number ? '• ' + esc(s.roll_number) : ''}</div>
                </td>
                <td>${esc(s.branch_code || '—')} • Yr ${s.study_year}</td>
                <td>${s.is_dse ? '<span class="tag">DSE</span>' : 'Regular'}</td>
                <td>${s.tenth_pct != null ? s.tenth_pct + '%' : '—'}</td>
                <td>${secMark}</td>
                <td><b>${s.aggregate_pct != null ? s.aggregate_pct + '%' : '—'}</b></td>
                <td>${s.cgpa != null ? s.cgpa : '—'}</td>
                <td>${s.active_atkt_count != null ? s.active_atkt_count : '<span style="color:#94a3b8;">Unset</span>'}</td>
                <td>
                    <span class="status-pill ${stCls}"><i class="fas ${stIcon}"></i> ${esc(s.verification_status)}</span>
                    ${s.exam_remark ? `<div style="font-size:0.74rem;color:var(--text-muted);max-width:160px;">${esc(s.exam_remark)}</div>` : ''}
                </td>
                <td>
                    <button class="btn btn-outline" style="padding:5px 10px;font-size:0.8rem;" onclick="openInspectModal('${s.record_id}')">
                        <i class="fas fa-edit"></i> Inspect
                    </button>
                </td>
            </tr>`;
        }).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;color:#ef4444;">Failed to load student queue.</td></tr>';
    }
}

function toggleInspectDse() {
    const isDse = document.getElementById('inspIsDse').value === 'true';
    document.getElementById('inspTwelfthWrap').classList.toggle('hidden', isDse);
    document.getElementById('inspDiplomaWrap').classList.toggle('hidden', !isDse);
}

function openInspectModal(recordId) {
    const s = examStudentsCache.find(r => r.record_id === recordId);
    if (!s) return;

    document.getElementById('inspRecordId').value = s.record_id;
    document.getElementById('inspStudentMeta').textContent = `${s.full_name} (${s.email}) — Current Status: ${s.verification_status}${s.marks_locked ? ' [Locked]' : ''}`;
    document.getElementById('inspRollNo').value = s.roll_number || '';
    if (s.branch_id) document.getElementById('inspBranch').value = s.branch_id;
    document.getElementById('inspStudyYear').value = s.study_year || 4;
    document.getElementById('inspIsDse').value = s.is_dse ? 'true' : 'false';
    toggleInspectDse();

    document.getElementById('inspTenth').value = s.tenth_pct ?? '';
    document.getElementById('inspTwelfth').value = s.twelfth_pct ?? '';
    document.getElementById('inspDiploma').value = s.diploma_pct ?? '';
    document.getElementById('inspAggregate').value = s.aggregate_pct ?? '';
    document.getElementById('inspCgpa').value = s.cgpa ?? '';
    document.getElementById('inspAtkt').value = s.active_atkt_count ?? '';
    document.getElementById('inspBatch').value = s.batch_year ?? '';
    document.getElementById('inspRemark').value = s.exam_remark || '';

    const btns = document.getElementById('inspActionBtns');
    if (!isExamOfficer) {
        btns.innerHTML = '<p style="color:#d97706;font-size:0.85rem;">Read-only view: Only Exam Section officers can verify, reject, or unlock marks.</p>';
    }

    document.getElementById('inspectModal').classList.remove('hidden');
}

function closeInspectModal() {
    document.getElementById('inspectModal').classList.add('hidden');
}

async function submitExamAction(action) {
    const recordId = document.getElementById('inspRecordId').value;
    const isDse = document.getElementById('inspIsDse').value === 'true';
    const numOrNull = id => {
        const v = document.getElementById(id).value;
        return v === '' ? null : parseFloat(v);
    };
    const intOrNull = id => {
        const v = document.getElementById(id).value;
        return v === '' ? null : parseInt(v, 10);
    };

    const payload = {
        action,
        remark: document.getElementById('inspRemark').value.trim() || null,
        roll_number: document.getElementById('inspRollNo').value.trim() || null,
        branch_id: document.getElementById('inspBranch').value || null,
        study_year: parseInt(document.getElementById('inspStudyYear').value, 10),
        is_dse: isDse,
        tenth_pct: numOrNull('inspTenth'),
        twelfth_pct: isDse ? null : numOrNull('inspTwelfth'),
        diploma_pct: isDse ? numOrNull('inspDiploma') : null,
        aggregate_pct: numOrNull('inspAggregate'),
        cgpa: numOrNull('inspCgpa'),
        active_atkt_count: intOrNull('inspAtkt'),
        batch_year: intOrNull('inspBatch'),
    };

    try {
        const res = await authenticatedFetch(`/exam/students/${recordId}/verify`, {
            method: 'PUT',
            body: JSON.stringify(payload),
        });
        const json = await safeJson(res);
        if (res.ok) {
            showExamToast(json.message || 'Updated successfully.', 'success');
            closeInspectModal();
            loadExamStudents();
        } else {
            showExamToast(getErrorMessage(json, 'Action failed.'), 'error');
        }
    } catch (e) {
        showExamToast('Server error.', 'error');
    }
}

function openCsvModal() {
    document.getElementById('examCsvErrors').classList.add('hidden');
    document.getElementById('examCsvFile').value = '';
    document.getElementById('csvModal').classList.remove('hidden');
}

function closeCsvModal() {
    document.getElementById('csvModal').classList.add('hidden');
}

async function uploadExamCsv() {
    const fileInput = document.getElementById('examCsvFile');
    const file = fileInput.files[0];
    if (!file) { showExamToast('Please choose a CSV file.', 'error'); return; }

    const verifyLock = document.getElementById('examCsvVerifyLock').checked;
    const formData = new FormData();
    formData.append('file', file);

    const errBox = document.getElementById('examCsvErrors');
    errBox.classList.add('hidden');

    try {
        const res = await authenticatedFetch(`/exam/students/import-csv?academic_year_id=${currentYearId}&verify_and_lock=${verifyLock}`, {
            method: 'POST',
            body: formData,
        });
        const json = await safeJson(res);
        if (res.ok) {
            showExamToast(json.message || 'CSV imported!', 'success');
            closeCsvModal();
            loadExamStudents();
        } else {
            if (json.detail && Array.isArray(json.detail.errors)) {
                errBox.innerHTML = `<strong>${esc(json.detail.message)}</strong><ul style="margin:6px 0 0 18px;">` +
                    json.detail.errors.map(er => `<li>Row ${er.row_number} (${esc(er.email)}): ${esc(er.error_message)}</li>`).join('') +
                    '</ul>';
                errBox.classList.remove('hidden');
            } else {
                showExamToast(getErrorMessage(json, 'CSV import failed.'), 'error');
            }
        }
    } catch (e) {
        showExamToast('Network error during CSV import.', 'error');
    }
}
