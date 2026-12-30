/* =========================================================
    Placement Tracker Admin Panel Controller (Enterprise)
   ========================================================= */

const adminUser = JSON.parse(localStorage.getItem('user'));
const adminToken = localStorage.getItem('token');
if (!adminUser || !adminToken || (adminUser.role || '').toLowerCase() !== 'admin') {
    window.location.href = 'index.html';
}

let activeWorkspaceYearId = null;
let academicYearsCache = [];
let branchesCache = [];
let companiesCache = [];
let drivesCache = [];
let sessionsCache = [];
let visitsCache = [];
let allStudentsCache = [];
let allAppsCache = [];
let allRankingsCache = [];
let rubricsCache = {};
let selectedStudentIds = new Set();
let studentPage = 1;
let appPage = 1;
let rankPage = 1;
const adminPageSize = 50;

function escapeAdmin(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}

function toast(msg, type = 'info') {
    const container = document.getElementById('toast-admin');
    const el = document.createElement('div');
    const icon = { success: 'fa-check-circle', error: 'fa-times-circle', warning: 'fa-exclamation-triangle', info: 'fa-info-circle' }[type] || 'fa-info-circle';
    el.className = `toast-item toast-${type}`;
    el.innerHTML = `<i class="fas ${icon}"></i><span style="flex:1;">${escapeAdmin(msg)}</span><span onclick="this.parentElement.remove()" style="cursor:pointer;opacity:0.6;">&#x2715;</span>`;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4500);
}

function adminToggleDark() {
    const dark = document.documentElement.getAttribute('data-theme') === 'dark';
    const next = dark ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('adminTheme', next);
    document.getElementById('darkIcon').className = next === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
    document.getElementById('darkLabel').textContent = next === 'dark' ? 'Light Mode' : 'Dark Mode';
}

function logout() {
    logoutWithRevocation();
}

document.addEventListener('DOMContentLoaded', async () => {
    const saved = localStorage.getItem('adminTheme') || 'light';
    document.documentElement.setAttribute('data-theme', saved);
    if (saved === 'dark') {
        document.getElementById('darkIcon').className = 'fas fa-sun';
        document.getElementById('darkLabel').textContent = 'Light Mode';
    }
    checkMustChangePassword();
    bindForms();
    const years = loadAcademicYears().then(() => {
        if (document.getElementById('anav-dashboard').classList.contains('active')) workspaceDashboard.load();
    });
    await Promise.all([years, loadBranches(), loadCompanies()]);
    await loadWorkspaceContext();
    if (document.getElementById('anav-students').classList.contains('active')) openStudentDirectory();
    if (document.getElementById('anav-placements').classList.contains('active')) placementRegisterUI.load();
    if (document.getElementById('anav-calendar').classList.contains('active')) calendarUI.load();
    if (document.getElementById('anav-backlog').classList.contains('active')) calendarUI.loadBacklog();
});

// =========================================================
// ACADEMIC YEARS & WORKSPACE CONTEXT
// =========================================================
async function loadAcademicYears() {
    try {
        const res = await authenticatedFetch('/academic-years');
        const json = await safeJson(res);
        academicYearsCache = Array.isArray(json.data) ? json.data : [];

        const sel = document.getElementById('globalYearSelect');
        if (sel && academicYearsCache.length) {
            if (!activeWorkspaceYearId) {
                const active = academicYearsCache.find(y => y.is_active) || academicYearsCache[0];
                activeWorkspaceYearId = active.id;
            }
            sel.innerHTML = academicYearsCache.map(y =>
                `<option value="${y.id}" ${y.id === activeWorkspaceYearId ? 'selected' : ''}>AY ${escapeAdmin(y.label)}${y.is_active ? ' (Active)' : ''}</option>`
            ).join('');
            updateActiveYearTag();
        }
        renderYearFolders();
    } catch (e) {
        toast('Failed to load academic years.', 'error');
    }
}

function updateActiveYearTag() {
    const yr = academicYearsCache.find(y => y.id === activeWorkspaceYearId);
    const tag = document.getElementById('globalActiveTag');
    if (tag) tag.classList.toggle('hidden', !(yr && yr.is_active));
}

function renderYearFolders() {
    const grid = document.getElementById('adminYearFoldersGrid');
    if (!grid) return;
    grid.innerHTML = academicYearsCache.map(y => `
        <div class="year-folder-card ${y.is_active ? 'active-year' : ''}">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <i class="fas fa-folder fa-2x" style="color:${y.is_active ? 'var(--primary)' : 'var(--accent)'};"></i>
                ${y.is_active ? '<span class="tag">Active Year</span>' : `<button class="btn btn-outline" style="padding:3px 9px;font-size:var(--type-secondary);" onclick="activateYear('${y.id}', event)">Set Active</button>`}
            </div>
            <h3 style="margin-bottom:6px;">AY ${escapeAdmin(y.label)}</h3>
            <div style="font-size:var(--type-secondary);color:var(--text-muted);display:grid;grid-template-columns:1fr 1fr;gap:4px;margin-bottom:12px;">
                <span>Students: <b>${y.total_students}</b></span>
                <span>Drives: <b>${y.drives_count}</b></span>
                <span style="color:var(--ok-text);">Verified: <b>${y.verified_count}</b></span>
                <span style="color:var(--warn-text);">Pending: <b>${y.pending_count}</b></span>
            </div>
            <button class="btn btn-primary" style="width:100%;justify-content:center;padding:8px;" onclick="openAdminYearFolder('${y.id}')">
                <i class="fas fa-folder-open"></i> Open Workspace
            </button>
        </div>
    `).join('');
}

async function openAdminYearFolder(yearId) {
    activeWorkspaceYearId = yearId;
    document.getElementById('globalYearSelect').value = yearId;
    updateActiveYearTag();
    await loadWorkspaceContext();
    switchTab('students');
}

async function onGlobalYearChange() {
    if (!placementRegisterUI.canLeave() || !higherStudiesUI.canLeave() || !alumniUI.canLeave()) {
        document.getElementById('globalYearSelect').value = activeWorkspaceYearId;
        return;
    }
    activeWorkspaceYearId = document.getElementById('globalYearSelect').value;
    const selectedYear = activeWorkspaceYearId;
    const dashboardVisible = document.getElementById('anav-dashboard').classList.contains('active');
    if (dashboardVisible) workspaceDashboard.load();
    updateActiveYearTag();
    const directory = document.getElementById('tab-students');
    directory.inert = true;
    document.getElementById('studentBadge').textContent = '';
    document.getElementById('totalBadge').textContent = '';
    await loadWorkspaceContext();
    if (selectedYear !== activeWorkspaceYearId) return;
    directory.inert = false;
    // Refresh whichever tab is visible
    const activeNav = document.querySelector('.nav-item.active');
    if (activeNav) {
        const id = activeNav.id.replace('anav-', '');
        if (id && id !== 'years' && !(dashboardVisible && id === 'dashboard')) switchTab(id);
    }
}

async function activateYear(yearId, ev) {
    ev.stopPropagation();
    try {
        const res = await authenticatedFetch(`/academic-years/${yearId}/activate`, { method: 'PUT' });
        const json = await safeJson(res);
        if (res.ok) {
            toast(json.message || 'Active year updated!', 'success');
            await loadAcademicYears();
        } else {
            toast(getErrorMessage(json), 'error');
        }
    } catch (_) { toast('Error activating year.', 'error'); }
}

function openCreateYearModal() {
    document.getElementById('createYearModal').classList.remove('hidden');
}

function openPromoteModal() {
    const src = document.getElementById('promSource');
    const tgt = document.getElementById('promTarget');
    const opts = academicYearsCache.map(y => `<option value="${y.id}">AY ${escapeAdmin(y.label)}</option>`).join('');
    src.innerHTML = opts;
    tgt.innerHTML = opts;
    if (academicYearsCache.length > 1) tgt.selectedIndex = 1;
    document.getElementById('promoteModal').classList.remove('hidden');
}

async function loadWorkspaceContext() {
    const year = activeWorkspaceYearId;
    if (!year) return;
    try {
        const [drivesRes, sessRes, visRes] = await Promise.all([
            authenticatedFetch(`/internships?academic_year_id=${year}&include_inactive=true`),
            authenticatedFetch(`/training/sessions?academic_year_id=${year}`),
            authenticatedFetch(`/visits?academic_year_id=${year}`),
        ]);
        const [drives, sj, vj] = await Promise.all([safeJson(drivesRes, []), safeJson(sessRes, {}), safeJson(visRes, {})]);
        if (year !== activeWorkspaceYearId) return;
        drivesCache = Array.isArray(drives) ? drives : [];
        sessionsCache = Array.isArray(sj.data) ? sj.data : [];
        visitsCache = Array.isArray(vj.data) ? vj.data : [];

        // Populate Match-to-Drive preset & Bulk target dropdown
        const md = document.getElementById('fMatchDrive');
        if (md) {
            md.innerHTML = '<option value="">Preset: Match to Drive...</option>' +
                drivesCache.map(d => `<option value="${d.id}">${escapeAdmin(d.company_name)} – ${escapeAdmin(d.role_title)}</option>`).join('');
        }
        const bulk = document.getElementById('bulkTargetSelect');
        if (bulk) {
            bulk.innerHTML = '<option value="">Select drive, session or visit</option>' +
                `<optgroup label="Drives">${drivesCache.map(d => `<option value="drive:${d.id}">${escapeAdmin(d.company_name)} – ${escapeAdmin(d.role_title)}</option>`).join('')}</optgroup>` +
                `<optgroup label="Training Sessions">${sessionsCache.map(s => `<option value="training:${s.id}">${escapeAdmin(s.title)} (${escapeAdmin(s.category)})</option>`).join('')}</optgroup>` +
                `<optgroup label="Industrial Visits">${visitsCache.map(v => `<option value="visit:${v.id}">${escapeAdmin(v.company_name)} (${new Date(v.visit_date).toLocaleDateString()})</option>`).join('')}</optgroup>`;
        }
    } catch (_) {}
}

// =========================================================
// TAB NAVIGATION
// =========================================================
const ADMIN_TAB_LABELS = {
    'dashboard': 'Dashboard',
    'years': 'Academic Year Directory',
    'students': 'Student directory',
    'post-job': 'Post Placement Drive',
    'apply-student': 'Nominate Student',
    'applicants': 'Student Applications',
    'placements': 'Placements',
    'higher-studies': 'Higher Studies',
    'reports': 'Annual Reports',
    'alumni': 'Alumni',
    'calendar': 'Calendar',
    'backlog': 'Activity Backlog',
    'rankings': 'Student Ranking Board',
    'policies': 'Policies, Branches & Staff',
    'assessments': 'Assessments & Rubrics',
    'training': 'Training Needs & Sessions',
    'visits': 'Industrial Visits',
    'companies': 'Companies & CRM',
    'stats': 'Analytics & Audit Trail',
};

