const examUser = JSON.parse(localStorage.getItem('user'));
const examToken = localStorage.getItem('token');
if (!examUser || !examToken || !['exam_section', 'admin'].includes((examUser.role || '').toLowerCase())) {
    window.location.href = 'index.html';
}

const isExamOfficer = (examUser?.role || '').toLowerCase() === 'exam_section';
let currentYearId = null;
let currentYearObj = null;
let examYearsCache = [];
let branchesList = [];
let examStudentsCache = [];
let examPriorityCache = [];
let selectedExamRecordIds = new Set();
let examSearchTimer = null;
let examCurrentPage = 1;
const examPageSize = 50;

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
    const bg = type === 'success' ? 'var(--ok-bg)' : type === 'error' ? 'var(--danger-bg)' : 'var(--info-bg)';
    const bd = type === 'success' ? 'var(--ok-border)' : type === 'error' ? 'var(--danger-border)' : 'var(--info-border)';
    const col = type === 'success' ? 'var(--ok-text)' : type === 'error' ? 'var(--danger-text)' : 'var(--info-text)';
    el.style.cssText = `background:${bg};color:${col};border:1px solid ${bd};padding:12px 16px;border-radius:10px;font-size:var(--type-secondary);font-weight:600;box-shadow:var(--shadow-md);max-width:min(400px, calc(100vw - 24px));`;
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
    logoutWithRevocation();
}

document.addEventListener('DOMContentLoaded', async () => {
    const saved = localStorage.getItem('examTheme') || 'light';
    document.documentElement.setAttribute('data-theme', saved);
    if (saved === 'dark') {
        document.getElementById('examDarkIcon').className = 'fas fa-sun';
        document.getElementById('examDarkLabel').textContent = 'Light Mode';
    }
    document.getElementById('examUserName').textContent = examUser.full_name || 'Exam Officer';
    checkMustChangePassword();
    if (!isExamOfficer) {
        document.getElementById('btnOpenCsvModal')?.classList.add('hidden');
        document.getElementById('examBulkBar')?.classList.add('hidden');
    }
    await loadBranches();
    await loadExamYearsBoot();
});

async function loadBranches() {
    try {
        const res = await authenticatedFetch('/branches');
        const json = await safeJson(res);
        branchesList = Array.isArray(json.data) ? json.data : [];
        const options = '<option value="">All Branches</option>' +
            branchesList.map(b => `<option value="${b.id}">${esc(b.code)} – ${esc(b.name)}</option>`).join('');
        const filterSel = document.getElementById('examBranchFilter');
        const ledgerSel = document.getElementById('ledgerBranchFilter');
        const inspSel = document.getElementById('inspBranch');
        if (filterSel) filterSel.innerHTML = options;
        if (ledgerSel) ledgerSel.innerHTML = options;
        if (inspSel) {
            inspSel.innerHTML = branchesList.map(b => `<option value="${b.id}">${esc(b.code)} – ${esc(b.name)}</option>`).join('');
        }
    } catch (_) {}
}

async function loadExamYearsBoot() {
    try {
        const res = await authenticatedFetch('/academic-years');
        const json = await safeJson(res);
        examYearsCache = Array.isArray(json.data) ? json.data : [];
        const sel = document.getElementById('examGlobalYearSelect');
        if (sel) {
            sel.innerHTML = examYearsCache.map(y =>
                `<option value="${y.id}">AY ${esc(y.label)}${y.is_active ? ' (Active)' : ''}</option>`
            ).join('');
        }
        const active = examYearsCache.find(y => y.is_active) || examYearsCache[0];
        if (active) {
            currentYearId = active.id;
            currentYearObj = active;
            if (sel) sel.value = active.id;
            updateYearPills();
            await loadExamOverview();
        }
        renderExamFoldersGrid();
    } catch (_) {
        showExamToast('Failed to load Academic Years.', 'error');
    }
}

function updateYearPills() {
    const label = currentYearObj ? `AY ${currentYearObj.label}` : '';
    const isAct = Boolean(currentYearObj && currentYearObj.is_active);
    const activeBadge = document.getElementById('workspaceActiveBadge');
    const ovPill = document.getElementById('ovYearPill');
    const wsTitle = document.getElementById('workspaceYearTitle');
    if (activeBadge) activeBadge.classList.toggle('hidden', !isAct);
    if (ovPill) ovPill.textContent = label;
    if (wsTitle) wsTitle.textContent = label;
}