function switchTab(tabName, target = null) {
    if (!Object.hasOwn(ADMIN_TAB_LABELS, tabName) ||
        !placementRegisterUI.canLeave() || !higherStudiesUI.canLeave() || !alumniUI.canLeave()) return false;
    const allTabs = Object.keys(ADMIN_TAB_LABELS);
    allTabs.forEach(t => {
        document.getElementById(`tab-${t}`)?.classList.add('hidden');
        const nav = document.getElementById(`anav-${t}`);
        nav.classList.toggle('active', t === tabName);
        const button = nav.querySelector('button');
        if (t === tabName) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
    });
    document.getElementById(`tab-${tabName}`)?.classList.remove('hidden');
    const group = document.getElementById(`anav-${tabName}`).closest('details');
    if (group) group.open = true;
    const crumb = document.getElementById('adminHeaderCrumb');
    if (crumb) crumb.textContent = ADMIN_TAB_LABELS[tabName] || 'Admin Console';
    document.body.classList.toggle('alumni-admin-view', tabName === 'alumni');
    window.scrollTo({ top: 0, behavior: 'auto' });

    if (tabName === 'dashboard') return workspaceDashboard.load();
    if (tabName === 'years') loadAcademicYears();
    if (tabName === 'students') openStudentDirectory(target);
    if (tabName === 'apply-student') loadApplyDropdowns();
    if (tabName === 'applicants') loadAllApplications();
    if (tabName === 'placements') return placementRegisterUI.load(target);
    if (tabName === 'higher-studies') return higherStudiesUI.load();
    if (tabName === 'reports') return annualReportsUI.load(target);
    if (tabName === 'alumni') return alumniUI.loadRegister(target);
    if (tabName === 'calendar') return calendarUI.open(target);
    if (tabName === 'backlog') return calendarUI.openBacklog(target);
    if (tabName === 'rankings') loadRankings();
    if (tabName === 'policies') loadPoliciesAndBranches();
    if (tabName === 'assessments') return loadAssessmentsTab();
    if (tabName === 'training') loadTrainingTab();
    if (tabName === 'visits') loadVisitsTab();
    if (tabName === 'companies') loadCompanies();
    if (tabName === 'stats') loadAdminStats();
}

// =========================================================
// BRANCHES & COMPANIES HELPERS
// =========================================================
async function loadBranches() {
    try {
        const res = await authenticatedFetch('/branches?include_inactive=true');
        const json = await safeJson(res);
        branchesCache = Array.isArray(json.data) ? json.data : [];
        const fSel = document.getElementById('fBranch');
        if (fSel) {
            fSel.innerHTML = '<option value="">All Branches</option>' +
                branchesCache.map(b => `<option value="${b.id}">${escapeAdmin(b.code)} – ${escapeAdmin(b.name)}</option>`).join('');
        }
        const bDiv = document.getElementById('adminBranchesList');
        if (bDiv) {
            bDiv.innerHTML = branchesCache.map(b => `<span class="tag">${escapeAdmin(b.code)} – ${escapeAdmin(b.name)}</span>`).join('');
        }
    } catch (_) {}
}

async function loadCompanies() {
    try {
        const res = await authenticatedFetch('/companies');
        const json = await safeJson(res);
        companiesCache = Array.isArray(json.data) ? json.data : [];

        const pjSel = document.getElementById('jobCompanySelect');
        if (pjSel) {
            pjSel.innerHTML = '<option value="">-- New / Custom Company --</option>' +
                companiesCache.map(c => `<option value="${c.id}" data-name="${escapeAdmin(c.name)}" data-loc="${escapeAdmin(c.location)}">${escapeAdmin(c.name)}</option>`).join('');
        }
        const commSel = document.getElementById('commCompanySelect');
        if (commSel) {
            commSel.innerHTML = '<option value="">-- Select Company --</option>' +
                companiesCache.map(c => `<option value="${c.id}">${escapeAdmin(c.name)}</option>`).join('');
        }

        const tbody = document.getElementById('adminCompaniesList');
        if (tbody) {
            tbody.innerHTML = companiesCache.length ? companiesCache.map(c => `
                <tr>
                    <td><strong>${escapeAdmin(c.name)}</strong></td>
                    <td>${escapeAdmin(c.industry || '—')}<br><span style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(c.location || '')}</span></td>
                    <td style="font-size:var(--type-secondary);">${escapeAdmin(c.hr_name || '—')}<br>${escapeAdmin(c.hr_email || '')}</td>
                    <td><span class="tag">${escapeAdmin(c.relationship_status)}</span></td>
                    <td>${c.drives_count} drives • ${c.comms_count} logs</td>
                    <td><button class="btn btn-outline" style="padding:4px 10px;font-size:var(--type-secondary);" onclick="viewCompanyComms('${c.id}', '${escapeAdmin(c.name)}')">View Logs</button></td>
                </tr>`).join('') : '<tr><td colspan="6" style="text-align:center;padding:2rem;">No companies yet.</td></tr>';
        }
    } catch (_) {}
}

function onPostJobCompanySelect() {
    const sel = document.getElementById('jobCompanySelect');
    const opt = sel.options[sel.selectedIndex];
    if (opt && opt.value) {
        document.getElementById('jobCompany').value = opt.getAttribute('data-name') || '';
        const loc = opt.getAttribute('data-loc');
        if (loc && !document.getElementById('jobLocation').value) document.getElementById('jobLocation').value = loc;
    }
}

// =========================================================
// STUDENTS & MULTI-CRITERIA FILTRATION
// =========================================================
let directoryYear;
let directoryRequest;
let appliedFilters;
let strengthRows = [];
let strengthRequest;
const strengthColumns = ['Year 1', 'Year 2', 'Year 3', 'Year 4', 'Total'];

function studentCount(n) {
    return `${n.toLocaleString('en-IN')} student${n === 1 ? '' : 's'}`;
}

function setStrengthTotal(n) {
    const year = academicYearsCache.find(y => y.id === directoryYear);
    document.getElementById('strengthTotal').textContent =
        `${year ? 'AY ' + year.label + ' · ' : ''}${studentCount(n)} across all branches`;
    document.getElementById('studentBadge').textContent = n;
}

function openStudentDirectory(target) {
    if (directoryYear !== activeWorkspaceYearId) {
        directoryYear = activeWorkspaceYearId;
        directoryForm.reset();
        document.getElementById('strengthTotal').textContent = '';
        document.getElementById('studentBadge').textContent = '';
    }
    if (target?.reset) {
        directoryForm.reset();
        document.getElementById('fStudyYear').value = target.studyYear || '';
    }
    runStudentFilter();
    if (!document.getElementById('strengthPanel').classList.contains('hidden')) loadStudentStrength();
}

function toggleStudentStrength() {
    const closed = document.getElementById('strengthPanel').classList.toggle('hidden');
    const button = document.getElementById('strengthToggle');
    button.setAttribute('aria-expanded', String(!closed));
    button.textContent = closed ? 'View strength by branch' : 'Hide branch summary';
    if (closed) strengthRequest?.abort();
    else loadStudentStrength();
}

async function loadStudentStrength() {
    const content = document.getElementById('strengthContent');
    const download = document.getElementById('exportStrength');
    download.disabled = true;
    content.innerHTML = '<p class="workflow-state" role="status">Loading branch counts…</p>';
    strengthRequest?.abort();
    strengthRequest = new AbortController();
    const { signal } = strengthRequest;
    const year = activeWorkspaceYearId;
    try {
        // The unpaged directory covers the academic year, independent of list filters.
        const res = await authenticatedFetch('/admin/students' + (year ? '?academic_year_id=' + encodeURIComponent(year) : ''), { signal });
        const { data } = await safeJson(res);
        if (signal.aborted || year !== activeWorkspaceYearId) return;
        if (!res.ok || !Array.isArray(data)) throw new Error();
        const row = (id, name) => ({ id, name, counts: [0, 0, 0, 0, 0] });
        const branches = new Map(branchesCache.map(b => [b.id, row(b.id, b.name || b.code)]));
        const totals = row('', 'All branches');
        const select = document.getElementById('fBranch');
        for (const student of data) {
            const id = student.branch_id || 'unassigned';
            if (!branches.has(id)) {
                const name = student.branch_name || student.branch_code || 'Unassigned';
                branches.set(id, row(id, name));
                if (![...select.options].some(option => option.value === id)) select.add(new Option(name, id));
            }
            for (const item of [branches.get(id), totals]) {
                item.counts[student.study_year - 1]++;
                item.counts[4]++;
            }
        }
        strengthRows = [...branches.values(), totals];
        setStrengthTotal(data.length);
        const renderRow = ({ id, name, counts }) => `
            <tr><th scope="row">${escapeAdmin(name)}</th>${counts.map((n, index) => `
                <td><span class="directory-mobile-label">${strengthColumns[index]}</span>
                    ${n ? `<button type="button" class="directory-details-link" data-branch="${escapeAdmin(id)}"
                        data-year="${index === 4 ? '' : index + 1}"
                        aria-label="${escapeAdmin(name)}, ${strengthColumns[index]}, ${studentCount(n)}">${n}</button>` : '0'}
                </td>`).join('')}</tr>`;
        content.innerHTML = `
            <table class="strength-table" aria-label="Students by branch and study year">
                <thead><tr><th scope="col">Branch</th>${strengthColumns.map(c => `<th scope="col">${c}</th>`).join('')}</tr></thead>
                <tbody>${[...branches.values()].map(renderRow).join('')}</tbody>
                <tfoot>${renderRow(totals)}</tfoot>
            </table>
            <p class="record-meta">Includes students with disabled sign-in. Graduates are excluded.</p>`;
        download.disabled = false;
    } catch {
        if (!signal.aborted && year === activeWorkspaceYearId) {
            content.innerHTML = '<p class="workflow-state" role="alert">Could not load branch counts. <button type="button" class="btn btn-outline" onclick="loadStudentStrength()">Try again</button></p>';
        }
    }
}

document.getElementById('strengthContent').addEventListener('click', event => {
    const button = event.target.closest('button[data-branch]');
    if (!button) return;
    directoryForm.reset();
    document.getElementById('fBranch').value = button.dataset.branch;
    document.getElementById('fStudyYear').value = button.dataset.year;
    toggleStudentStrength();
    runStudentFilter(1, 'apply');
});

const directoryForm = document.getElementById('studentFilters');
directoryForm.addEventListener('input', () => {
    document.getElementById('rangeError').classList.add('hidden');
    document.getElementById('filterChanges').classList.remove('hidden');
    document.getElementById('exportStudents').disabled = true;
});

function focusStudentResults() {
    const results = document.getElementById('directoryResults');
    results.focus({ preventScroll: true });
    results.scrollIntoView({ block: 'start' });
}

function validateStudentRanges() {
    const error = document.getElementById('rangeError');
    error.classList.add('hidden');
    for (const [key, label] of [['Agg', 'aggregate percentage'], ['Cgpa', 'CGPA']]) {
        const min = document.getElementById('fMin' + key);
        const max = document.getElementById('fMax' + key);
        const invalid = [min, max].find(input => !input.validity.valid);
        if (invalid || min.valueAsNumber > max.valueAsNumber) {
            error.textContent = invalid
                ? `Enter a value between 0 and ${min.max} for ${label}. Use up to two decimal places.`
                : `The minimum ${label} cannot be higher than the maximum.`;
            error.classList.remove('hidden');
            (invalid || max).focus();
            return false;
        }
    }
    return true;
}