async function onExamYearSelect() {
    const sel = document.getElementById('examGlobalYearSelect');
    const chosen = examYearsCache.find(y => y.id === sel.value);
    if (!chosen) return;
    currentYearId = chosen.id;
    currentYearObj = chosen;
    selectedExamRecordIds.clear();
    updateExamSelectedLabel();
    updateYearPills();
    await loadExamOverview();
    if (!document.getElementById('etab-queue').classList.contains('hidden')) await loadExamStudents(1);
    if (!document.getElementById('etab-audit').classList.contains('hidden')) await loadExamAuditLogs();
}

function switchExamTab(tab, opts = {}) {
    ['overview', 'queue', 'ledger', 'folders', 'audit'].forEach(t => {
        document.getElementById('etab-' + t)?.classList.toggle('hidden', t !== tab);
        const link = document.getElementById('enav-' + t);
        link?.classList.toggle('active', t === tab);
        const button = link?.querySelector('button');
        if (t === tab) button?.setAttribute('aria-current', 'page');
        else button?.removeAttribute('aria-current');
    });
    if (tab === 'overview') loadExamOverview();
    if (tab === 'queue') {
        if (opts.status !== undefined) document.getElementById('examStatusFilter').value = opts.status;
        if (opts.branch_id !== undefined) document.getElementById('examBranchFilter').value = opts.branch_id;
        loadExamStudents(1);
    }
    if (tab === 'folders') loadExamFolders();
    if (tab === 'audit') loadExamAuditLogs();
}

async function loadExamOverview() {
    if (!currentYearId) return;
    try {
        const res = await authenticatedFetch(`/exam/overview?academic_year_id=${currentYearId}`);
        const json = await safeJson(res);
        const t = json.totals || {};
        const branches = Array.isArray(json.branches) ? json.branches : [];
        examPriorityCache = Array.isArray(json.priority_queue) ? json.priority_queue : [];

        document.getElementById('ovTotalStu').textContent = t.total_students ?? 0;
        document.getElementById('ovPendingStu').textContent = t.pending_count ?? 0;
        document.getElementById('ovVerifiedStu').textContent = t.verified_count ?? 0;
        document.getElementById('ovRiskStu').textContent = `${t.rejected_count ?? 0} / ${t.with_atkt_count ?? 0}`;

        const pBadge = document.getElementById('examPendingBadge');
        if (pBadge) {
            const pend = t.pending_count || 0;
            pBadge.textContent = pend;
            pBadge.classList.toggle('hidden', pend <= 0);
        }

        const pct = t.total_students ? Math.round((t.verified_count / t.total_students) * 100) : 0;
        document.getElementById('ovProgressBar').style.width = `${pct}%`;
        document.getElementById('ovMetaSummary').textContent =
            `${pct}% verified (${t.locked_count || 0} locked) · Avg CGPA: ${t.avg_cgpa ?? '—'} · Avg Agg: ${t.avg_aggregate_pct != null ? t.avg_aggregate_pct + '%' : '—'} · DSE: ${t.dse_count || 0} · 0 ATKT: ${t.zero_atkt_count || 0}`;

        const bRows = document.getElementById('ovBranchRows');
        bRows.innerHTML = branches.length ? branches.map(b => `
            <tr>
                <td><strong>${esc(b.branch_code)}</strong><div style="font-size:var(--type-secondary);color:var(--text-muted);">${esc(b.branch_name)}</div></td>
                <td><b>${b.total}</b></td>
                <td><span style="color:var(--ok-text);font-weight:600;">${b.verified}</span></td>
                <td><span style="color:var(--warn-text);font-weight:700;">${b.pending}</span></td>
                <td><span style="color:var(--danger-text);font-weight:600;">${b.rejected}</span></td>
                <td>${b.atkt_count}</td>
                <td>${b.avg_cgpa ?? '—'}</td>
                <td>
                    <button class="btn btn-outline" style="padding:4px 9px;font-size:var(--type-secondary);" onclick="switchExamTab('queue', {branch_id:'${esc(b.branch_id)}', status:''})">
                        Queue →
                    </button>
                </td>
            </tr>`).join('') : '<tr><td colspan="8" style="text-align:center;padding:2rem;color:var(--text-muted);">No enrolled records yet for this Academic Year.</td></tr>';

        const pq = document.getElementById('ovPriorityList');
        pq.innerHTML = examPriorityCache.length ? examPriorityCache.map(s => {
            const stCls = s.verification_status === 'Rejected' ? 'st-rejected' : 'st-pending';
            return `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 0;border-bottom:1px solid var(--border-light);flex-wrap:wrap;">
                <div style="min-width:0;flex:1;">
                    <div style="font-weight:600;font-size:var(--type-secondary);">${esc(s.full_name)} <span class="badge-neutral" style="margin-left:4px;">${esc(s.branch_code)} • Yr ${s.study_year}</span></div>
                    <div style="font-size:var(--type-secondary);color:var(--text-muted);">${esc(s.email)} ${s.aggregate_pct != null ? `· Agg ${s.aggregate_pct}%` : '· Marks Missing'}</div>
                </div>
                <div style="display:flex;align-items:center;gap:6px;">
                    <span class="status-pill ${stCls}">${esc(s.verification_status)}</span>
                    <button class="btn btn-outline" style="padding:4px 10px;font-size:var(--type-secondary);" onclick="openInspectModal('${s.record_id}')">Inspect</button>
                </div>
            </div>`;
        }).join('') : '<div style="text-align:center;padding:2rem;color:var(--ok-text);font-weight:600;"><i class="fas fa-check-circle"></i> All student marks verified for this Academic Year!</div>';
    } catch (_) {
        showExamToast('Failed to load Exam Section overview.', 'error');
    }
}