async function fetchStudentPage(params, page, size, signal) {
    const query = new URLSearchParams(params);
    query.set('page', page);
    query.set('page_size', size);
    const res = await authenticatedFetch(`/admin/students/filter?${query}`, { signal });
    const json = await safeJson(res);
    if (!res.ok || !Array.isArray(json.data)) throw new Error('Could not load students.');
    return json;
}

async function readDirectory(filters, page, signal) {
    const params = new URLSearchParams(filters);
    const unassigned = params.get('branch_ids') === 'unassigned';
    if (!unassigned && !params.has('max_aggregate') && !params.has('max_cgpa')) {
        return fetchStudentPage(params, page, adminPageSize, signal);
    }

    // The existing API only has minimums. A zero lower bound excludes SQL NULL
    // before missing CGPAs are serialised as 0. Apply the upper bounds before paging.
    if (unassigned) params.delete('branch_ids');
    const limits = [];
    for (const [key, field] of [['aggregate', 'aggregate_pct'], ['cgpa', 'cgpa']]) {
        if (!params.has('max_' + key)) continue;
        limits.push([field, Number(params.get('max_' + key))]);
        params.delete('max_' + key);
        if (!params.has('min_' + key)) params.set('min_' + key, '0');
    }
    const matches = [];
    let pages = 1;
    for (let i = 1; i <= pages; i++) {
        const result = await fetchStudentPage(params, i, 500, signal);
        pages = result.total_pages;
        matches.push(...result.data.filter(student =>
            (!unassigned || !student.branch_id) &&
            limits.every(([field, max]) => student[field] != null && student[field] <= max)
        ));
    }
    return { matches, total: matches.length, total_pages: Math.max(1, Math.ceil(matches.length / adminPageSize)) };
}


function _buildStudentFilterParams() {
    const params = new URLSearchParams();
    if (activeWorkspaceYearId) params.append('academic_year_id', activeWorkspaceYearId);
    const map = [
        ['q', 'fSearch'], ['branch_ids', 'fBranch'], ['study_years', 'fStudyYear'],
        ['dse_mode', 'fDse'], ['min_tenth', 'fMin10'], ['min_twelfth_or_diploma', 'fMin12'],
        ['min_aggregate', 'fMinAgg'], ['min_cgpa', 'fMinCgpa'],
        ['max_aggregate', 'fMaxAgg'], ['max_cgpa', 'fMaxCgpa'], ['atkt_filter', 'fAtkt'],
        ['verification_status', 'fVerif'], ['career_preference', 'fCareer'],
        ['consent_filter', 'fConsent'], ['english_gradation', 'fEnglish'],
        ['assessment_status', 'fAssess'], ['offer_count_filter', 'fOffers'],
        ['match_drive_id', 'fMatchDrive'], ['required_skills', 'fSkills'],
        ['preferred_location', 'fLocation'], ['max_expected_package', 'fMaxPkg']
    ];
    map.forEach(([param, elId]) => {
        const v = document.getElementById(elId)?.value?.trim();
        if (v) params.append(param, v);
    });
    return params;
}

function toggleStudentAdvFilters() {
    const drawer = document.getElementById('stuAdvFilters');
    if (!drawer) return;
    const isClosed = drawer.classList.toggle('hidden');
    document.getElementById('btnToggleAdvFilters')?.setAttribute('aria-expanded', !isClosed);
}

function updateAdvFilterBadge() {
    const advIds = ['fDse', 'fMin10', 'fMin12', 'fAtkt',
        'fCareer', 'fConsent', 'fEnglish', 'fAssess', 'fOffers', 'fMatchDrive',
        'fSkills', 'fLocation', 'fMaxPkg'];
    const cnt = advIds.filter(id => (document.getElementById(id)?.value || '').trim() !== '').length;
    const badge = document.getElementById('advFilterBadge');
    if (badge) {
        badge.textContent = cnt;
        badge.classList.toggle('hidden', cnt === 0);
    }
}

function resetStudentFilters() {
    directoryForm.reset();
    runStudentFilter();
}

function directoryValue(value, suffix = '') {
    return value == null || value === '' ? '—' : escapeAdmin(value) + suffix;
}

function openStudentScores(studentId) {
    const student = allStudentsCache.find(entry => String(entry.id) === String(studentId));
    if (!student) return;

    const summary = student.assessment_summary || {};
    const interview = (summary.mock_count > 0 || summary.mock_pct != null || summary.post_training_pct != null)
        ? summary.best_interview_pct : null;
    const aptitude = summary.aptitude_count > 0 ? summary.aptitude_avg : null;
    const renderScores = items => items.map(([label, value]) =>
        `<div><dt>${label}</dt><dd class="tabular-nums">${value}</dd></div>`
    ).join('');

    document.getElementById('genericModalTitle').textContent = `Marks and assessments · ${student.full_name}`;
    document.getElementById('genericModalBody').innerHTML = `
        <div class="directory-score-groups">
            <section>
                <h4>Academic marks</h4>
                <dl>${renderScores([
                    ['10th standard', directoryValue(student.tenth_pct, '%')],
                    [student.is_dse ? 'Diploma' : '12th standard', directoryValue(student.is_dse ? student.diploma_pct : student.twelfth_pct, '%')],
                    ['Aggregate', directoryValue(student.aggregate_pct, '%')],
                    ['CGPA', directoryValue(student.cgpa)],
                ])}</dl>
                ${Number(student.cgpa) === 0 && student.cgpa != null ? '<p class="record-meta">A CGPA of 0 can also mean it has not been recorded.</p>' : ''}
            </section>
            <section>
                <h4>Assessment scores</h4>
                <dl>${renderScores([
                    ['Best interview', directoryValue(interview, '%')],
                    ['Language', directoryValue(summary.language_pct, '%')],
                    ['Aptitude average', directoryValue(aptitude, '%')],
                ])}</dl>
                <p class="record-meta">A dash means no score is recorded.</p>
            </section>
        </div>`;
    const modal = document.getElementById('genericAdminModal');
    modal.classList.remove('hidden');
    modal.querySelector('.close-btn').focus();
}

async function runStudentFilter(page = 1, action = 'refresh') {
    if (!validateStudentRanges()) return;
    document.getElementById('filterChanges').classList.add('hidden');
    updateAdvFilterBadge();
    const tbody = document.getElementById('studentList');
    const summary = document.getElementById('studentSubtitle');
    const pBar = document.getElementById('studentPaginationBar');
    summary.textContent = 'Loading students…';
    pBar.replaceChildren();
    tbody.innerHTML = '<tr><td colspan="10" class="workflow-state"><p>Loading students…</p></td></tr>';
    selectedStudentIds.clear();
    document.getElementById('selectAllStudents').checked = false;
    document.getElementById('selectAllStudents').disabled = true;
    updateSelectedCount();

    const params = _buildStudentFilterParams();
    const sameFilters = appliedFilters?.params === params.toString();
    if (!sameFilters) page = 1;
    const branchName = document.getElementById('fBranch').selectedOptions[0]?.textContent;
    document.getElementById('resultContext').textContent = [
        params.has('branch_ids') && branchName,
        params.has('study_years') && 'Year ' + params.get('study_years')
    ].filter(Boolean).join(' · ');
    const exportButton = document.getElementById('exportStudents');
    exportButton.disabled = true;
    directoryRequest?.abort();
    directoryRequest = new AbortController();
    const { signal } = directoryRequest;
    const year = activeWorkspaceYearId;
    try {
        const json = action === 'page' && sameFilters && appliedFilters.matches
            ? appliedFilters
            : await readDirectory(params, page, signal);
        if (signal.aborted || year !== activeWorkspaceYearId) return;
        const totalPages = json.total_pages ?? 1;
        studentPage = Math.min(page, totalPages);
        const offset = (studentPage - 1) * adminPageSize;
        allStudentsCache = json.matches ? json.matches.slice(offset, offset + adminPageSize) : json.data;
        const total = json.total ?? allStudentsCache.length;
        appliedFilters = { params: params.toString(), matches: json.matches, total, total_pages: totalPages };
        document.getElementById('selectAllStudents').disabled = !allStudentsCache.length;
        exportButton.disabled = !total || !document.getElementById('filterChanges').classList.contains('hidden');
        const filtered = params.size > Number(params.has('academic_year_id'));
        if (!filtered) setStrengthTotal(total);
        summary.textContent = filtered ? `${studentCount(total)} found` : 'All students';

        if (totalPages > 1) {
            pBar.innerHTML = `
                <span>Page ${studentPage} of ${totalPages}</span>
                <div class="workflow-actions">
                    <button class="btn btn-outline" ${studentPage <= 1 ? 'disabled' : ''} onclick="runStudentFilter(${studentPage - 1}, 'page')">Previous</button>
                    <button class="btn btn-outline" ${studentPage >= totalPages ? 'disabled' : ''} onclick="runStudentFilter(${studentPage + 1}, 'page')">Next</button>
                </div>`;
        }

        if (!allStudentsCache.length) {
            const message = filtered ? 'No students match these filters.' : 'No students in this academic year.';
            tbody.innerHTML = `<tr><td colspan="10" class="workflow-state"><p>${message}</p></td></tr>`;
            return;
        }

        tbody.innerHTML = allStudentsCache.map(s => {
            const vBadge = s.verification_status === 'Verified' ? 'status-positive' : s.verification_status === 'Rejected' ? 'status-negative' : 'status-pending';
            const isActive = s.is_active !== false;
            return `
            <tr>
                <td class="row-select"><input type="checkbox" class="stu-check" aria-label="Select ${escapeAdmin(s.full_name)}" value="${s.id}" onchange="toggleStudentCheck('${s.id}', this.checked)"></td>
                <td>
                    <strong>${escapeAdmin(s.full_name)}</strong> ${isActive ? '' : '<span class="record-status status-neutral">Disabled</span>'}
                    <div class="record-meta">${escapeAdmin(s.email)}</div>
                    ${s.roll_number ? `<div class="record-meta">Roll no. ${escapeAdmin(s.roll_number)}</div>` : ''}
                </td>
                <td data-label="Branch / year">
                    <span>${escapeAdmin(s.branch_code || '—')}</span>
                    <div class="record-meta">${s.study_year ? `Year ${escapeAdmin(s.study_year)}` : '—'}${s.is_dse ? ' · DSE' : ''}</div>
                </td>
                <td data-label="Aggregate" class="directory-number tabular-nums">${directoryValue(s.aggregate_pct, '%')}</td>
                <td data-label="CGPA" class="directory-number tabular-nums">${directoryValue(s.cgpa)}</td>
                <td data-label="ATKT" class="directory-number tabular-nums">${directoryValue(s.active_atkt_count)}</td>
                <td data-label="Verification"><span class="record-status ${vBadge}">${escapeAdmin(s.verification_status)}</span></td>
                <td data-label="Career track">
                    <span>${escapeAdmin(s.career_preference || '—')}</span>
                    <div class="record-meta">${s.consent_signed ? 'Consent signed' : 'No consent'}</div>
                </td>
                <td data-label="Offers" class="directory-number tabular-nums">${directoryValue(s.offers_count)}</td>
                <td>
                    <button type="button" class="directory-details-link" onclick="openStudentScores('${s.id}')" aria-label="Marks and assessments for ${escapeAdmin(s.full_name)}">Scores</button>
                    <details class="student-row-actions">
                        <summary aria-label="Actions for ${escapeAdmin(s.full_name)}">Actions</summary>
                        <div class="record-actions">
                            <button class="btn btn-outline" onclick="viewStudentResume('${s.id}')" title="View resume" aria-label="View resume">Resume</button>
                            <button class="btn btn-outline" onclick="openAdminTrackModal('${s.record_id}', '${escapeAdmin(s.full_name)}', '${escapeAdmin(s.career_preference)}')" title="Change career track" aria-label="Change career track">Career track</button>
                            <button class="btn btn-outline" onclick="adminResetStudentPw('${s.id}', '${escapeAdmin(s.email)}')" title="Reset password" aria-label="Reset password">Reset password</button>
                            <button class="btn btn-outline" style="color:${isActive ? 'var(--danger-text)' : 'var(--ok-text)'};" onclick="toggleUserActiveStatus('${s.id}', ${!isActive})" title="${isActive ? 'Deactivate Account' : 'Activate Account'}">${isActive ? 'Deactivate' : 'Activate'}</button>
                        </div>
                    </details>
                </td>
            </tr>`;
        }).join('');
    } catch (_) {
        if (signal.aborted || year !== activeWorkspaceYearId) return;
        appliedFilters = null;
        summary.textContent = 'Students unavailable';
        tbody.innerHTML = '<tr><td colspan="10" class="workflow-state workflow-state-error" role="alert"><p>Could not load students. Select Apply filters to try again.</p></td></tr>';
    } finally {
        if (action !== 'refresh' && !signal.aborted && year === activeWorkspaceYearId) focusStudentResults();
    }
}