async function loadExamFolders() {
    const grid = document.getElementById('examFoldersGrid');
    if (grid) grid.innerHTML = '<div class="loading-state"><i class="fas fa-spinner fa-spin fa-2x"></i></div>';
    try {
        const res = await authenticatedFetch('/academic-years');
        const json = await safeJson(res);
        examYearsCache = Array.isArray(json.data) ? json.data : [];
        renderExamFoldersGrid();
    } catch (_) {
        if (grid) grid.innerHTML = '<div class="empty-state" style="color:var(--danger-text);">Failed to load academic year folders.</div>';
    }
}

function renderExamFoldersGrid() {
    const grid = document.getElementById('examFoldersGrid');
    if (!grid) return;
    if (!examYearsCache.length) {
        grid.innerHTML = '<div class="empty-state">No Academic Years found. Ask Placement Admin to create one.</div>';
        return;
    }
    grid.innerHTML = examYearsCache.map(y => `
        <div class="year-folder-card ${y.is_active ? 'active-year' : ''}" onclick="openYearFolder('${y.id}', '${esc(y.label)}', ${y.is_active})">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <i class="fas fa-folder fa-2x" style="color:${y.is_active ? 'var(--primary)' : 'var(--accent)'};"></i>
                ${y.is_active ? '<span class="tag">Active Year</span>' : '<span class="badge-neutral">Archive</span>'}
            </div>
            <h3 style="font-size:1.25rem;margin-bottom:6px;">AY ${esc(y.label)}</h3>
            <div style="font-size:var(--type-secondary);color:var(--text-muted);display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px;">
                <span><i class="fas fa-users"></i> Total: <b>${y.total_students}</b></span>
                <span style="color:var(--ok-text);"><i class="fas fa-check-circle"></i> Verified: <b>${y.verified_count}</b></span>
                <span style="color:var(--warn-text);"><i class="fas fa-clock"></i> Pending: <b>${y.pending_count}</b></span>
                <span style="color:var(--danger-text);"><i class="fas fa-times-circle"></i> Rejected: <b>${y.rejected_count}</b></span>
            </div>
        </div>
    `).join('');
}

function openYearFolder(yearId, label, isActive) {
    currentYearId = yearId;
    currentYearObj = examYearsCache.find(y => y.id === yearId) || { id: yearId, label, is_active: isActive };
    const sel = document.getElementById('examGlobalYearSelect');
    if (sel) sel.value = yearId;
    selectedExamRecordIds.clear();
    updateExamSelectedLabel();
    updateYearPills();
    switchExamTab('queue');
}

function applyQueuePreset(preset) {
    document.getElementById('examSearch').value = '';
    document.getElementById('examBranchFilter').value = '';
    document.getElementById('examYearFilter').value = '';
    document.getElementById('examDseFilter').value = preset === 'dse' ? 'true' : '';
    document.getElementById('examAtktFilter').value = preset === 'atkt' ? 'carrying' : '';
    document.getElementById('examStatusFilter').value = ['Pending', 'Verified', 'Rejected'].includes(preset) ? preset : '';
    loadExamStudents(1);
}