function openAdminTrackModal(recordId, fullName, currentTrack) {
    document.getElementById('genericModalTitle').textContent = `Update Career Track – ${fullName}`;
    document.getElementById('genericModalBody').innerHTML = `
        <p style="font-size:var(--type-secondary);color:var(--text-muted);margin-bottom:12px;">
            Admin/Exam track override. Switching to <b>Already Employed</b> automatically withdraws pending Applied drives.
        </p>
        <div class="form-group">
            <label class="form-label">Career Preference</label>
            <select id="admTrackSelect" class="form-input">
                ${['Placement', 'Higher Studies', 'Startup', 'Already Employed'].map(t => `<option value="${t}" ${t === currentTrack ? 'selected' : ''}>${t}</option>`).join('')}
            </select>
        </div>
        <div class="form-group">
            <label class="form-label">Reason / Approval Note</label>
            <input type="text" id="admTrackReason" class="form-input" placeholder="e.g. Student provided off-campus offer letter">
        </div>
        <button class="btn btn-primary" onclick="submitAdminTrackChange('${recordId}')">Save Career Track</button>
    `;
    document.getElementById('genericAdminModal').classList.remove('hidden');
}

async function submitAdminTrackChange(recordId) {
    const career_preference = document.getElementById('admTrackSelect').value;
    const reason = document.getElementById('admTrackReason').value.trim() || null;
    try {
        const res = await authenticatedFetch(`/exam/students/${recordId}/career-track`, {
            method: 'PUT',
            body: JSON.stringify({ career_preference, reason }),
        });
        const json = await safeJson(res);
        if (res.ok) {
            toast(json.message || 'Career track updated.', 'success');
            document.getElementById('genericAdminModal').classList.add('hidden');
            runStudentFilter(studentPage);
        } else {
            toast(getErrorMessage(json), 'error');
        }
    } catch (_) { toast('Failed to update career track.', 'error'); }
}

async function adminResetStudentPw(userId, email) {
    const tempPw = prompt(`Enter temporary password (min 6 chars) for ${email}:`);
    if (!tempPw) return;
    if (tempPw.length < 6) { toast('Password must be at least 6 characters.', 'warning'); return; }
    try {
        const res = await authenticatedFetch(`/admin/users/${userId}/reset-password`, {
            method: 'POST',
            body: JSON.stringify({ new_password: tempPw }),
        });
        const json = await safeJson(res);
        if (res.ok) toast(json.message || 'Temporary password set.', 'success');
        else toast(getErrorMessage(json), 'error');
    } catch (_) { toast('Password reset failed.', 'error'); }
}

async function toggleUserActiveStatus(userId, nextActive) {
    if (!confirm(`${nextActive ? 'Activate' : 'Deactivate'} this account?`)) return;
    try {
        const res = await authenticatedFetch(`/admin/users/${userId}/status`, {
            method: 'PUT',
            body: JSON.stringify({ is_active: nextActive }),
        });
        const json = await safeJson(res);
        if (res.ok) { toast(json.message || 'Account updated.', 'success'); runStudentFilter(studentPage); }
        else toast(getErrorMessage(json), 'error');
    } catch (_) { toast('Account update failed.', 'error'); }
}

function toggleSelectAllStudents(checked) {
    document.querySelectorAll('.stu-check').forEach(cb => {
        cb.checked = checked;
        if (checked) selectedStudentIds.add(cb.value);
        else selectedStudentIds.delete(cb.value);
    });
    updateSelectedCount();
}

function toggleStudentCheck(id, checked) {
    if (checked) selectedStudentIds.add(id);
    else selectedStudentIds.delete(id);
    updateSelectedCount();
}

function updateSelectedCount() {
    const el = document.getElementById('selectedCountLabel');
    if (el) el.textContent = selectedStudentIds.size ? `${selectedStudentIds.size} selected` : 'Select students to use bulk actions';
    const bar = document.getElementById('adminBulkActionBar');
    if (bar) {
        const hasSelection = selectedStudentIds.size > 0;
        bar.classList.toggle('has-selection', hasSelection);
        bar.querySelector('fieldset').disabled = !hasSelection;
    }
}

function saveDirectoryCsv(filename, rows) {
    const cell = value => {
        let text = String(value ?? '');
        if (typeof value === 'string' && /^\s*[=+\-@]/.test(text)) text = "'" + text;
        return '"' + text.replaceAll('"', '""') + '"';
    };
    const csv = rows.map(row => row.map(cell).join(',')).join('\r\n');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }));
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function exportStrengthCsv() {
    if (directoryYear !== activeWorkspaceYearId) return;
    const year = academicYearsCache.find(y => y.id === directoryYear);
    saveDirectoryCsv(`student_strength_${year?.label || 'current'}.csv`, [
        ['Branch', ...strengthColumns],
        ...strengthRows.map(row => [row.name, ...row.counts])
    ]);
}

async function exportFilteredStudentsCsv() {
    if (!appliedFilters || directoryYear !== activeWorkspaceYearId) return;
    const { params, matches } = appliedFilters;
    try {
        if (matches) {
            // Keep the same columns as /admin/students/export for locally narrowed lists.
            saveDirectoryCsv('filtered_students.csv', [
                ['Name', 'Email', 'Roll No', 'Branch', 'Study Year', 'DSE', 'Batch Year',
                 '10th %', '12th %', 'Diploma %', 'Aggregate %', 'CGPA', 'Active ATKTs',
                 'Exam Status', 'Career Track', 'Consent Signed', 'English Gradation',
                 'Mock Interview %', 'Language %', 'Aptitude Avg %', 'Offers', 'Verified Skills'],
                ...matches.map(s => [
                    s.full_name, s.email, s.roll_number, s.branch_code, s.study_year, s.is_dse ? 'Yes' : 'No',
                    s.batch_year, s.tenth_pct, s.twelfth_pct, s.diploma_pct, s.aggregate_pct, s.cgpa, s.active_atkt_count,
                    s.verification_status, s.career_preference, s.consent_signed ? 'Yes' : 'No', s.english_gradation,
                    s.assessment_summary?.best_interview_pct, s.assessment_summary?.language_pct,
                    s.assessment_summary?.aptitude_avg, s.offers_count, (s.verified_skills || []).join(', ')
                ])
            ]);
        } else {
            await downloadAuthenticatedFile(`/admin/students/export?${params}`, 'filtered_students.csv');
        }
        toast('Student list downloaded.', 'success');
    } catch (e) { toast(e.message || 'CSV export failed.', 'error'); }
}


async function bulkAction(expectedKind) {
    const ids = [...selectedStudentIds];
    if (!ids.length) { toast('Select at least one student first.', 'warning'); return; }
    const val = document.getElementById('bulkTargetSelect').value;
    if (!val || !val.startsWith(expectedKind + ':')) {
        toast(`Please select a ${expectedKind} in the bulk target dropdown.`, 'warning');
        return;
    }
    const targetId = val.split(':')[1];

    try {
        let res;
        if (expectedKind === 'drive') {
            res = await authenticatedFetch('/admin/applications/bulk', {
                method: 'POST',
                body: JSON.stringify({ student_ids: ids, internship_id: targetId, override: false })
            });
            const json = await safeJson(res);
            toast(`Nominated ${json.succeeded || 0} student(s); ${json.skipped_count || 0} skipped (eligibility/duplicate).`, 'info');
        } else if (expectedKind === 'training') {
            res = await authenticatedFetch(`/training/sessions/${targetId}/enroll`, {
                method: 'POST',
                body: JSON.stringify({ user_ids: ids, auto_from_needs: false })
            });
            const json = await safeJson(res);
            toast(`Enrolled ${json.enrolled_count || 0} student(s).`, 'success');
        } else if (expectedKind === 'visit') {
            res = await authenticatedFetch(`/visits/${targetId}/assign-bulk`, {
                method: 'POST',
                body: JSON.stringify({ user_ids: ids })
            });
            const json = await safeJson(res);
            toast(`Assigned ${json.assigned_count || 0} student(s) to visit.`, 'success');
        }
    } catch (_) {
        toast('Bulk action failed.', 'error');
    }
}

async function viewStudentResume(userId, applicationId = null) {
    try {
        const q = applicationId
            ? `?application_id=${applicationId}`
            : `?academic_year_id=${activeWorkspaceYearId}`;
        const res = await authenticatedFetch(`/resume/student/${userId}${q}`);
        const json = await safeJson(res);
        if (!res.ok) { toast(getErrorMessage(json), 'error'); return; }
        const d = json.data;
        const r = d.resume || {};
        const a = d.academics || {};

        document.getElementById('genericModalTitle').textContent = `${d.full_name} – Built Resume ${d.from_snapshot ? '(Application Snapshot)' : ''}`;
        document.getElementById('genericModalBody').innerHTML = `
            <div style="margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
                <span class="tag">${escapeAdmin(a.branch_code || '—')} • Yr ${a.study_year || '—'} • Agg ${a.aggregate_pct ?? '—'}% • CGPA ${a.cgpa ?? '—'}</span>
                <button class="btn btn-primary" onclick="downloadStudentPdf('${userId}', '${applicationId || ''}')"><i class="fas fa-download"></i> Download Official PDF</button>
            </div>
            <p><b>Headline:</b> ${escapeAdmin(r.headline || '—')}</p>
            <p style="margin:6px 0;"><b>Objective:</b> ${escapeAdmin(r.career_objective || '—')}</p>
            <p style="margin:6px 0;"><b>Verified Skills:</b> ${escapeAdmin((d.verified_skills || []).join(', ') || 'None')}</p>
            <p style="margin:6px 0;"><b>Self-Reported Skills:</b> ${escapeAdmin((d.self_reported_skills || []).join(', ') || 'None')}</p>
            <p style="margin:6px 0;"><b>Projects:</b> ${(r.projects || []).map(p => escapeAdmin(p.title)).join(', ') || 'None'}</p>
        `;
        document.getElementById('genericAdminModal').classList.remove('hidden');
    } catch (_) { toast('Could not load student resume.', 'error'); }
}