function loadExamStudentsDebounced() {
    clearTimeout(examSearchTimer);
    examSearchTimer = setTimeout(() => loadExamStudents(1), 250);
}

function toggleSelectAllExam(checked) {
    document.querySelectorAll('.exam-rec-check').forEach(cb => {
        cb.checked = checked;
        if (checked) selectedExamRecordIds.add(cb.value);
        else selectedExamRecordIds.delete(cb.value);
    });
    updateExamSelectedLabel();
}

function toggleExamCheck(rid, checked) {
    if (checked) selectedExamRecordIds.add(rid);
    else selectedExamRecordIds.delete(rid);
    updateExamSelectedLabel();
}

function updateExamSelectedLabel() {
    const lbl = document.getElementById('examSelectedCount');
    if (lbl) lbl.textContent = `${selectedExamRecordIds.size} selected`;
}

async function loadExamStudents(page = 1) {
    if (!currentYearId) return;
    examCurrentPage = page;
    const tbody = document.getElementById('examStudentRows');
    const summary = document.getElementById('examQueueStats');
    const pBar = document.getElementById('examPaginationBar');
    summary.textContent = 'Loading student records…';
    pBar.replaceChildren();
    tbody.innerHTML = '<tr><td colspan="11" class="workflow-state"><p>Loading student records…</p></td></tr>';

    const params = new URLSearchParams({
        academic_year_id: currentYearId,
        page: String(examCurrentPage),
        page_size: String(examPageSize),
    });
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
        if (!res.ok) throw new Error('Could not load student records.');
        const json = await safeJson(res);
        examStudentsCache = Array.isArray(json.data) ? json.data : [];
        const total = json.total ?? examStudentsCache.length;
        const totalPages = json.total_pages ?? 1;
        summary.textContent = `${total} student record${total === 1 ? '' : 's'}`;
        if (pBar) {
            pBar.innerHTML = `
                <span>Page ${examCurrentPage} of ${totalPages}</span>
                <div class="workflow-actions">
                    <button class="btn btn-outline" ${examCurrentPage <= 1 ? 'disabled' : ''} onclick="loadExamStudents(${examCurrentPage - 1})">Previous</button>
                    <button class="btn btn-outline" ${examCurrentPage >= totalPages ? 'disabled' : ''} onclick="loadExamStudents(${examCurrentPage + 1})">Next</button>
                </div>`;
        }

        if (!examStudentsCache.length) {
            tbody.innerHTML = '<tr><td colspan="11" class="workflow-state"><p>No student records match these filters.</p></td></tr>';
            return;
        }

        tbody.innerHTML = examStudentsCache.map(s => {
            const secMark = s.is_dse ? (s.diploma_pct != null ? `${s.diploma_pct}% (Dip)` : '—') : (s.twelfth_pct != null ? `${s.twelfth_pct}% (12th)` : '—');
            const stCls = s.verification_status === 'Verified' ? 'status-positive' : s.verification_status === 'Rejected' ? 'status-negative' : 'status-pending';
            const checkedAttr = selectedExamRecordIds.has(s.record_id) ? 'checked' : '';
            return `
            <tr>
                <td class="row-select"><input type="checkbox" class="exam-rec-check" aria-label="Select ${esc(s.full_name)}" value="${s.record_id}" ${checkedAttr} onchange="toggleExamCheck('${s.record_id}', this.checked)"></td>
                <td>
                    <strong>${esc(s.full_name)}</strong>
                    <div class="record-meta">${esc(s.email)} ${s.roll_number ? '• ' + esc(s.roll_number) : ''}</div>
                </td>
                <td>${esc(s.branch_code || '—')} • Yr ${s.study_year}</td>
                <td>${s.is_dse ? 'DSE' : 'Regular'}</td>
                <td>${s.tenth_pct != null ? s.tenth_pct + '%' : '—'}</td>
                <td>${secMark}</td>
                <td><b>${s.aggregate_pct != null ? s.aggregate_pct + '%' : '—'}</b></td>
                <td>${s.cgpa != null ? s.cgpa : '—'}</td>
                <td>${s.active_atkt_count != null ? s.active_atkt_count : '<span style="color:var(--text-muted);">Unset</span>'}</td>
                <td>
                    <span class="record-status ${stCls}">${esc(s.verification_status)}</span>
                    ${s.exam_remark ? `<div class="record-meta">${esc(s.exam_remark)}</div>` : ''}
                </td>
                <td>
                    <div class="record-actions">
                        <button class="btn btn-outline" onclick="openInspectModal('${s.record_id}')">Inspect</button>
                    </div>
                </td>
            </tr>`;
        }).join('');
    } catch (_) {
        summary.textContent = '';
        tbody.innerHTML = '<tr><td colspan="11" class="workflow-state workflow-state-error" role="alert"><p>Could not load student records. Select Refresh to try again.</p></td></tr>';
    }
}

async function bulkVerifySelected() {
    if (!isExamOfficer) { showExamToast('Only Exam Section officers can bulk verify.', 'error'); return; }
    if (!selectedExamRecordIds.size) { showExamToast('Select at least one student record first.', 'error'); return; }
    if (!confirm(`Verify & Lock marks for ${selectedExamRecordIds.size} selected student(s)? Incomplete records will be skipped safely.`)) return;

    try {
        const res = await authenticatedFetch('/exam/students/bulk-verify', {
            method: 'POST',
            body: JSON.stringify({ record_ids: Array.from(selectedExamRecordIds), remark: 'Bulk verified & locked by Exam Section' }),
        });
        const json = await safeJson(res);
        if (res.ok) {
            showExamToast(json.message || 'Bulk verify completed.', json.skipped?.length ? 'info' : 'success');
            selectedExamRecordIds.clear();
            updateExamSelectedLabel();
            const sa = document.getElementById('examSelectAll');
            if (sa) sa.checked = false;
            await loadExamStudents(examCurrentPage);
            loadExamOverview();
        } else {
            showExamToast(getErrorMessage(json, 'Bulk verify failed.'), 'error');
        }
    } catch (_) {
        showExamToast('Server error during bulk verify.', 'error');
    }
}

function toggleInspectDse() {
    const isDse = document.getElementById('inspIsDse').value === 'true';
    document.getElementById('inspTwelfthWrap').classList.toggle('hidden', isDse);
    document.getElementById('inspDiplomaWrap').classList.toggle('hidden', !isDse);
}

function openInspectModal(recordId) {
    const s = examStudentsCache.find(r => r.record_id === recordId) || examPriorityCache.find(r => r.record_id === recordId);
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
    document.getElementById('inspCareerTrack').value = s.career_preference || 'Placement';
    document.getElementById('inspTrackReason').value = '';

    const btns = document.getElementById('inspActionBtns');
    if (!isExamOfficer) {
        btns.innerHTML = '<p style="color:var(--warn-text);font-size:var(--type-secondary);">Read-only view: Only Exam Section officers can verify, reject, or unlock marks.</p>';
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
            loadExamOverview();
            if (!document.getElementById('etab-queue').classList.contains('hidden')) {
                loadExamStudents(examCurrentPage);
            }
        } else {
            showExamToast(getErrorMessage(json, 'Action failed.'), 'error');
        }
    } catch (_) {
        showExamToast('Server error.', 'error');
    }
}