async function downloadStudentPdf(userId, applicationId = '') {
    try {
        const q = applicationId ? `?application_id=${applicationId}` : `?academic_year_id=${activeWorkspaceYearId}`;
        await downloadAuthenticatedFile(`/resume/student/${userId}/pdf${q}`, 'Student_ATS_Resume.pdf');
    } catch (e) { toast(e.message || 'PDF download failed.', 'error'); }
}

// =========================================================
// APPLICANTS & STATUS TRANSITIONS
// =========================================================
async function loadAllApplications(page = 1) {
    appPage = page;
    const tbody = document.getElementById('adminAppList');
    tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;padding:2rem;"><i class="fas fa-spinner fa-spin fa-2x"></i></td></tr>';
    try {
        const res = await authenticatedFetch(`/applications/admin-view?academic_year_id=${activeWorkspaceYearId}&page=${appPage}&page_size=${adminPageSize}`);
        const json = await safeJson(res, {});
        allAppsCache = Array.isArray(json.data) ? json.data : [];
        const total = json.total ?? allAppsCache.length;
        const totalPages = json.total_pages ?? 1;
        document.getElementById('appSubtitle').textContent = `${total} application(s) in selected Academic Year (page ${appPage}/${totalPages})`;
        document.getElementById('totalBadge').textContent = total;
        const pBar = document.getElementById('appPaginationBar');
        if (pBar) {
            pBar.innerHTML = `
                <span>Page <b>${appPage}</b> of <b>${totalPages}</b> (${total} applications)</span>
                <div style="display:flex;gap:8px;">
                    <button class="btn btn-outline" style="padding:4px 10px;" ${appPage <= 1 ? 'disabled' : ''} onclick="loadAllApplications(${appPage - 1})">Prev</button>
                    <button class="btn btn-outline" style="padding:4px 10px;" ${appPage >= totalPages ? 'disabled' : ''} onclick="loadAllApplications(${appPage + 1})">Next</button>
                </div>`;
        }
        renderAppsTable(allAppsCache);
    } catch (_) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--danger-text);">Failed to load applications.</td></tr>';
    }
}

function filterAdminApps() {
    const q = (document.getElementById('adminSearch')?.value || '').toLowerCase();
    const st = document.getElementById('adminStatusFilter')?.value || '';
    renderAppsTable(allAppsCache.filter(a =>
        (!q || (a.student_name || '').toLowerCase().includes(q) || (a.company_name || '').toLowerCase().includes(q) || (a.role_title || '').toLowerCase().includes(q)) &&
        (!st || a.status === st)
    ));
}

function renderAppsTable(apps) {
    const tbody = document.getElementById('adminAppList');
    if (!apps.length) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;padding:3rem;color:var(--text-muted);">No applications match your filter.</td></tr>';
        return;
    }
    tbody.innerHTML = apps.map((app, i) => {
        const cls = app.status === 'Offered' ? 'badge-offered' : app.status === 'Shortlisted' ? 'badge-shortlisted' : (app.status.includes('Rejected') || app.status.includes('Revoked')) ? 'badge-rejected' : 'badge-applied';
        let btns = '';
        if (app.status === 'Applied') {
            btns = `
                <button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Shortlisted')">Shortlist</button>
                <button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Offered')">Offer</button>
                <button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Rejected')">Reject</button>`;
        } else if (app.status === 'Shortlisted') {
            btns = `
                <button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Offered')">Offer</button>
                <button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Rejected')">Reject</button>`;
        } else if (app.status === 'Offered') {
            btns = `<button class="btn btn-outline" onclick="switchTab('placements', '${app.id}')">${app.placement_complete ? 'Offer details' : 'Add offer details'}</button>`;
            if (app.placement_status !== 'Joined') {
                btns += `<button class="btn btn-outline" onclick="openStatusModal('${app.id}', 'Offer Declined / Revoked')">Decline / Revoke</button>`;
            }
        } else {
            btns = '<span style="color:var(--text-muted);font-size:var(--type-secondary);">Final</span>';
        }
        return `
        <tr>
            <td>${i + 1}</td>
            <td><strong>${escapeAdmin(app.student_name)}</strong><div style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(app.student_email)}</div></td>
            <td style="font-size:var(--type-secondary);">${escapeAdmin(app.branch_code || '—')} • Yr ${app.study_year || '—'}<br>Agg: ${app.aggregate_pct ?? '—'}%</td>
            <td>${escapeAdmin(app.company_name)}</td>
            <td>${escapeAdmin(app.role_title)}</td>
            <td style="font-size:var(--type-secondary);">${app.applied_at ? new Date(app.applied_at).toLocaleDateString('en-IN') : '—'}</td>
            <td>
                <span class="offer-tag ${cls}">${escapeAdmin(app.placement_status || app.status)}</span>
                ${app.is_admin_override ? `<div style="font-size:var(--type-caption);color:var(--warn-text);">Override: ${escapeAdmin(app.override_reason)}</div>` : ''}
                ${app.admin_reason ? `<div style="font-size:var(--type-caption);color:var(--text-muted);">${escapeAdmin(app.admin_reason)}</div>` : ''}
            </td>
            <td class="applicant-actions">
                <button class="btn btn-outline" style="padding:4px 8px;font-size:var(--type-secondary);margin-right:4px;" onclick="viewStudentResume('${app.user_id}', '${app.id}')">Resume</button>
                ${btns}
            </td>
        </tr>`;
    }).join('');
}

let _pendingStatusId = null;
let _pendingStatusValue = null;

function openStatusModal(appId, newStatus) {
    _pendingStatusId = appId;
    _pendingStatusValue = newStatus;
    document.getElementById('offerOutcomeGroup').classList.toggle('hidden', newStatus !== 'Offer Declined / Revoked');
    document.getElementById('offerOutcome').value = '';
    document.getElementById('statusModalTitle').textContent = `Change Status to "${newStatus}"`;
    document.getElementById('statusModalBadge').innerHTML = `<span class="tag">${escapeAdmin(newStatus)}</span>`;
    document.getElementById('statusReasonText').value = '';
    document.getElementById('statusReasonModal').classList.remove('hidden');
}

function closeStatusModal() {
    document.getElementById('statusReasonModal').classList.add('hidden');
    _pendingStatusId = null;
    _pendingStatusValue = null;
}

async function confirmStatusUpdate() {
    if (!_pendingStatusId || !_pendingStatusValue) return;
    const reason = document.getElementById('statusReasonText').value.trim();
    const outcome = document.getElementById('offerOutcome').value || null;
    if (_pendingStatusValue === 'Offer Declined / Revoked' && (!outcome || !reason)) {
        toast('Choose an outcome and enter the reason.', 'error');
        return;
    }
    const pendingId = _pendingStatusId;
    const pendingStatus = _pendingStatusValue;
    const year = activeWorkspaceYearId;
    try {
        const res = await authenticatedFetch(`/applications/${_pendingStatusId}/status`, {
            method: 'PUT',
            body: JSON.stringify({ status: pendingStatus, reason, outcome })
        });
        const json = await safeJson(res);
        if (res.ok) {
            if (pendingId !== _pendingStatusId || year !== activeWorkspaceYearId) return;
            toast(`Status updated to "${outcome || pendingStatus}"`, 'success');
            closeStatusModal();
            if (pendingStatus === 'Offered') switchTab('placements', pendingId);
            else loadAllApplications(appPage);
        } else {
            toast(getErrorMessage(json, 'Status update failed.'), 'error');
        }
    } catch (_) { toast('Server error.', 'error'); }
}

// =========================================================
// APPLY DROPDOWNS & RANKINGS
// =========================================================
async function loadApplyDropdowns() {
    try {
        const [studRes, intRes] = await Promise.all([
            authenticatedFetch(`/admin/students?academic_year_id=${activeWorkspaceYearId}`),
            authenticatedFetch(`/internships?academic_year_id=${activeWorkspaceYearId}`)
        ]);
        const studData = await safeJson(studRes);
        const intData = await safeJson(intRes, []);
        const students = Array.isArray(studData.data) ? studData.data : [];
        const internships = Array.isArray(intData) ? intData : (intData.data || []);

        document.getElementById('applyStudentSelect').innerHTML = '<option value="">-- Select Student --</option>' +
            students.map(s => `<option value="${s.id}">${escapeAdmin(s.full_name)} (${escapeAdmin(s.branch_code)} • ${s.aggregate_pct ?? '—'}%)</option>`).join('');
        document.getElementById('applyInternshipSelect').innerHTML = '<option value="">-- Select Opportunity --</option>' +
            internships.map(i => `<option value="${i.id}">${escapeAdmin(i.company_name)} – ${escapeAdmin(i.role_title)}</option>`).join('');
    } catch (_) {}
}

async function loadRankings(page = 1) {
    rankPage = page;
    const tbody = document.getElementById('rankingList');
    tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;padding:2rem;"><i class="fas fa-spinner fa-spin fa-2x"></i></td></tr>';
    try {
        const res = await authenticatedFetch(`/admin/rankings?academic_year_id=${activeWorkspaceYearId}&page=${rankPage}&page_size=${adminPageSize}`);
        const json = await safeJson(res);
        allRankingsCache = Array.isArray(json.data) ? json.data : [];
        const total = json.total ?? allRankingsCache.length;
        const totalPages = json.total_pages ?? 1;
        const pBar = document.getElementById('rankPaginationBar');
        if (pBar) {
            pBar.innerHTML = `
                <span>Page <b>${rankPage}</b> of <b>${totalPages}</b> (${total} ranked students)</span>
                <div style="display:flex;gap:8px;">
                    <button class="btn btn-outline" style="padding:4px 10px;" ${rankPage <= 1 ? 'disabled' : ''} onclick="loadRankings(${rankPage - 1})">Prev</button>
                    <button class="btn btn-outline" style="padding:4px 10px;" ${rankPage >= totalPages ? 'disabled' : ''} onclick="loadRankings(${rankPage + 1})">Next</button>
                </div>`;
        }

        const depts = [...new Set(allRankingsCache.map(s => s.department).filter(Boolean))].sort();
        const batches = [...new Set(allRankingsCache.map(s => s.batch_year).filter(Boolean))].sort();
        document.getElementById('rankDeptFilter').innerHTML = '<option value="">All Branches</option>' + depts.map(d => `<option value="${d}">${escapeAdmin(d)}</option>`).join('');
        document.getElementById('rankBatchFilter').innerHTML = '<option value="">All Batches</option>' + batches.map(b => `<option value="${b}">${escapeAdmin(b)}</option>`).join('');
        renderRankings(allRankingsCache);
    } catch (_) {
        tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;color:var(--danger-text);">Failed to load rankings.</td></tr>';
    }
}

function filterRankings() {
    const q = (document.getElementById('rankSearch')?.value || '').toLowerCase();
    const d = document.getElementById('rankDeptFilter')?.value || '';
    const b = document.getElementById('rankBatchFilter')?.value || '';
    renderRankings(allRankingsCache.filter(s =>
        (!q || s.full_name.toLowerCase().includes(q) || s.email.toLowerCase().includes(q)) &&
        (!d || s.department === d) &&
        (!b || String(s.batch_year) === b)
    ));
}

function renderRankings(students) {
    const podium = document.getElementById('rankingPodium');
    const tbody = document.getElementById('rankingList');
    if (!students.length) {
        podium.innerHTML = '';
        tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;padding:2rem;">No students ranked yet.</td></tr>';
        return;
    }
    podium.innerHTML = `<div class="podium-grid">${students.slice(0, 3).map((s, i) => `
        <div class="podium-card" style="background:var(--white);">
            <p class="record-meta">Rank ${i + 1}</p>
            <h4>${escapeAdmin(s.full_name)}</h4>
            <p style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(s.department || '—')} ${s.batch_year ? '• ' + s.batch_year : ''}</p>
            <div style="font-size:1.35rem;font-weight:700;color:var(--dark);margin:6px 0;">${Number(s.ranking_score).toFixed(1)} pts</div>
            <div style="font-size:var(--type-secondary);color:var(--text-muted);">CGPA ${s.cgpa} • Mock ${s.best_interview_pct}% • Apt ${s.aptitude_avg_pct}% • Offers ${s.offers_count}</div>
        </div>`).join('')}</div>`;

    tbody.innerHTML = students.map((s, i) => `
        <tr>
            <td><b>#${i + 1}</b></td>
            <td><strong>${escapeAdmin(s.full_name)}</strong> ${s.college_verified ? '<i class="fas fa-check-circle" style="color:var(--info-text);" title="Exam Verified"></i>' : ''}<div style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(s.email)}</div></td>
            <td>${escapeAdmin(s.department || '—')}</td>
            <td>${s.cgpa}</td>
            <td>${s.verified_skills_count}</td>
            <td>${s.best_interview_pct}%</td>
            <td>${s.latest_lang_pct}%</td>
            <td>${s.aptitude_avg_pct}%</td>
            <td>${s.offers_count}</td>
            <td>${Number(s.ranking_score).toFixed(1)}</td>
        </tr>`).join('');
}

// =========================================================
// POLICIES, RUBRICS, ASSESSMENTS, TRAINING, VISITS
// =========================================================
async function loadPoliciesAndBranches() {
    await loadBranches();
    try {
        const res = await authenticatedFetch(`/admin/policies?academic_year_id=${activeWorkspaceYearId}`);
        const json = await safeJson(res);
        const p = json.data || {};
        document.getElementById('polMinAgg').value = p.min_aggregate_pct ?? 60;
        document.getElementById('polMaxAtkt').value = p.max_active_atkt ?? 0;
        document.getElementById('polMaxOffers').value = p.max_offers_per_student ?? 2;
        document.getElementById('polAptFreq').value = p.aptitude_frequency || 'Bi-weekly';
        document.getElementById('polMinMock').value = p.min_mock_interview_pct ?? 60;
        document.getElementById('polMinLang').value = p.min_language_test_pct ?? 60;
        document.getElementById('polMinApt').value = p.min_aptitude_avg_pct ?? 60;
        document.getElementById('polAllowHs').checked = !!p.allow_higher_studies;
        document.getElementById('polAllowStartup').checked = !!p.allow_startup;
        document.getElementById('polReqMock').checked = !!p.require_mock_interview_pass;
        document.getElementById('polReqLang').checked = !!p.require_language_test_pass;
        document.getElementById('polReqApt').checked = !!p.require_aptitude_pass;
        document.getElementById('polWaiveUnsched').checked = !!p.waive_unscheduled_training_gate;

        const w = p.ranking_weights || {};
        document.getElementById('rwCgpa').value = w.cgpa ?? 10;
        document.getElementById('rwSkills').value = w.verified_skills ?? 8;
        document.getElementById('rwMock').value = w.mock_interview ?? 0.4;
        document.getElementById('rwLang').value = w.language_test ?? 0.2;
        document.getElementById('rwApt').value = w.aptitude_avg ?? 0.4;
        document.getElementById('rwOffers').value = w.offers ?? 25;
        document.getElementById('rwShort').value = w.shortlisted ?? 10;
        document.getElementById('rwApps').value = w.applications ?? 2;
    } catch (_) {}
}

async function openMockInterviewForm() {
    document.getElementById('assTypeSelect').value = 'Mock Interview';
    await switchTab('assessments');
    if (document.getElementById('tab-assessments').classList.contains('hidden')) return;
    document.getElementById('recordAssessmentForm').scrollIntoView({ block: 'start' });
    document.getElementById('assStudentSelect').focus({ preventScroll: true });
}

async function loadAssessmentsTab() {
    try {
        const [stuRes, rubRes, listRes] = await Promise.all([
            authenticatedFetch(`/admin/students?academic_year_id=${activeWorkspaceYearId}`),
            authenticatedFetch(`/assessments/rubrics?academic_year_id=${activeWorkspaceYearId}`),
            authenticatedFetch(`/assessments?academic_year_id=${activeWorkspaceYearId}`)
        ]);
        const stuJ = await safeJson(stuRes);
        const rubJ = await safeJson(rubRes);
        const listJ = await safeJson(listRes);

        const students = Array.isArray(stuJ.data) ? stuJ.data : [];
        document.getElementById('assStudentSelect').innerHTML = '<option value="">-- Select Student --</option>' +
            students.map(s => `<option value="${s.id}">${escapeAdmin(s.full_name)} (${escapeAdmin(s.branch_code)})</option>`).join('');

        rubricsCache = {};
        (rubJ.data || []).forEach(r => { rubricsCache[r.assessment_type] = r; });
        renderAssessmentFormInputs();
        renderRubricEditor();

        const rows = Array.isArray(listJ.data) ? listJ.data : [];
        document.getElementById('adminAssessList').innerHTML = rows.length ? rows.map(r => `
            <tr>
                <td><strong>${escapeAdmin(r.full_name)}</strong></td>
                <td>${escapeAdmin(r.assessment_type)}</td>
                <td>${escapeAdmin(r.round_label || '—')}</td>
                <td>${r.score_obtained} / ${r.max_score}</td>
                <td><b>${r.percentage}%</b></td>
                <td><span class="offer-tag ${r.passed ? 'badge-shortlisted' : 'badge-rejected'}">${r.passed ? 'Pass' : 'Fail'}</span></td>
                <td>${r.conducted_on || '—'}</td>
            </tr>`).join('') : '<tr><td colspan="7" style="text-align:center;padding:2rem;">No assessments recorded yet.</td></tr>';
    } catch (_) {}
}

function renderAssessmentFormInputs() {
    const type = document.getElementById('assTypeSelect').value;
    const container = document.getElementById('assDynamicFields');
    if (type === 'Mock Interview' || type === 'Post-Training Interview Test') {
        const rub = rubricsCache[type];
        const params = rub?.parameters || [];
        container.innerHTML = `<div class="form-grid">` + params.map(p => `
            <div class="form-group">
                <label class="form-label">${escapeAdmin(p.label)} (Max ${p.max_marks})</label>
                <input type="number" step="0.5" min="0" max="${p.max_marks}" class="form-input ass-param-input" data-key="${escapeAdmin(p.key)}" required>
            </div>`).join('') + `</div>`;
    } else {
        container.innerHTML = `<div class="form-grid">
            <div class="form-group"><label class="form-label">Score Obtained *</label><input type="number" step="0.5" min="0" id="assScoreObt" class="form-input" required></div>
            <div class="form-group"><label class="form-label">Max Score *</label><input type="number" step="0.5" min="1" id="assMaxScore" class="form-input" value="100" required></div>
        </div>`;
    }
}

let editingRubricParams = [];
function renderRubricEditor() {
    const type = document.getElementById('rubricTypeSelect').value;
    const rub = rubricsCache[type] || { qualifying_pct: 60, parameters: [] };
    document.getElementById('rubricQualPct').value = rub.qualifying_pct ?? 60;
    editingRubricParams = JSON.parse(JSON.stringify(rub.parameters || []));
    _drawRubricRows();
}

function _drawRubricRows() {
    document.getElementById('rubricParamsEditor').innerHTML = editingRubricParams.map((p, i) => `
        <div class="dyn-row-rubric">
            <input class="form-input" placeholder="key" value="${escapeAdmin(p.key)}" oninput="editingRubricParams[${i}].key=this.value">
            <input class="form-input" placeholder="Label" value="${escapeAdmin(p.label)}" oninput="editingRubricParams[${i}].label=this.value">
            <input type="number" class="form-input" placeholder="Max" value="${p.max_marks}" oninput="editingRubricParams[${i}].max_marks=parseFloat(this.value)||0">
            <button type="button" class="btn-icon-danger" onclick="editingRubricParams.splice(${i},1);_drawRubricRows()"><i class="fas fa-trash"></i></button>
        </div>`).join('');
}

function addRubricParam() {
    editingRubricParams.push({ key: 'param_' + (editingRubricParams.length + 1), label: 'New Criteria', max_marks: 25 });
    _drawRubricRows();
}

async function saveRubric() {
    const type = document.getElementById('rubricTypeSelect').value;
    const qPct = parseFloat(document.getElementById('rubricQualPct').value || '60');
    try {
        const res = await authenticatedFetch('/assessments/rubrics', {
            method: 'PUT',
            body: JSON.stringify({ academic_year_id: activeWorkspaceYearId, assessment_type: type, parameters: editingRubricParams, qualifying_pct: qPct })
        });
        const json = await safeJson(res);
        if (res.ok) { toast('Rubric saved!', 'success'); loadAssessmentsTab(); }
        else toast(getErrorMessage(json), 'error');
    } catch (_) { toast('Failed to save rubric.', 'error'); }
}

function openAssessCsvModal() {
    document.getElementById('assessCsvErrors').classList.add('hidden');
    document.getElementById('assessCsvModal').classList.remove('hidden');
}

async function uploadAssessCsv() {
    const file = document.getElementById('assessCsvFile').files[0];
    if (!file) { toast('Select a CSV file.', 'warning'); return; }
    const fd = new FormData();
    fd.append('file', file);
    const errBox = document.getElementById('assessCsvErrors');
    errBox.classList.add('hidden');
    try {
        const res = await authenticatedFetch(`/assessments/import-csv?academic_year_id=${activeWorkspaceYearId}`, { method: 'POST', body: fd });
        const json = await safeJson(res);
        if (res.ok) {
            toast(json.message || 'Imported!', 'success');
            document.getElementById('assessCsvModal').classList.add('hidden');
            loadAssessmentsTab();
        } else if (json.detail?.errors) {
            errBox.innerHTML = `<strong>${escapeAdmin(json.detail.message)}</strong>` + json.detail.errors.map(e => `<div>Row ${e.row_number} (${escapeAdmin(e.email)}): ${escapeAdmin(e.error_message)}</div>`).join('');
            errBox.classList.remove('hidden');
        } else {
            toast(getErrorMessage(json), 'error');
        }
    } catch (_) { toast('CSV upload error.', 'error'); }
}