async function updateExamCareerTrack() {
    const recordId = document.getElementById('inspRecordId').value;
    const career_preference = document.getElementById('inspCareerTrack').value;
    const reason = document.getElementById('inspTrackReason').value.trim() || null;
    try {
        const res = await authenticatedFetch(`/exam/students/${recordId}/career-track`, {
            method: 'PUT',
            body: JSON.stringify({ career_preference, reason }),
        });
        const json = await safeJson(res);
        if (res.ok) {
            showExamToast(json.message || 'Career track updated.', 'success');
            closeInspectModal();
            loadExamOverview();
            if (!document.getElementById('etab-queue').classList.contains('hidden')) {
                loadExamStudents(examCurrentPage);
            }
        } else {
            showExamToast(getErrorMessage(json, 'Could not update career track.'), 'error');
        }
    } catch (_) {
        showExamToast('Server error updating career track.', 'error');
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

async function _doCsvImport(fileInputId, verifyCheckId, errBoxId, closeModalOnOk) {
    const fileInput = document.getElementById(fileInputId);
    const file = fileInput?.files?.[0];
    if (!file) { showExamToast('Please choose a CSV file.', 'error'); return; }

    const verifyLock = document.getElementById(verifyCheckId).checked;
    const formData = new FormData();
    formData.append('file', file);

    const errBox = document.getElementById(errBoxId);
    errBox.classList.add('hidden');

    try {
        const res = await authenticatedFetch(`/exam/students/import-csv?academic_year_id=${currentYearId}&verify_and_lock=${verifyLock}`, {
            method: 'POST',
            body: formData,
        });
        const json = await safeJson(res);
        if (res.ok) {
            showExamToast(json.message || 'CSV imported!', 'success');
            if (closeModalOnOk) closeCsvModal();
            else fileInput.value = '';
            loadExamOverview();
            if (!document.getElementById('etab-queue').classList.contains('hidden')) {
                loadExamStudents(1);
            }
        } else if (json.detail && Array.isArray(json.detail.errors)) {
            errBox.innerHTML = `<strong>${esc(json.detail.message)}</strong><ul style="margin:6px 0 0 18px;">` +
                json.detail.errors.map(er => `<li>Row ${er.row_number} (${esc(er.email)}): ${esc(er.error_message)}</li>`).join('') +
                '</ul>';
            errBox.classList.remove('hidden');
        } else {
            showExamToast(getErrorMessage(json, 'CSV import failed.'), 'error');
        }
    } catch (_) {
        showExamToast('Network error during CSV import.', 'error');
    }
}

function uploadExamCsv() {
    return _doCsvImport('examCsvFile', 'examCsvVerifyLock', 'examCsvErrors', true);
}

function uploadExamCsvFromTab() {
    return _doCsvImport('ledgerCsvFile', 'ledgerCsvVerifyLock', 'ledgerCsvErrors', false);
}

function downloadSampleExamTemplate() {
    const sample = 'email,roll_number,is_dse,tenth_pct,twelfth_pct,diploma_pct,aggregate_pct,cgpa,active_atkt_count\n' +
        'student1@college.edu,COMP2027-001,false,88.40,84.20,,76.50,8.35,0\n' +
        'dse.student@college.edu,COMP2027-D01,true,85.00,,89.50,79.20,8.60,0\n';
    const blob = new Blob([sample], { type: 'text/csv;charset=utf-8;' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'exam_marks_import_template.csv';
    a.click();
    URL.revokeObjectURL(a.href);
}

async function exportExamCsv(fromQueue) {
    if (!currentYearId) return;
    const params = new URLSearchParams({ academic_year_id: currentYearId });
    const branchId = document.getElementById(fromQueue ? 'examBranchFilter' : 'ledgerBranchFilter')?.value || '';
    const statusVal = document.getElementById(fromQueue ? 'examStatusFilter' : 'ledgerStatusFilter')?.value || '';
    if (branchId) params.append('branch_id', branchId);
    if (statusVal) params.append('verification_status', statusVal);

    try {
        const res = await authenticatedFetch(`/exam/export-csv?${params.toString()}`);
        if (!res.ok) { showExamToast('Failed to export Exam CSV.', 'error'); return; }
        const blob = await res.blob();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `exam_ledger_${currentYearObj?.label || 'export'}.csv`;
        a.click();
        URL.revokeObjectURL(a.href);
        showExamToast('Official Exam Ledger CSV downloaded.', 'success');
    } catch (_) {
        showExamToast('Export failed.', 'error');
    }
}

async function loadExamAuditLogs() {
    if (!currentYearId) return;
    const tbody = document.getElementById('examAuditRows');
    if (tbody) tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;padding:2rem;"><i class="fas fa-spinner fa-spin fa-2x"></i></td></tr>';
    try {
        const res = await authenticatedFetch(`/exam/audit-logs?academic_year_id=${currentYearId}`);
        const json = await safeJson(res);
        const rows = Array.isArray(json.data) ? json.data : [];
        tbody.innerHTML = rows.length ? rows.map(l => `
            <tr>
                <td style="font-size:var(--type-secondary);">${l.created_at ? new Date(l.created_at).toLocaleString('en-IN') : '—'}</td>
                <td><strong>${esc(l.actor_name)}</strong><div style="font-size:var(--type-secondary);color:var(--text-muted);">${esc(l.actor_email)}</div></td>
                <td><span class="tag">${esc(l.action)}</span></td>
                <td>${esc(l.entity_type)}</td>
                <td style="font-size:var(--type-secondary);">${esc(l.reason || JSON.stringify(l.new_values || {}))}</td>
            </tr>`).join('')
            : '<tr><td colspan="5" style="text-align:center;padding:2rem;color:var(--text-muted);">No Exam Section audit events recorded for this year yet.</td></tr>';
    } catch (_) {
        if (tbody) tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--danger-text);">Failed to load audit trail.</td></tr>';
    }
}