async function loadTrainingTab() {
    try {
        const [nRes, sRes] = await Promise.all([
            authenticatedFetch(`/training/needs?academic_year_id=${activeWorkspaceYearId}`),
            authenticatedFetch(`/training/sessions?academic_year_id=${activeWorkspaceYearId}`)
        ]);
        const nJ = await safeJson(nRes);
        const sJ = await safeJson(sRes);
        const needs = Array.isArray(nJ.data) ? nJ.data : [];
        document.getElementById('needsCount').textContent = needs.length;
        document.getElementById('cohortNeedsList').innerHTML = needs.length ? needs.map(st => `
            <div style="border-bottom:1px solid var(--border);padding:8px 0;font-size:var(--type-secondary);">
                <strong>${escapeAdmin(st.full_name)}</strong> (${escapeAdmin(st.branch_code)})<br>
                ${st.needs.map(n => `<span class="offer-tag badge-rejected" style="margin:2px 4px 0 0;">${escapeAdmin(n.category)}: ${escapeAdmin(n.reason)}</span>`).join('')}
            </div>`).join('') : '<p style="color:var(--text-muted);font-size:var(--type-secondary);">No students currently flagged for remediation.</p>';

        sessionsCache = Array.isArray(sJ.data) ? sJ.data : [];
        document.getElementById('adminSessionsList').innerHTML = sessionsCache.length ? sessionsCache.map(s => `
            <tr>
                <td><strong>${escapeAdmin(s.title)}</strong><div style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(s.trainer_name || '')}</div></td>
                <td><span class="tag">${escapeAdmin(s.category)}</span></td>
                <td style="font-size:var(--type-secondary);">${s.schedule_datetime ? new Date(s.schedule_datetime).toLocaleString('en-IN') : 'TBA'}<br>${escapeAdmin(s.venue || '')}</td>
                <td>${s.enrolled_count} enrolled • ${s.completed_count} completed</td>
                <td>${escapeAdmin(s.status)}</td>
                <td style="white-space:nowrap;">
                    <button class="btn btn-outline" style="padding:4px 8px;font-size:var(--type-secondary);" onclick="autoEnrollSession('${s.id}')">Auto-Enroll Needs</button>
                    <button class="btn btn-outline" style="padding:4px 8px;font-size:var(--type-secondary);" onclick="manageSessionEnrollments('${s.id}', '${escapeAdmin(s.title)}')">Attendance</button>
                </td>
            </tr>`).join('') : '<tr><td colspan="6" style="text-align:center;padding:2rem;">No training sessions yet.</td></tr>';
    } catch (_) {}
}

async function autoEnrollSession(sessionId) {
    try {
        const res = await authenticatedFetch(`/training/sessions/${sessionId}/enroll`, {
            method: 'POST',
            body: JSON.stringify({ user_ids: [], auto_from_needs: true })
        });
        const json = await safeJson(res);
        toast(`Auto-enrolled ${json.enrolled_count || 0} student(s) matching training needs.`, 'success');
        loadTrainingTab();
    } catch (_) { toast('Auto-enroll failed.', 'error'); }
}

async function manageSessionEnrollments(sessionId, title) {
    try {
        const res = await authenticatedFetch(`/training/sessions/${sessionId}/enrollments`);
        const json = await safeJson(res);
        const rows = Array.isArray(json.data) ? json.data : [];
        document.getElementById('genericModalTitle').textContent = `Attendance – ${title}`;
        document.getElementById('genericModalBody').innerHTML = rows.length ? `<div class="table-responsive table-responsive-compact"><table>
            <thead><tr><th>Student</th><th>Source</th><th>Status</th><th>Mark</th></tr></thead>
            <tbody>${rows.map(r => `<tr>
                <td><b>${escapeAdmin(r.full_name)}</b><div style="font-size:var(--type-secondary);">${escapeAdmin(r.trigger_reason)}</div></td>
                <td>${escapeAdmin(r.assignment_source)}</td>
                <td>${escapeAdmin(r.attendance_status)}</td>
                <td>
                    <select class="filter-select" onchange="updateEnrollmentStatus('${r.id}', this.value)">
                        ${['Enrolled', 'Attended', 'Absent', 'Completed'].map(st => `<option value="${st}" ${r.attendance_status === st ? 'selected' : ''}>${st}</option>`).join('')}
                    </select>
                </td>
            </tr>`).join('')}</tbody></table></div>` : '<p>No students enrolled in this session yet.</p>';
        document.getElementById('genericAdminModal').classList.remove('hidden');
    } catch (_) { toast('Failed to load enrollments.', 'error'); }
}

async function updateEnrollmentStatus(enrollmentId, statusVal) {
    try {
        const res = await authenticatedFetch(`/training/enrollments/${enrollmentId}`, {
            method: 'PUT',
            body: JSON.stringify({ attendance_status: statusVal })
        });
        if (res.ok) { toast('Enrollment updated.', 'success'); loadTrainingTab(); }
    } catch (_) {}
}

async function loadVisitsTab() {
    try {
        const res = await authenticatedFetch(`/visits?academic_year_id=${activeWorkspaceYearId}`);
        const json = await safeJson(res);
        visitsCache = Array.isArray(json.data) ? json.data : [];
        document.getElementById('adminVisitsList').innerHTML = visitsCache.length ? visitsCache.map(v => `
            <tr>
                <td><strong>${escapeAdmin(v.company_name)}</strong><div style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeAdmin(v.industry_domain || '')}</div></td>
                <td>${new Date(v.visit_date).toLocaleString('en-IN')}</td>
                <td>${escapeAdmin(v.venue)}</td>
                <td>${v.registered_count}${v.max_capacity ? ' / ' + v.max_capacity : ''}</td>
                <td><span class="tag">${escapeAdmin(v.status)}</span></td>
                <td><button class="btn btn-outline" style="padding:4px 10px;font-size:var(--type-secondary);" onclick="manageVisitAttendance('${v.id}', '${escapeAdmin(v.company_name)}')">Registrations &amp; Attendance</button></td>
            </tr>`).join('') : '<tr><td colspan="6" style="text-align:center;padding:2rem;">No industrial visits scheduled.</td></tr>';
    } catch (_) {}
}

async function manageVisitAttendance(visitId, companyName) {
    try {
        const res = await authenticatedFetch(`/visits/${visitId}/registrations`);
        const json = await safeJson(res);
        const rows = Array.isArray(json.data) ? json.data : [];
        document.getElementById('genericModalTitle').textContent = `Visit Registrations – ${companyName}`;
        document.getElementById('genericModalBody').innerHTML = rows.length ? `<div class="table-responsive table-responsive-compact"><table>
            <thead><tr><th>Student</th><th>RSVP</th><th>Attendance</th></tr></thead>
            <tbody>${rows.map(r => `<tr>
                <td><b>${escapeAdmin(r.full_name)}</b> (${escapeAdmin(r.branch_code)})</td>
                <td>${escapeAdmin(r.rsvp_status)}</td>
                <td>
                    <select class="filter-select" onchange="markSingleVisitAttendance('${visitId}', '${r.user_id}', this.value)">
                        ${['Pending', 'Present', 'Absent'].map(st => `<option value="${st}" ${r.attendance_status === st ? 'selected' : ''}>${st}</option>`).join('')}
                    </select>
                </td>
            </tr>`).join('')}</tbody></table></div>` : '<p>No registrations yet.</p>';
        document.getElementById('genericAdminModal').classList.remove('hidden');
    } catch (_) { toast('Failed to load registrations.', 'error'); }
}

async function markSingleVisitAttendance(visitId, userId, statusVal) {
    try {
        const res = await authenticatedFetch(`/visits/${visitId}/attendance`, {
            method: 'PUT',
            body: JSON.stringify([{ user_id: userId, attendance_status: statusVal }])
        });
        if (res.ok) toast('Attendance saved.', 'success');
    } catch (_) {}
}

async function viewCompanyComms(companyId, companyName, allYears = false) {
    try {
        const res = await authenticatedFetch(`/companies/${companyId}/communications?academic_year_id=${activeWorkspaceYearId}&all_years=${allYears}`);
        const json = await safeJson(res);
        const logs = Array.isArray(json.data) ? json.data : [];
        document.getElementById('genericModalTitle').textContent = `Communication Logs – ${companyName}`;
        document.getElementById('genericModalBody').innerHTML = `
            <div style="margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;">
                <label style="font-size:var(--type-secondary);"><input type="checkbox" ${allYears ? 'checked' : ''} onchange="viewCompanyComms('${companyId}', '${escapeAdmin(companyName)}', this.checked)"> Show All Years History</label>
                <span style="font-size:var(--type-secondary);color:var(--text-muted);">${logs.length} log(s)</span>
            </div>
            ${logs.length ? logs.map(l => `
                <div style="border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin-bottom:8px;">
                    <div style="display:flex;justify-content:space-between;font-size:var(--type-secondary);color:var(--text-muted);">
                        <span><b>${escapeAdmin(l.channel)}</b> • AY ${escapeAdmin(l.academic_year_label)}</span>
                        <span>${new Date(l.contacted_at).toLocaleString('en-IN')}</span>
                    </div>
                    <div style="font-weight:700;margin:4px 0;">${escapeAdmin(l.subject)}</div>
                    <p style="font-size:var(--type-secondary);">${escapeAdmin(l.summary)}</p>
                </div>`).join('') : '<p style="color:var(--text-muted);">No communications logged for this filter.</p>'}`;
        document.getElementById('genericAdminModal').classList.remove('hidden');
    } catch (_) { toast('Failed to load communication logs.', 'error'); }
}

async function exportCommsCsv() {
    try {
        await downloadAuthenticatedFile(`/companies/communications/export?academic_year_id=${activeWorkspaceYearId}&all_years=true`, 'company_communications.csv');
    } catch (e) { toast(e.message || 'Export failed.', 'error'); }
}

async function loadAdminStats() {
    try {
        const [appsRes, logsRes] = await Promise.all([
            authenticatedFetch(`/applications/admin-view?academic_year_id=${activeWorkspaceYearId}`),
            authenticatedFetch(`/admin/audit-logs?academic_year_id=${activeWorkspaceYearId}&limit=50`)
        ]);
        const appsJ = await safeJson(appsRes, {});
        const logsJ = await safeJson(logsRes, {});
        const apps = Array.isArray(appsJ.data) ? appsJ.data : [];
        const total = apps.length;
        const short = apps.filter(a => a.status === 'Shortlisted').length;
        const off = apps.filter(a => a.status === 'Offered').length;
        const rej = apps.filter(a => a.status === 'Rejected' || a.status === 'Offer Declined / Revoked').length;

        document.getElementById('sTotal').textContent = total;
        document.getElementById('sShortlisted').textContent = short;
        document.getElementById('sOffered').textContent = off;
        document.getElementById('sRejected').textContent = rej;

        const statuses = ['Applied', 'Shortlisted', 'Offered', 'Rejected', 'Offer Declined / Revoked'];
        document.getElementById('statusBreakdown').innerHTML = statuses.map(s => {
            const cnt = apps.filter(a => a.status === s).length;
            const pct = total ? Math.round((cnt / total) * 100) : 0;
            return `<div style="flex:1;min-width:140px;border:1px solid var(--border);border-radius:10px;padding:10px;text-align:center;">
                <div style="font-size:1.5rem;font-weight:800;">${cnt}</div>
                <div style="font-size:var(--type-secondary);color:var(--text-muted);">${s} (${pct}%)</div>
            </div>`;
        }).join('');

        const logs = Array.isArray(logsJ.data) ? logsJ.data : [];
        document.getElementById('auditLogsBody').innerHTML = logs.length ? logs.map(l => `
            <tr>
                <td style="font-size:var(--type-secondary);">${l.created_at ? new Date(l.created_at).toLocaleString('en-IN') : '—'}</td>
                <td>${escapeAdmin(l.actor_name)}</td>
                <td><span class="tag">${escapeAdmin(l.action)}</span></td>
                <td>${escapeAdmin(l.entity_type)}</td>
                <td style="font-size:var(--type-secondary);">${escapeAdmin(l.reason || JSON.stringify(l.new_values || {}))}</td>
            </tr>`).join('') : '<tr><td colspan="5" style="text-align:center;padding:2rem;">No audit logs yet.</td></tr>';
    } catch (_) {}
}

// =========================================================
// FORM BINDINGS
// =========================================================
function bindForms() {
    document.getElementById('createYearForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/academic-years', {
            method: 'POST',
            body: JSON.stringify({
                label: document.getElementById('newYrLabel').value.trim(),
                start_date: document.getElementById('newYrStart').value || null,
                end_date: document.getElementById('newYrEnd').value || null,
                is_active: document.getElementById('newYrActive').checked,
            })
        });
        const j = await safeJson(res);
        if (res.ok) {
            toast('Academic year created!', 'success');
            document.getElementById('createYearModal').classList.add('hidden');
            await loadAcademicYears();
        } else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('promoteForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/academic-years/promote', {
            method: 'POST',
            body: JSON.stringify({
                source_year_id: document.getElementById('promSource').value,
                target_year_id: document.getElementById('promTarget').value,
                fourth_year_mode: document.getElementById('promFourthMode').value,
            })
        });
        const j = await safeJson(res);
        if (res.ok) {
            const s = j.summary || {};
            toast(`Promotion complete! Promoted: ${s.promoted}, Graduated: ${s.graduated}, Carried over: ${s.carried_over}, Skipped: ${s.skipped}`, 'success');
            document.getElementById('promoteModal').classList.add('hidden');
            await loadAcademicYears();
        } else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('postJobForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const numOrNull = id => { const v = document.getElementById(id).value; return v === '' ? null : parseFloat(v); };
        const boolOverride = id => { const v = document.getElementById(id).value; return v === '' ? null : v === 'true'; };
        const branchesRaw = document.getElementById('jobBranches').value;
        const yearsRaw = document.getElementById('jobStudyYears').value;

        const payload = {
            academic_year_id: activeWorkspaceYearId,
            company_id: document.getElementById('jobCompanySelect').value || null,
            company_name: document.getElementById('jobCompany').value.trim(),
            role_title: document.getElementById('jobRole').value.trim(),
            package_lpa: numOrNull('jobPackageLpa'),
            stipend: document.getElementById('jobStipend').value.trim(),
            duration: document.getElementById('jobDuration').value.trim(),
            mode: document.getElementById('jobMode').value,
            type: document.getElementById('jobType').value,
            location: document.getElementById('jobLocation').value.trim(),
            deadline: document.getElementById('jobDeadline').value,
            required_skills: document.getElementById('jobSkills').value.split(',').map(s => s.trim()).filter(Boolean),
            min_tenth_pct: numOrNull('jobMin10'),
            min_twelfth_or_diploma_pct: numOrNull('jobMin12'),
            min_aggregate_pct: numOrNull('jobMinAgg'),
            max_active_atkt: document.getElementById('jobMaxAtkt').value !== '' ? parseInt(document.getElementById('jobMaxAtkt').value, 10) : 0,
            allowed_branches: branchesRaw ? branchesRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
            allowed_study_years: yearsRaw ? yearsRaw.split(',').map(s => parseInt(s.trim(), 10)).filter(n => !isNaN(n)) : [],
            allow_dse: document.getElementById('jobAllowDse').value === 'true',
            allow_higher_studies_override: boolOverride('jobHsOverride'),
            allow_startup_override: boolOverride('jobStartupOverride'),
        };

        const res = await authenticatedFetch('/internships', { method: 'POST', body: JSON.stringify(payload) });
        const j = await safeJson(res);
        if (res.ok) {
            toast('Drive posted!', 'success');
            document.getElementById('postJobForm').reset();
            await loadWorkspaceContext();
            await loadCompanies();
        } else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('adminApplyForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/admin/applications', {
            method: 'POST',
            body: JSON.stringify({
                student_id: document.getElementById('applyStudentSelect').value,
                internship_id: document.getElementById('applyInternshipSelect').value,
                override: document.getElementById('applyOverrideCheck').checked,
                override_reason: document.getElementById('applyOverrideReason').value.trim() || null,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Student nominated successfully!', 'success'); document.getElementById('adminApplyForm').reset(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('policyForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const payload = {
            academic_year_id: activeWorkspaceYearId,
            min_aggregate_pct: parseFloat(document.getElementById('polMinAgg').value),
            max_active_atkt: parseInt(document.getElementById('polMaxAtkt').value, 10),
            max_offers_per_student: parseInt(document.getElementById('polMaxOffers').value, 10),
            aptitude_frequency: document.getElementById('polAptFreq').value,
            min_mock_interview_pct: parseFloat(document.getElementById('polMinMock').value),
            min_language_test_pct: parseFloat(document.getElementById('polMinLang').value),
            min_aptitude_avg_pct: parseFloat(document.getElementById('polMinApt').value),
            allow_higher_studies: document.getElementById('polAllowHs').checked,
            allow_startup: document.getElementById('polAllowStartup').checked,
            require_mock_interview_pass: document.getElementById('polReqMock').checked,
            require_language_test_pass: document.getElementById('polReqLang').checked,
            require_aptitude_pass: document.getElementById('polReqApt').checked,
            waive_unscheduled_training_gate: document.getElementById('polWaiveUnsched').checked,
            ranking_weights: {
                cgpa: parseFloat(document.getElementById('rwCgpa').value),
                verified_skills: parseFloat(document.getElementById('rwSkills').value),
                mock_interview: parseFloat(document.getElementById('rwMock').value),
                language_test: parseFloat(document.getElementById('rwLang').value),
                aptitude_avg: parseFloat(document.getElementById('rwApt').value),
                offers: parseFloat(document.getElementById('rwOffers').value),
                shortlisted: parseFloat(document.getElementById('rwShort').value),
                applications: parseFloat(document.getElementById('rwApps').value),
                college_verified: 5,
            }
        };
        const res = await authenticatedFetch('/admin/policies', { method: 'PUT', body: JSON.stringify(payload) });
        const j = await safeJson(res);
        if (res.ok) toast('Policy & weights saved!', 'success'); else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('branchCreateForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/branches', {
            method: 'POST',
            body: JSON.stringify({ code: document.getElementById('newBranchCode').value, name: document.getElementById('newBranchName').value })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Branch added!', 'success'); e.target.reset(); loadBranches(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('createExamUserForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/admin/users/exam-section', {
            method: 'POST',
            body: JSON.stringify({
                full_name: document.getElementById('examNewName').value,
                email: document.getElementById('examNewEmail').value,
                password: document.getElementById('examNewPass').value,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Exam Section Officer account created!', 'success'); e.target.reset(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('recordAssessmentForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const type = document.getElementById('assTypeSelect').value;
        const paramInputs = document.querySelectorAll('.ass-param-input');
        const parameter_scores = paramInputs.length ? {} : null;
        paramInputs.forEach(inp => { parameter_scores[inp.dataset.key] = parseFloat(inp.value || '0'); });

        const payload = {
            academic_year_id: activeWorkspaceYearId,
            user_id: document.getElementById('assStudentSelect').value,
            assessment_type: type,
            round_label: document.getElementById('assRoundLabel').value.trim() || null,
            parameter_scores,
            score_obtained: parameter_scores ? null : parseFloat(document.getElementById('assScoreObt').value),
            max_score: parameter_scores ? 100 : parseFloat(document.getElementById('assMaxScore').value),
            conducted_on: document.getElementById('assDate').value || null,
            remarks: document.getElementById('assRemarks').value.trim() || null,
        };
        const res = await authenticatedFetch('/assessments/record', { method: 'POST', body: JSON.stringify(payload) });
        const j = await safeJson(res);
        if (res.ok) { toast(`Assessment recorded (${j.data.percentage}%)`, 'success'); loadAssessmentsTab(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('createTrainingForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/training/sessions', {
            method: 'POST',
            body: JSON.stringify({
                academic_year_id: activeWorkspaceYearId,
                title: document.getElementById('trTitle').value,
                category: document.getElementById('trCategory').value,
                trainer_name: document.getElementById('trTrainer').value,
                schedule_datetime: document.getElementById('trDate').value || null,
                venue: document.getElementById('trVenue').value,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Training session scheduled!', 'success'); e.target.reset(); await loadWorkspaceContext(); loadTrainingTab(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('createVisitForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const capVal = document.getElementById('visCap').value;
        const res = await authenticatedFetch('/visits', {
            method: 'POST',
            body: JSON.stringify({
                academic_year_id: activeWorkspaceYearId,
                company_name: document.getElementById('visCompany').value,
                industry_domain: document.getElementById('visDomain').value,
                venue: document.getElementById('visVenue').value,
                visit_date: document.getElementById('visDate').value,
                rsvp_deadline: document.getElementById('visDeadline').value || null,
                max_capacity: capVal ? parseInt(capVal, 10) : null,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Industrial visit scheduled!', 'success'); e.target.reset(); await loadWorkspaceContext(); loadVisitsTab(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('createCompanyForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const res = await authenticatedFetch('/companies', {
            method: 'POST',
            body: JSON.stringify({
                name: document.getElementById('compName').value,
                industry: document.getElementById('compIndustry').value,
                location: document.getElementById('compLocation').value,
                relationship_status: document.getElementById('compRelStatus').value,
                hr_name: document.getElementById('compHrName').value,
                hr_email: document.getElementById('compHrEmail').value,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Company added!', 'success'); e.target.reset(); loadCompanies(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('createCommForm')?.addEventListener('submit', async e => {
        e.preventDefault();
        const cid = document.getElementById('commCompanySelect').value;
        if (!cid) { toast('Select a company.', 'warning'); return; }
        const res = await authenticatedFetch(`/companies/${cid}/communications`, {
            method: 'POST',
            body: JSON.stringify({
                academic_year_id: activeWorkspaceYearId,
                channel: document.getElementById('commChannel').value,
                subject: document.getElementById('commSubject').value,
                summary: document.getElementById('commSummary').value,
            })
        });
        const j = await safeJson(res);
        if (res.ok) { toast('Communication logged!', 'success'); e.target.reset(); loadCompanies(); }
        else toast(getErrorMessage(j), 'error');
    });

    document.getElementById('adminSearch')?.addEventListener('input', filterAdminApps);
}
