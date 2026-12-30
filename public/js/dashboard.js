// ==========================================
// PLACEMENT TRACKER STUDENT DASHBOARD CONTROLLER
// ==========================================

let currentUser = JSON.parse(localStorage.getItem('user')) || {};
const token = localStorage.getItem('token');
let allOpportunities = [];
let myAppliedIds = new Set();
let bookmarkedIds = new Set(JSON.parse(localStorage.getItem('bookmarks') || '[]'));
let currentJobType = 'All';
let currentQuizSessionId = null;
let currentQuizData = null;
let currentQuizSkill = null;
let quizTimerInterval = null;
let searchTimeout = null;
let branchesCatalog = [];
let skillsCatalog = [];
let resumeState = {
    headline: '',
    career_objective: '',
    phone: '',
    linkedin_url: '',
    github_url: '',
    portfolio_url: '',
    projects: [],
    experience: [],
    certifications: [],
    achievements: [],
    skills: [],
    verified_skills: [],
    academics: {},
    selected_template: 'ats-classic'
};

if (!currentUser || !token) { window.location.href = 'index.html'; }

document.addEventListener('DOMContentLoaded', async () => {
    initUI();
    initDarkMode();
    initKeyboardShortcuts();
    updateBookmarkBadge();
    checkMustChangePassword();
    alumniUI.loadSelf().then(isAlumni => {
        if (isAlumni && document.getElementById('nav-jobs').classList.contains('active')) switchTab('alumni');
    });
    await Promise.all([loadBranchesCatalog(), loadSkillsCatalog()]);
    await loadProfile();
    loadJobs();
    loadDashboardStats();
    loadMyNotifications();
});

function initUI() {
    const name = currentUser.full_name || currentUser.name || 'Student';
    document.getElementById('userName').innerText = name;
    document.getElementById('avatar').innerText = name.charAt(0).toUpperCase();
}

function showToast(message, type = 'info', duration = 4000) {
    const container = document.getElementById('toastContainer');
    const toast = document.createElement('div');
    const colors = {
        success: { bg: 'var(--ok-bg)', border: 'var(--ok-border)', color: 'var(--ok-text)', icon: 'fa-check-circle' },
        error: { bg: 'var(--danger-bg)', border: 'var(--danger-border)', color: 'var(--danger-text)', icon: 'fa-exclamation-circle' },
        warning: { bg: 'var(--warn-bg)', border: 'var(--warn-border)', color: 'var(--warn-text)', icon: 'fa-exclamation-triangle' },
        info: { bg: 'var(--info-bg)', border: 'var(--info-border)', color: 'var(--info-text)', icon: 'fa-info-circle' }
    };
    const c = colors[type] || colors.info;
    toast.style.cssText = `
        background:${c.bg}; border:1px solid ${c.border}; color:${c.color};
        padding:12px 16px; border-radius:10px; font-size:var(--type-secondary); font-weight:500;
        display:flex; align-items:center; gap:10px; pointer-events:all;
        box-shadow: var(--shadow-md); max-width:min(380px, calc(100vw - 24px)); animation:slideIn 0.25s ease;
        font-family:inherit;
    `;
    toast.innerHTML = `<i class="fas ${c.icon}" style="font-size:1rem;"></i><span style="flex:1;">${escapeHtml(message)}</span><button onclick="this.parentElement.remove()" style="background:none;border:none;cursor:pointer;color:${c.color};padding:0;font-size:1.1rem;line-height:1;opacity:0.6;">×</button>`;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.animation = 'slideOut 0.3s ease forwards';
        setTimeout(() => toast.remove(), 300);
    }, duration);
}

function initDarkMode() {
    if (localStorage.getItem('darkMode') === 'true') applyDarkMode(true);
}

function toggleDarkMode() {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    applyDarkMode(!isDark);
    localStorage.setItem('darkMode', !isDark);
}

function applyDarkMode(dark) {
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
    const icon = document.getElementById('darkModeIcon');
    const label = document.getElementById('darkModeLabel');
    if (icon) icon.className = dark ? 'fas fa-sun' : 'fas fa-moon';
    if (label) label.innerText = dark ? 'Light mode' : 'Dark mode';
}

function initKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            if (document.getElementById('mainSidebar')?.classList.contains('open')) {
                closeSidebar();
                return;
            }
            closeModal();
            document.getElementById('skillGapModal')?.classList.add('hidden');
        }
        if (e.key === '/' && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {
            e.preventDefault();
            switchTab('jobs');
            document.getElementById('searchInput')?.focus();
        }
    });
}

function switchTab(tabName) {
    if (!alumniUI.canLeave()) return;
    const tabs = ['jobs', 'bookmarks', 'applications', 'profile', 'resume', 'training', 'visits', 'alumni', 'calendar'];
    tabs.forEach(t => {
        document.getElementById(`tab-${t}`)?.classList.add('hidden');
        const nav = document.getElementById(`nav-${t}`);
        nav?.classList.toggle('active', t === tabName);
        const button = nav?.querySelector('button');
        if (t === tabName) button?.setAttribute('aria-current', 'page');
        else button?.removeAttribute('aria-current');
    });
    document.getElementById(`tab-${tabName}`)?.classList.remove('hidden');
    document.querySelectorAll('[data-student-tab]').forEach(button => {
        if (button.dataset.studentTab === tabName) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
    });

    if (tabName === 'applications') { loadApplications(); loadDashboardStats(); }
    if (tabName === 'profile') { loadProfile(); }
    if (tabName === 'resume') { loadResumeBuilder(); }
    if (tabName === 'bookmarks') { renderBookmarks(); }
    if (tabName === 'training') { loadTrainingAndAssessments(); }
    if (tabName === 'visits') { loadStudentVisits(); }
    if (tabName === 'calendar') { calendarUI.load(); }
}

function logout() {
    logoutWithRevocation();
}

async function loadMyNotifications() {
    try {
        const res = await authenticatedFetch('/notifications/my');
        if (!res.ok) return;
        const json = await safeJson(res);
        const unread = json.unread_count || 0;
        ['notifBadge', 'notifBadgeMobile'].forEach(id => {
            const badge = document.getElementById(id);
            if (!badge) return;
            if (unread > 0) {
                badge.textContent = unread;
                badge.classList.remove('hidden');
            } else {
                badge.classList.add('hidden');
            }
        });
        const list = document.getElementById('notificationsList');
        const items = Array.isArray(json.data) ? json.data : [];
        if (list) {
            list.innerHTML = items.length ? items.map(n => `
                <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);margin-bottom:8px;${n.is_read ? '' : 'background:var(--selection-bg);'}">
                    <div style="display:flex;justify-content:space-between;font-size:var(--type-secondary);color:var(--text-muted);">
                        <span class="record-meta">${escapeHtml(n.category)}${n.is_read ? '' : ' · Unread'}</span>
                        <span>${n.created_at ? new Date(n.created_at).toLocaleString('en-IN') : ''}</span>
                    </div>
                    <div style="font-weight:700;margin:4px 0;font-size:var(--type-secondary);">${escapeHtml(n.title)}</div>
                    <div style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeHtml(n.message)}</div>
                </div>
            `).join('') : '<p style="text-align:center;color:var(--text-muted);padding:2rem;">No notifications yet.</p>';
        }
    } catch (_) {}
}

function openNotificationsModal() {
    document.getElementById('notificationsModal').classList.remove('hidden');
    loadMyNotifications();
}

async function markAllNotificationsRead() {
    try {
        await authenticatedFetch('/notifications/read-all', { method: 'PUT' });
        loadMyNotifications();
    } catch (_) {}
}

function animateCounter(el, target, duration = 600) {
    if (!el) return;
    el.innerText = target;
}

// ==========================================
// CATALOGS
// ==========================================
async function loadBranchesCatalog() {
    try {
        const res = await fetch(`${API_BASE_URL}/branches`);
        const json = await safeJson(res);
        branchesCatalog = Array.isArray(json.data) ? json.data : [];
        const sel = document.getElementById('profBranch');
        if (sel) {
            sel.innerHTML = '<option value="">-- Select Branch --</option>' +
                branchesCatalog.map(b => `<option value="${b.id}">${escapeHtml(b.code)} – ${escapeHtml(b.name)}</option>`).join('');
        }
    } catch (_) {}
}

async function loadSkillsCatalog() {
    try {
        const res = await authenticatedFetch('/skills/catalog');
        const json = await safeJson(res);
        skillsCatalog = Array.isArray(json.data) ? json.data : [];
        const dl = document.getElementById('skillsCatalogList');
        if (dl) {
            dl.innerHTML = skillsCatalog.map(s => `<option value="${escapeHtml(s)}">`).join('');
        }
    } catch (_) {}
}

// ==========================================
// JOBS & OPPORTUNITIES
// ==========================================
async function loadJobs() {
    const list = document.getElementById('jobsList');
    const count = document.getElementById('jobCount');
    count.textContent = 'Loading opportunities…';
    list.setAttribute('aria-busy', 'true');
    list.innerHTML = '<p class="workflow-state">Loading opportunities…</p>';

    try {
        const [appsRes, jobsRes] = await Promise.all([
            authenticatedFetch('/applications/my'),
            authenticatedFetch('/internships')
        ]);
        const appsData = await safeJson(appsRes, []);
        const jobsData = await safeJson(jobsRes, []);
        if (!jobsRes.ok || !appsRes.ok) throw new Error('Could not load opportunities or applications.');

        const myApps = Array.isArray(appsData) ? appsData : (appsData.data || []);
        allOpportunities = Array.isArray(jobsData) ? jobsData : (jobsData.data || []);

        myAppliedIds = new Set();
        myApps.forEach(app => {
            const id = app.internship_id || app.job_id || app.company_id;
            if (id) myAppliedIds.add(String(id));
        });

        const badge = document.getElementById('appBadge');
        if (badge) {
            if (myApps.length > 0) {
                badge.innerText = myApps.length;
                badge.style.display = 'inline-flex';
            } else {
                badge.style.display = 'none';
            }
        }

        const sel = document.getElementById('gapJobSelect');
        if (sel) {
            sel.innerHTML = '<option value="">-- Select an Opportunity --</option>' +
                allOpportunities.map(j => `<option value="${escapeHtml(j.id)}">${escapeHtml(j.company_name)} – ${escapeHtml(j.role_title)}</option>`).join('');
        }

        applyFilters();
    } catch (err) {
        console.error('Load Jobs Error:', err);
        count.textContent = '';
        list.innerHTML = '<p class="workflow-state workflow-state-error" role="alert">Could not load opportunities. Select Refresh to try again.</p>';
    } finally {
        list.setAttribute('aria-busy', 'false');
    }
}

function setJobType(type) {
    currentJobType = type;
    const buttons = { All: 'btnAll', Internship: 'btnInternship', Job: 'btnJob' };
    for (const [jobType, id] of Object.entries(buttons)) {
        const button = document.getElementById(id);
        const selected = jobType === type;
        button.className = selected ? 'toggle-btn active-toggle' : 'toggle-btn inactive-toggle';
        button.setAttribute('aria-pressed', selected);
    }
    applyFilters();
}

let _searchTerm = '';
function debounceSearch() {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => {
        _searchTerm = (document.getElementById('searchInput')?.value || '').toLowerCase().trim();
        applyFilters();
    }, 250);
}

function applyFilters() {
    const mode = document.getElementById('modeFilter')?.value || 'all';
    const matchFilter = document.getElementById('matchFilter')?.value || 'all';
    const skillCoverageFilter = document.getElementById('skillCoverageFilter')?.value || 'all';
    const verifiedSkills = (currentUser.verified_skills || []).map(s => s.toLowerCase());

    const normalizeType = t => {
        if (!t) return 'Internship';
        if (t.toLowerCase().includes('full') || t.toLowerCase().includes('job')) return 'Job';
        return 'Internship';
    };

    let filtered = currentJobType === 'All'
        ? [...allOpportunities]
        : allOpportunities.filter(job => normalizeType(job.type) === currentJobType);

    if (_searchTerm) {
        filtered = filtered.filter(job =>
            (job.company_name || '').toLowerCase().includes(_searchTerm) ||
            (job.role_title || '').toLowerCase().includes(_searchTerm) ||
            (job.required_skills || []).some(s => s.toLowerCase().includes(_searchTerm))
        );
    }

    if (mode !== 'all') {
        filtered = filtered.filter(job => (job.mode || '').toLowerCase() === mode.toLowerCase());
    }

    if (matchFilter === 'eligible') {
        filtered = filtered.filter(job => !job.eligibility || job.eligibility.eligible);
    } else if (matchFilter === 'match') {
        filtered = filtered.filter(job =>
            (job.required_skills || []).some(s => verifiedSkills.includes(s.toLowerCase()))
        );
    } else if (matchFilter === 'saved') {
        filtered = filtered.filter(job => bookmarkedIds.has(String(job.id)));
    }

    if (skillCoverageFilter !== 'all') {
        filtered = filtered.filter(job => {
            const missing = job.matchInfo?.missingSkills || [];
            if (skillCoverageFilter === 'verified') return missing.length === 0;
            if (skillCoverageFilter === 'unverified') return missing.length > 0;
            return true;
        });
    }

    const countEl = document.getElementById('jobCount');
    if (countEl) countEl.textContent = `${filtered.length} opportunit${filtered.length === 1 ? 'y' : 'ies'}`;

    renderJobCards(filtered, document.getElementById('jobsList'), true);
}

function renderJobCards(jobs, container, showBookmark = false) {
    if (!container) return;
    if (jobs.length === 0) {
        const message = showBookmark ? 'No opportunities match these filters.' : 'You have no saved opportunities.';
        container.innerHTML = `<p class="workflow-state">${message}</p>`;
        return;
    }

    const today = new Date();
    container.innerHTML = jobs.map(job => {
        const matchInfo = job.matchInfo || { matchPercentage: 0, matchedSkills: [], missingSkills: [], totalRequired: 0 };
        const elig = job.eligibility || { eligible: true, reasons: [] };
        const exp = job.expectationMatch || { highlights: [] };
        const isApplied = myAppliedIds.has(String(job.id));
        const isBookmarked = bookmarkedIds.has(String(job.id));
        const matchPct = matchInfo.matchPercentage || 0;

        const deadline = job.deadline ? new Date(job.deadline) : null;
        const validDeadline = deadline && Number.isFinite(deadline.getTime());
        const daysLeft = validDeadline ? Math.ceil((deadline - today) / 86400000) : null;
        const deadlineText = validDeadline
            ? `${daysLeft < 0 ? 'Closed' : 'Apply by'} ${deadline.toLocaleDateString('en-IN', {
                day: 'numeric', month: 'short', year: 'numeric',
            })}`
            : 'No deadline listed';

        const eligBadge = elig.eligible
            ? '<span class="record-status status-positive">Eligible</span>'
            : `<span class="record-status status-neutral">Not eligible</span>`;
        const matchText = matchPct > 0 ? `<span>${matchPct}% skill match</span>` : '';
        const highlights = (exp.highlights || []).map(escapeHtml).join(' · ');

        const reqSkills = Array.isArray(job.required_skills) ? job.required_skills : [];
        const listedSkills = reqSkills.slice(0, 4).map(skill => {
            const name = escapeHtml(skill);
            const matched = (matchInfo.matchedSkills || []).some(s => s.toLowerCase() === skill.toLowerCase());
            return matched ? `<strong>${name}</strong>` : name;
        }).join(', ');
        const extraSkills = reqSkills.length > 4 ? ` · +${reqSkills.length - 4} more` : '';

        const reasons = elig.eligible ? [] : (elig.reasons || []);
        const [firstReason, ...otherReasons] = reasons;
        const blockReasonHtml = firstReason ? `<div class="job-block-note">
                <p>${escapeHtml(firstReason)}</p>
                ${otherReasons.length ? `<details>
                    <summary>Other reasons (${otherReasons.length})</summary>
                    <ul>${otherReasons.map(reason => `<li>${escapeHtml(reason)}</li>`).join('')}</ul>
                </details>` : ''}
            </div>` : '';

        let applyBtn = '';
        if (isApplied) {
            applyBtn = '<button class="btn btn-outline" disabled>Applied</button>';
        } else if (!elig.eligible) {
            applyBtn = '<button class="btn btn-outline" disabled>Ineligible</button>';
        } else {
            applyBtn = `<button class="btn btn-primary" onclick="applyJob('${job.id}')">Apply</button>`;
        }

        const bookmarkButton = showBookmark
            ? `<button type="button" class="btn btn-outline bookmark-btn ${isBookmarked ? 'bookmarked' : ''}"
                    aria-label="Save ${escapeHtml(job.role_title)}" aria-pressed="${isBookmarked}"
                    onclick="toggleBookmark('${job.id}', event)" title="${isBookmarked ? 'Remove from saved' : 'Save opportunity'}">
                    ${isBookmarked ? 'Saved' : 'Save'}
               </button>`
            : '';

        const pay = escapeHtml(job.stipend || (job.package_lpa ? job.package_lpa + ' LPA' : 'Pay not listed'));
        const duration = escapeHtml(job.duration || 'Full-time');
        const mode = escapeHtml(job.mode || 'On-site');

        return `
            <article class="job-card opportunity-card">
                <div class="opportunity-card-head">
                    <div>
                        <h2 class="job-role">${escapeHtml(job.role_title)}</h2>
                        <p class="job-company">${escapeHtml(job.company_name)}</p>
                    </div>
                    ${bookmarkButton}
                </div>
                <p class="job-meta-line">${pay} · ${duration} · ${mode} · Min. aggregate ${job.min_aggregate_pct ?? 60}%</p>
                <p class="opportunity-skills">${listedSkills ? `Required skills: ${listedSkills}${extraSkills}` : 'No required skills listed'}</p>
                ${highlights ? `<p class="record-meta">${highlights}</p>` : ''}
                ${blockReasonHtml}
                <div class="opportunity-card-footer">
                    <div>
                        <p class="opportunity-deadline${daysLeft !== null && daysLeft >= 0 && daysLeft <= 7 ? ' opportunity-deadline-soon' : ''}">${deadlineText}</p>
                        <div class="record-meta workflow-actions">${eligBadge} ${matchText}</div>
                    </div>
                    ${applyBtn}
                </div>
            </article>`;
    }).join('');
}

async function applyJob(jobId) {
    if (!confirm('Submit your application (your current verified marks & resume snapshot will be attached)?')) return;
    try {
        const res = await authenticatedFetch('/applications', {
            method: 'POST',
            body: JSON.stringify({ company_id: jobId })
        });
        const data = await safeJson(res);
        if (res.ok) {
            showToast('Application submitted successfully!', 'success');
            await Promise.all([loadJobs(), loadDashboardStats(), loadProfile()]);
        } else {
            showToast(getErrorMessage(data, 'Could not apply.'), 'warning', 6000);
        }
    } catch (err) {
        showToast('Network error. Please try again.', 'error');
    }
}

// ==========================================
// BOOKMARKS
// ==========================================
function toggleBookmark(jobId, event) {
    event.stopPropagation();
    const id = String(jobId);
    if (bookmarkedIds.has(id)) {
        bookmarkedIds.delete(id);
        showToast('Job removed from saved.', 'info');
    } else {
        bookmarkedIds.add(id);
        showToast('Job saved!', 'success');
    }
    localStorage.setItem('bookmarks', JSON.stringify([...bookmarkedIds]));
    updateBookmarkBadge();
    applyFilters();
}

function updateBookmarkBadge() {
    const badge = document.getElementById('bookmarkBadge');
    if (!badge) return;
    if (bookmarkedIds.size > 0) {
        badge.innerText = bookmarkedIds.size;
        badge.classList.remove('hidden');
    } else {
        badge.classList.add('hidden');
    }
}

function clearBookmarks() {
    bookmarkedIds.clear();
    localStorage.setItem('bookmarks', '[]');
    updateBookmarkBadge();
    renderBookmarks();
}

function renderBookmarks() {
    const container = document.getElementById('bookmarksList');
    if (!container) return;
    const saved = allOpportunities.filter(j => bookmarkedIds.has(String(j.id)));
    if (!saved.length) {
        container.innerHTML = '<p class="workflow-state">You have no saved opportunities.</p>';
        return;
    }
    renderJobCards(saved, container, false);
}

// ==========================================
// APPLICATIONS
// ==========================================
async function loadApplications() {
    const tbody = document.getElementById('applicationsList');
    tbody.innerHTML = '<tr role="row"><td role="cell" colspan="6" style="text-align:center;padding:2rem;">Loading...</td></tr>';

    try {
        const res = await authenticatedFetch('/applications/my');
        const responseData = await safeJson(res, []);
        const apps = Array.isArray(responseData) ? responseData : (responseData.data || []);

        if (!apps.length) {
            tbody.innerHTML = '<tr role="row"><td role="cell" colspan="6" style="text-align:center;padding:3rem;color:var(--text-muted);">No applications yet.</td></tr>';
            return;
        }

        tbody.innerHTML = apps.map(app => {
            const statusClass = getApplicationStatusClass(app.status);
            const canWithdraw = app.status === 'Applied';
            return `
                <tr class="app-row" role="row">
                    <td role="cell" data-label="Company" style="font-weight:600;">${escapeHtml(app.company_name)}</td>
                    <td role="cell" data-label="Role">${escapeHtml(app.role || '—')}</td>
                    <td role="cell" data-label="Status">
                        <span class="record-status ${statusClass}">
                            ${escapeHtml(app.status)}
                        </span>
                    </td>
                    <td role="cell" data-label="Notes / override" style="font-size:var(--type-secondary);color:var(--text-muted);">
                        ${app.is_admin_override ? `<span class="tag">Admin override: ${escapeHtml(app.override_reason)}</span>` : ''}
                        ${app.admin_reason ? `<div>${escapeHtml(app.admin_reason)}</div>` : (!app.is_admin_override ? '—' : '')}
                    </td>
                    <td role="cell" data-label="Date" style="font-size:var(--type-secondary);color:var(--text-muted);">${app.applied_at ? new Date(app.applied_at).toLocaleDateString('en-IN') : '—'}</td>
                    <td role="cell" data-label="Action">
                        ${canWithdraw
                            ? `<button onclick="withdrawApp('${app.id}')" class="btn btn-outline btn-withdraw">Withdraw</button>`
                            : `<span style="color:var(--text-muted);font-size:var(--type-secondary);" title="Locked once processed">Locked</span>`}
                    </td>
                </tr>`;
        }).join('');
    } catch (err) {
        tbody.innerHTML = '<tr role="row"><td role="cell" colspan="6" style="text-align:center;color:var(--danger-text);">Failed to load applications.</td></tr>';
    }
}

function getApplicationStatusClass(status) {
    const s = (status || '').toLowerCase();
    if (s === 'shortlisted' || s === 'offered') return 'status-positive';
    if (s.includes('rejected') || s.includes('revoked')) return 'status-negative';
    return 'status-neutral';
}

async function withdrawApp(appId) {
    if (!confirm('Withdraw this application?')) return;
    try {
        const res = await authenticatedFetch(`/applications/${appId}`, { method: 'DELETE' });
        if (res.ok || res.status === 204) {
            showToast('Application withdrawn.', 'info');
            loadApplications();
            loadJobs();
            loadDashboardStats();
        } else {
            const d = await safeJson(res);
            showToast(getErrorMessage(d, 'Could not withdraw.'), 'error');
        }
    } catch (_) {
        showToast('Network error.', 'error');
    }
}

// ==========================================
// DASHBOARD STATS
// ==========================================
async function loadDashboardStats() {
    try {
        const res = await authenticatedFetch('/stats/dashboard');
        if (!res.ok) return;
        const { data } = await safeJson(res);
        animateCounter(document.getElementById('statApplied'), data.total || 0);
        animateCounter(document.getElementById('statShortlisted'), data.shortlisted || 0);
        animateCounter(document.getElementById('statOffered'), data.offered || 0);
        animateCounter(document.getElementById('statVerified'), data.verifiedSkills || 0);
        updateProfileScoreBar(data.profileScore || 0);

        const banner = document.getElementById('jobsOfferBanner');
        if (banner) {
            if ((data.offered || 0) >= (data.maxOffers || 2)) {
                banner.textContent = `You have reached the ${data.maxOffers || 2}-offer limit for this academic year. You cannot submit new applications.`;
                banner.classList.remove('hidden');
            } else {
                banner.classList.add('hidden');
            }
        }
    } catch (_) {}
}

function updateProfileScoreBar(score) {
    const bar = document.getElementById('profileScoreBar');
    const label = document.getElementById('profileScoreLabel');
    const hint = document.getElementById('profileScoreHint');
    if (bar) {
        bar.style.width = score + '%';
    }
    if (label) label.innerText = score + '%';
    if (hint) {
        if (score < 45) hint.innerText = 'Submit academic marks for Exam verification, sign consent, and build your ATS resume.';
        else if (score < 75) hint.innerText = 'Verify skills via AI Quiz and complete your Resume Builder to reach 100%.';
        else hint.innerText = 'Strong placement profile! Keep verifying key skills.';
    }
}

// ==========================================
// PROFILE (Marks, Consent & Scorecard)
// ==========================================
function toggleProfileDse() {
    const isDse = document.getElementById('profIsDse').value === 'true';
    document.getElementById('profTwelfthWrap').classList.toggle('hidden', isDse);
    document.getElementById('profDiplomaWrap').classList.toggle('hidden', !isDse);
}

async function loadProfile() {
    try {
        const res = await authenticatedFetch('/profile/me');
        if (!res.ok) return;
        const json = await safeJson(res);
        const data = json.data || {};

        currentUser = {
            ...currentUser,
            ...data,
            skills: data.skills || [],
            verified_skills: data.verified_skills || []
        };
        localStorage.setItem('user', JSON.stringify(currentUser));
        initUI();

        const yrPill = document.getElementById('activeYearPill');
        if (yrPill && data.active_academic_year) yrPill.textContent = `AY ${data.active_academic_year}`;
        const sub = document.getElementById('profileHeaderSub');
        if (sub && data.active_academic_year) sub.textContent = `Active Academic Year: ${data.active_academic_year} | ${data.email}`;

        const rec = data.academic_record || {};
        document.getElementById('profFullName').value = data.full_name || '';
        document.getElementById('profRollNo').value = rec.roll_number || '';
        if (rec.branch_id) document.getElementById('profBranch').value = rec.branch_id;
        document.getElementById('profStudyYear').value = rec.study_year || 4;
        document.getElementById('profIsDse').value = rec.is_dse ? 'true' : 'false';
        toggleProfileDse();
        document.getElementById('profBatchYear').value = rec.batch_year || '';
        document.getElementById('profTenth').value = rec.tenth_pct ?? '';
        document.getElementById('profTwelfth').value = rec.twelfth_pct ?? '';
        document.getElementById('profDiploma').value = rec.diploma_pct ?? '';
        document.getElementById('profAggregate').value = rec.aggregate_pct ?? '';
        document.getElementById('profCgpa').value = rec.cgpa ?? '';
        document.getElementById('profAtkt').value = rec.active_atkt_count ?? '';

        document.getElementById('profCareerPref').value = rec.career_preference || 'Placement';
        document.getElementById('profEnglishGrad').value = rec.english_gradation || '';
        document.getElementById('profExpCompanies').value = (rec.expected_companies || []).join(', ');
        document.getElementById('profExpLocations').value = (rec.expected_locations || []).join(', ');
        document.getElementById('profExpPackage').value = rec.expected_package_lpa ?? '';
        document.getElementById('profConsentSigned').checked = !!rec.consent_signed;

        // Lock academic fields if Exam Section verified & locked
        const marksLocked = !!rec.marks_locked;
        ['profRollNo', 'profBranch', 'profStudyYear', 'profIsDse', 'profBatchYear', 'profTenth', 'profTwelfth', 'profDiploma', 'profAggregate', 'profCgpa', 'profAtkt']
            .forEach(id => { const el = document.getElementById(id); if (el) el.disabled = marksLocked; });
        const submitBtn = document.getElementById('btnSubmitVerification');
        if (submitBtn) submitBtn.classList.toggle('hidden', marksLocked);

        const verBanner = document.getElementById('examVerificationBanner');
        const remBanner = document.getElementById('examRemarkBanner');
        const vst = rec.verification_status || 'Pending';
        if (verBanner) {
            verBanner.className = `elig-pill ${vst === 'Verified' ? 'elig-ok' : 'elig-no'}`;
            verBanner.innerHTML = vst === 'Verified' ? '<i class="fas fa-lock"></i> Exam-Verified & Locked' : `<i class="fas fa-clock"></i> ${escapeHtml(vst)}`;
        }
        if (remBanner) {
            if (rec.exam_remark) {
                remBanner.innerHTML = `<strong>Exam Section Remark:</strong> ${escapeHtml(rec.exam_remark)}`;
                remBanner.classList.remove('hidden');
            } else {
                remBanner.classList.add('hidden');
            }
        }

        // Lock consent & career track if active apps exist (Loophole 1.3)
        const cLock = !!data.consent_locked;
        document.getElementById('consentLockNotice')?.classList.toggle('hidden', !cLock);
        ['profCareerPref', 'profConsentSigned', 'profEnglishGrad'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.disabled = cLock;
        });

        renderEligibilityScorecard(data.eligibility_scorecard);
    } catch (e) {
        console.warn('loadProfile error', e);
    }
}

function renderEligibilityScorecard(sc) {
    const grid = document.getElementById('eligibilityScorecardGrid');
    const overall = document.getElementById('scorecardOverallBadge');
    if (!grid || !sc) return;

    if (overall) {
        overall.className = `elig-pill ${sc.overall_ready ? 'elig-ok' : 'elig-no'}`;
        overall.innerHTML = sc.overall_ready
            ? '<i class="fas fa-check-circle"></i> Drive Ready'
            : '<i class="fas fa-exclamation-circle"></i> Action Needed';
    }
    grid.innerHTML = (sc.gates || []).map(g => `
        <div class="gate-card ${g.passed ? 'ok' : 'fail'}">
            <i class="fas ${g.passed ? 'fa-check-circle' : 'fa-times-circle'}"></i>
            <div>
                <div style="font-weight:700;">${escapeHtml(g.label)}</div>
                <div style="font-size:var(--type-secondary);opacity:0.85;">${escapeHtml(g.detail)}</div>
            </div>
        </div>
    `).join('');
}

async function saveProfile(submitForVerification = false) {
    const isDse = document.getElementById('profIsDse').value === 'true';
    const numOrNull = id => {
        const el = document.getElementById(id);
        return (!el || el.disabled || el.value === '') ? null : parseFloat(el.value);
    };
    const intOrNull = id => {
        const el = document.getElementById(id);
        return (!el || el.disabled || el.value === '') ? null : parseInt(el.value, 10);
    };

    const payload = {
        full_name: document.getElementById('profFullName').value.trim(),
        submit_for_verification: submitForVerification,
        expected_companies: document.getElementById('profExpCompanies').value.split(',').map(s => s.trim()).filter(Boolean),
        expected_locations: document.getElementById('profExpLocations').value.split(',').map(s => s.trim()).filter(Boolean),
        expected_package_lpa: document.getElementById('profExpPackage').value !== '' ? parseFloat(document.getElementById('profExpPackage').value) : null,
    };

    if (!document.getElementById('profTenth').disabled) {
        payload.roll_number = document.getElementById('profRollNo').value.trim();
        payload.branch_id = document.getElementById('profBranch').value || null;
        payload.study_year = parseInt(document.getElementById('profStudyYear').value, 10);
        payload.is_dse = isDse;
        payload.batch_year = intOrNull('profBatchYear');
        payload.tenth_pct = numOrNull('profTenth');
        payload.twelfth_pct = isDse ? null : numOrNull('profTwelfth');
        payload.diploma_pct = isDse ? numOrNull('profDiploma') : null;
        payload.aggregate_pct = numOrNull('profAggregate');
        payload.cgpa = numOrNull('profCgpa');
        payload.active_atkt_count = intOrNull('profAtkt');
    }

    if (!document.getElementById('profConsentSigned').disabled) {
        payload.career_preference = document.getElementById('profCareerPref').value;
        payload.english_gradation = document.getElementById('profEnglishGrad').value || null;
        payload.consent_signed = document.getElementById('profConsentSigned').checked;
    }

    try {
        const res = await authenticatedFetch('/profile/me', {
            method: 'PUT',
            body: JSON.stringify(payload),
        });
        const json = await safeJson(res);
        if (res.ok) {
            showToast(submitForVerification ? 'Marks submitted for Exam Section verification!' : 'Profile saved.', 'success');
            await Promise.all([loadProfile(), loadJobs(), loadDashboardStats()]);
        } else {
            showToast(getErrorMessage(json, 'Failed to update profile.'), 'error', 5000);
        }
    } catch (e) {
        showToast('Network error saving profile.', 'error');
    }
}

// ==========================================
// IN-PORTAL RESUME BUILDER
// ==========================================
async function loadResumeBuilder() {
    try {
        const res = await authenticatedFetch('/resume/me');
        if (!res.ok) return;
        const json = await safeJson(res);
        const d = json.data || {};
        const r = d.resume || {};

        resumeState = {
            headline: r.headline || '',
            career_objective: r.career_objective || '',
            phone: r.phone || '',
            linkedin_url: r.linkedin_url || '',
            github_url: r.github_url || '',
            portfolio_url: r.portfolio_url || '',
            projects: Array.isArray(r.projects) ? r.projects : [],
            experience: Array.isArray(r.experience) ? r.experience : [],
            certifications: Array.isArray(r.certifications) ? r.certifications : [],
            achievements: Array.isArray(r.achievements) ? r.achievements : [],
            skills: Array.isArray(d.self_reported_skills) ? d.self_reported_skills : [],
            verified_skills: Array.isArray(d.verified_skills) ? d.verified_skills : [],
            academics: d.academics || {},
            selected_template: d.selected_template || 'ats-classic',
            full_name: d.full_name || currentUser.full_name,
            email: d.email || currentUser.email,
        };

        document.getElementById('resHeadline').value = resumeState.headline;
        document.getElementById('resPhone').value = resumeState.phone;
        document.getElementById('resLinkedin').value = resumeState.linkedin_url;
        document.getElementById('resGithub').value = resumeState.github_url;
        document.getElementById('resPortfolio').value = resumeState.portfolio_url;
        document.getElementById('resObjective').value = resumeState.career_objective;
        document.getElementById('resTemplate').value = resumeState.selected_template;

        renderSkills(resumeState.skills, resumeState.verified_skills);
        renderResumeLists();
        renderLiveAtsPreview();
    } catch (e) {
        console.warn('loadResumeBuilder error', e);
    }
}

function renderSkills(allSkills, verifiedSkills) {
    const container = document.getElementById('skills-container');
    if (!container) return;
    if (!Array.isArray(allSkills) || allSkills.length === 0) {
        container.innerHTML = '<p style="color:var(--text-muted);font-size:var(--type-secondary);">No skills added yet. Pick skills above and verify them with AI Quiz.</p>';
        return;
    }
    container.innerHTML = '';
    allSkills.forEach(skill => {
        const verified = (verifiedSkills || []).some(v => v.toLowerCase() === skill.toLowerCase());
        const pill = document.createElement('div');
        pill.className = verified ? 'skill-pill verified' : 'skill-pill';
        pill.innerHTML = verified
            ? `${escapeHtml(skill)} <i class="fas fa-certificate" title="Portal Verified"></i> <button type="button" onclick="removeSkillFromBuilder('${escapeHtml(skill)}')" style="background:none;border:none;cursor:pointer;color:inherit;opacity:0.65;">×</button>`
            : `${escapeHtml(skill)} <button type="button" onclick="startVerification('${escapeHtml(skill)}')" class="verify-btn">Verify</button> <button type="button" onclick="removeSkillFromBuilder('${escapeHtml(skill)}')" style="background:none;border:none;cursor:pointer;color:inherit;opacity:0.65;">×</button>`;
        container.appendChild(pill);
    });
}

function addSkillFromPicker() {
    const input = document.getElementById('skillPickerInput');
    const val = (input.value || '').trim();
    if (!val) return;
    if (!resumeState.skills.some(s => s.toLowerCase() === val.toLowerCase())) {
        const unverifiedCount = resumeState.skills.filter(
            s => !resumeState.verified_skills.some(v => v.toLowerCase() === s.toLowerCase())
        ).length;
        if (unverifiedCount >= 15) {
            showToast('Maximum 15 unverified self-reported skills allowed. Verify existing skills first!', 'warning');
            return;
        }
        resumeState.skills.push(val);
    }
    input.value = '';
    renderSkills(resumeState.skills, resumeState.verified_skills);
    renderLiveAtsPreview();
}

function removeSkillFromBuilder(skill) {
    resumeState.skills = resumeState.skills.filter(s => s.toLowerCase() !== skill.toLowerCase());
    resumeState.verified_skills = resumeState.verified_skills.filter(s => s.toLowerCase() !== skill.toLowerCase());
    renderSkills(resumeState.skills, resumeState.verified_skills);
    renderLiveAtsPreview();
}

function addResumeItem(kind) {
    if (kind === 'projects') resumeState.projects.push({ title: '', role: '', tech_stack: '', duration: '', description: '', link: '' });
    if (kind === 'experience') resumeState.experience.push({ role: '', organization: '', duration: '', description: '' });
    if (kind === 'certifications') resumeState.certifications.push({ name: '', issuer: '', year: '' });
    if (kind === 'achievements') resumeState.achievements.push({ title: '', year: '', description: '' });
    renderResumeLists();
    renderLiveAtsPreview();
}

function removeResumeItem(kind, idx) {
    resumeState[kind].splice(idx, 1);
    renderResumeLists();
    renderLiveAtsPreview();
}

function updateResumeItemField(kind, idx, field, val) {
    if (resumeState[kind] && resumeState[kind][idx]) {
        resumeState[kind][idx][field] = val;
        renderLiveAtsPreview();
    }
}

function renderResumeLists() {
    const pDiv = document.getElementById('resProjectsList');
    if (pDiv) {
        pDiv.innerHTML = resumeState.projects.map((p, i) => `
            <div class="dyn-item-card">
                <div style="display:flex;justify-content:space-between;margin-bottom:8px;">
                    <strong>Project #${i + 1}</strong>
                    <button type="button" class="btn-icon-danger" onclick="removeResumeItem('projects', ${i})"><i class="fas fa-trash"></i></button>
                </div>
                <div class="form-grid">
                    <input class="form-input" placeholder="Project Title" value="${escapeHtml(p.title || '')}" oninput="updateResumeItemField('projects', ${i}, 'title', this.value)">
                    <input class="form-input" placeholder="Tech Stack (e.g. FastAPI, React)" value="${escapeHtml(p.tech_stack || '')}" oninput="updateResumeItemField('projects', ${i}, 'tech_stack', this.value)">
                    <input class="form-input" placeholder="Role" value="${escapeHtml(p.role || '')}" oninput="updateResumeItemField('projects', ${i}, 'role', this.value)">
                    <input class="form-input" placeholder="Duration / Link" value="${escapeHtml(p.duration || '')}" oninput="updateResumeItemField('projects', ${i}, 'duration', this.value)">
                </div>
                <textarea class="form-input" rows="2" style="margin-top:8px;" placeholder="Key impact & deliverables..." oninput="updateResumeItemField('projects', ${i}, 'description', this.value)">${escapeHtml(p.description || '')}</textarea>
            </div>
        `).join('');
    }

    const eDiv = document.getElementById('resExperienceList');
    if (eDiv) {
        eDiv.innerHTML = resumeState.experience.map((ex, i) => `
            <div class="dyn-item-card">
                <div style="display:flex;justify-content:space-between;margin-bottom:8px;">
                    <strong>Experience #${i + 1}</strong>
                    <button type="button" class="btn-icon-danger" onclick="removeResumeItem('experience', ${i})"><i class="fas fa-trash"></i></button>
                </div>
                <div class="form-grid">
                    <input class="form-input" placeholder="Role / Title" value="${escapeHtml(ex.role || '')}" oninput="updateResumeItemField('experience', ${i}, 'role', this.value)">
                    <input class="form-input" placeholder="Organization" value="${escapeHtml(ex.organization || '')}" oninput="updateResumeItemField('experience', ${i}, 'organization', this.value)">
                    <input class="form-input" placeholder="Duration (e.g. May–Jul 2026)" value="${escapeHtml(ex.duration || '')}" oninput="updateResumeItemField('experience', ${i}, 'duration', this.value)">
                </div>
                <textarea class="form-input" rows="2" style="margin-top:8px;" placeholder="Summary of work..." oninput="updateResumeItemField('experience', ${i}, 'description', this.value)">${escapeHtml(ex.description || '')}</textarea>
            </div>
        `).join('');
    }

    const cDiv = document.getElementById('resCertificationsList');
    if (cDiv) {
        cDiv.innerHTML = resumeState.certifications.map((c, i) => `
            <div class="dyn-item-card dyn-row-4">
                <input class="form-input" placeholder="Certification Name" value="${escapeHtml(c.name || '')}" oninput="updateResumeItemField('certifications', ${i}, 'name', this.value)">
                <input class="form-input" placeholder="Issuer" value="${escapeHtml(c.issuer || '')}" oninput="updateResumeItemField('certifications', ${i}, 'issuer', this.value)">
                <input class="form-input" placeholder="Year" value="${escapeHtml(c.year || '')}" oninput="updateResumeItemField('certifications', ${i}, 'year', this.value)">
                <button type="button" class="btn-icon-danger" onclick="removeResumeItem('certifications', ${i})"><i class="fas fa-trash"></i></button>
            </div>
        `).join('');
    }

    const aDiv = document.getElementById('resAchievementsList');
    if (aDiv) {
        aDiv.innerHTML = resumeState.achievements.map((a, i) => `
            <div class="dyn-item-card dyn-row-4-alt">
                <input class="form-input" placeholder="Achievement Title" value="${escapeHtml(a.title || '')}" oninput="updateResumeItemField('achievements', ${i}, 'title', this.value)">
                <input class="form-input" placeholder="Year" value="${escapeHtml(a.year || '')}" oninput="updateResumeItemField('achievements', ${i}, 'year', this.value)">
                <input class="form-input" placeholder="Details" value="${escapeHtml(a.description || '')}" oninput="updateResumeItemField('achievements', ${i}, 'description', this.value)">
                <button type="button" class="btn-icon-danger" onclick="removeResumeItem('achievements', ${i})"><i class="fas fa-trash"></i></button>
            </div>
        `).join('');
    }
}

function renderLiveAtsPreview() {
    const preview = document.getElementById('atsLivePreview');
    if (!preview) return;
    const headline = document.getElementById('resHeadline')?.value || '';
    const phone = document.getElementById('resPhone')?.value || '';
    const li = document.getElementById('resLinkedin')?.value || '';
    const gh = document.getElementById('resGithub')?.value || '';
    const obj = document.getElementById('resObjective')?.value || '';
    const tpl = document.getElementById('resTemplate')?.value || 'ats-classic';
    const accent = tpl === 'ats-modern' ? '#1a7a32' : tpl === 'ats-compact' ? '#1e3a8a' : '#1e293b';

    const acad = resumeState.academics || {};
    const vSkills = resumeState.verified_skills || [];
    const selfOnly = (resumeState.skills || []).filter(s => !vSkills.some(v => v.toLowerCase() === s.toLowerCase()));

    const secLabel = acad.is_dse ? 'Diploma %' : '12th %';
    const secVal = acad.is_dse ? acad.diploma_pct : acad.twelfth_pct;

    preview.innerHTML = `
        <div style="border-bottom:2px solid ${accent};padding-bottom:8px;margin-bottom:8px;">
            <div style="font-size:1.25rem;font-weight:800;color:${accent};">${escapeHtml(resumeState.full_name || 'Student')}</div>
            ${headline ? `<div style="font-weight:600;color:#475569;font-size:0.85rem;">${escapeHtml(headline)}</div>` : ''}
            <div style="font-size:0.76rem;color:#64748b;margin-top:3px;">${escapeHtml([resumeState.email, phone, li, gh].filter(Boolean).join(' | '))}</div>
        </div>
        ${obj ? `<div class="ats-sec-hdr" style="color:${accent};">Career Objective</div><p>${escapeHtml(obj)}</p>` : ''}
        <div class="ats-sec-hdr" style="color:${accent};">Academic Credentials (${acad.verification_status === 'Verified' ? 'Exam-Verified*' : 'Pending Verification'})</div>
        <div style="font-size:0.78rem;color:#334155;">
            <b>${escapeHtml(acad.branch_name || acad.branch_code || 'Engineering')}</b> • Year ${acad.study_year || '—'} • ${acad.is_dse ? 'DSE' : 'Regular'}<br>
            10th: <b>${acad.tenth_pct ?? '—'}%</b> | ${secLabel}: <b>${secVal ?? '—'}%</b> | Aggregate: <b>${acad.aggregate_pct ?? '—'}%</b> | CGPA: <b>${acad.cgpa ?? '—'}</b> | ATKTs: <b>${acad.active_atkt_count ?? '—'}</b>
        </div>
        <div class="ats-sec-hdr" style="color:${accent};">Technical Skills</div>
        <div style="font-size:0.8rem;">
            <b>Verified Skills (Portal Assessed):</b> ${escapeHtml(vSkills.join(', ') || 'None yet')}<br>
            ${selfOnly.length ? `<b>Additional Self-Reported Skills:</b> ${escapeHtml(selfOnly.join(', '))}` : ''}
        </div>
        ${resumeState.projects.length ? `<div class="ats-sec-hdr" style="color:${accent};">Projects</div>` +
            resumeState.projects.map(p => `<div style="margin-bottom:5px;"><b>${escapeHtml(p.title)}</b> ${p.tech_stack ? `<i>(${escapeHtml(p.tech_stack)})</i>` : ''}<br>${escapeHtml(p.description)}</div>`).join('') : ''}
        ${resumeState.experience.length ? `<div class="ats-sec-hdr" style="color:${accent};">Experience</div>` +
            resumeState.experience.map(ex => `<div style="margin-bottom:5px;"><b>${escapeHtml(ex.role)}</b> – ${escapeHtml(ex.organization)} (${escapeHtml(ex.duration)})<br>${escapeHtml(ex.description)}</div>`).join('') : ''}
        ${resumeState.certifications.length ? `<div class="ats-sec-hdr" style="color:${accent};">Certifications</div>` +
            resumeState.certifications.map(c => `<div>• ${escapeHtml(c.name)} (${escapeHtml(c.issuer)} ${escapeHtml(c.year)})</div>`).join('') : ''}
    `;
}

async function saveResumeBuilder() {
    const payload = {
        headline: document.getElementById('resHeadline').value.trim(),
        phone: document.getElementById('resPhone').value.trim(),
        linkedin_url: document.getElementById('resLinkedin').value.trim(),
        github_url: document.getElementById('resGithub').value.trim(),
        portfolio_url: document.getElementById('resPortfolio').value.trim(),
        career_objective: document.getElementById('resObjective').value.trim(),
        selected_template: document.getElementById('resTemplate').value,
        projects: resumeState.projects,
        experience: resumeState.experience,
        certifications: resumeState.certifications,
        achievements: resumeState.achievements,
        skills: resumeState.skills,
    };

    try {
        const res = await authenticatedFetch('/resume/me', {
            method: 'PUT',
            body: JSON.stringify(payload),
        });
        const json = await safeJson(res);
        if (res.ok) {
            showToast('Resume saved.', 'success');
            await Promise.all([loadResumeBuilder(), loadProfile(), loadDashboardStats(), loadJobs()]);
        } else {
            showToast(getErrorMessage(json, 'Failed to save resume.'), 'error');
        }
    } catch (_) {
        showToast('Network error saving resume.', 'error');
    }
}

async function downloadServerResumePdf() {
    showToast('Generating official server-verified ATS PDF...', 'info');
    try {
        await downloadAuthenticatedFile('/resume/me/pdf', 'Official_ATS_Resume.pdf');
        showToast('Official ATS Resume PDF downloaded!', 'success');
    } catch (e) {
        showToast(e.message || 'Failed to download PDF.', 'error');
    }
}

// ==========================================
// SERVER-SIDE AI QUIZ & VERIFICATION
// ==========================================
async function startVerification(skill) {
    currentQuizSkill = skill;
    currentQuizSessionId = null;
    const modal = document.getElementById('quizModal');
    const loading = document.getElementById('quizLoading');
    const questionsDiv = document.getElementById('quizQuestions');
    const resultDiv = document.getElementById('quizResult');

    modal.classList.remove('hidden');
    loading.classList.remove('hidden');
    questionsDiv.classList.add('hidden');
    resultDiv.classList.add('hidden');

    try {
        const res = await authenticatedFetch('/ai/quiz', {
            method: 'POST',
            body: JSON.stringify({ skill })
        });
        const data = await safeJson(res);
        if (!res.ok) {
            closeModal();
            showToast(getErrorMessage(data, 'Cannot start quiz right now.'), 'warning', 6000);
            return;
        }
        if (data.quiz && data.quiz.length > 0 && data.session_id) {
            currentQuizSessionId = data.session_id;
            currentQuizData = data.quiz;
            loading.classList.add('hidden');
            questionsDiv.classList.remove('hidden');
            renderQuizForm(skill, data.quiz);
            startQuizTimer(5 * 60);
        } else {
            throw new Error('Empty quiz');
        }
    } catch (err) {
        closeModal();
        showToast('Failed to generate quiz.', 'error');
    }
}

function startQuizTimer(seconds) {
    const badge = document.getElementById('quizTimerBadge');
    const display = document.getElementById('timerDisplay');
    if (!badge || !display) return;
    badge.classList.remove('hidden');
    clearInterval(quizTimerInterval);
    let remaining = seconds;
    quizTimerInterval = setInterval(() => {
        remaining--;
        const m = Math.floor(remaining / 60);
        const s = remaining % 60;
        display.innerText = `${m}:${s.toString().padStart(2, '0')}`;
        if (remaining <= 60) { badge.style.background = 'var(--warn-bg)'; badge.style.color = 'var(--warn-text)'; }
        if (remaining <= 0) {
            clearInterval(quizTimerInterval);
            showToast('Time is up! Auto-submitting...', 'warning');
            submitQuiz(true);
        }
    }, 1000);
}

function renderQuizForm(skill, questions) {
    document.getElementById('quizSkillTitle').innerText = `Skill: ${skill}`;
    const form = document.getElementById('quizForm');
    form.innerHTML = '';
    questions.forEach((q, index) => {
        const qDiv = document.createElement('div');
        qDiv.className = 'quiz-question';
        const optionsHtml = q.options.map((opt, optIndex) => `
            <label class="quiz-option">
                <input type="radio" name="q${index}" value="${optIndex}" onchange="updateQuizProgress(${questions.length})">
                <span class="option-text">${escapeHtml(opt)}</span>
            </label>`).join('');
        qDiv.innerHTML = `<p style="font-weight:600;margin-bottom:10px;">${index + 1}. ${escapeHtml(q.question)}</p>${optionsHtml}`;
        form.appendChild(qDiv);
    });
}

function updateQuizProgress(total) {
    const answered = document.querySelectorAll('#quizForm input[type="radio"]:checked').length;
    const fill = document.getElementById('quizProgressFill');
    if (fill) fill.style.width = ((answered / total) * 100) + '%';
}

async function submitQuiz(isTimeout = false) {
    if (!currentQuizData || !currentQuizSessionId) return;
    const answers = [];
    let allAnswered = true;
    currentQuizData.forEach((_, index) => {
        const selected = document.querySelector(`input[name="q${index}"]:checked`);
        if (!selected) { allAnswered = false; answers.push(-1); }
        else answers.push(parseInt(selected.value, 10));
    });

    if (!allAnswered && !isTimeout) {
        showToast('Please answer all questions before submitting.', 'warning');
        return;
    }

    clearInterval(quizTimerInterval);
    document.getElementById('quizTimerBadge')?.classList.add('hidden');

    try {
        const res = await authenticatedFetch('/skills/submit', {
            method: 'POST',
            body: JSON.stringify({ session_id: currentQuizSessionId, answers })
        });
        const data = await safeJson(res);
        if (!res.ok) {
            showToast(getErrorMessage(data, 'Quiz submission failed.'), 'error');
            return;
        }

        document.getElementById('quizQuestions').classList.add('hidden');
        document.getElementById('quizResult').classList.remove('hidden');

        const resultTitle = document.getElementById('resultTitle');
        const resultMessage = document.getElementById('resultMessage');
        const retryBtn = document.getElementById('retryBtn');
        const matchContainer = document.getElementById('quizResultMatchContainer');
        if (matchContainer) matchContainer.innerHTML = '';

        const score = data.score ?? 0;
        const total = data.total ?? 5;
        const passed = !!data.passed;

        if (passed) {
            resultTitle.innerText = 'Skill verified';
            resultMessage.innerText = `Score: ${score}/${total}. ${currentQuizSkill} is now verified.`;
            showToast(`${currentQuizSkill} verified.`, 'success', 6000);

            if (!currentUser.verified_skills) currentUser.verified_skills = [];
            if (!currentUser.verified_skills.some(v => v.toLowerCase() === currentQuizSkill.toLowerCase())) {
                currentUser.verified_skills.push(currentQuizSkill);
            }
            localStorage.setItem('user', JSON.stringify(currentUser));
            await Promise.all([loadResumeBuilder(), loadJobs(), loadDashboardStats()]);

            if (data.topMatches?.length && matchContainer) {
                matchContainer.innerHTML = `
                    <div style="padding:12px 0;text-align:left;">
                        <div style="font-weight:600;margin-bottom:6px;">Matching opportunities</div>
                        ${data.topMatches.slice(0, 3).map(m => `
                            <div style="padding:8px 0;border-top:1px solid var(--border);">
                                <b>${escapeHtml(m.company_name)}</b> – ${escapeHtml(m.role_title)} (${m.matchPercentage}% Match)
                            </div>`).join('')}
                    </div>`;
            }
        } else {
            resultTitle.innerText = 'Skill not yet verified';
            resultMessage.innerText = `You scored ${score}/${total}. You need 4/5 to pass.`;
            if (retryBtn) retryBtn.style.display = 'inline-flex';
            showStudyResources(currentQuizSkill);
        }

        await fetchAIFeedback(currentQuizSkill, score, total);
    } catch (e) {
        showToast('Server error grading quiz.', 'error');
    }
}

function showStudyResources(skill) {
    const box = document.getElementById('studyResourcesBox');
    const list = document.getElementById('studyResourcesList');
    if (!box || !list) return;
    const resources = [
        { label: `Free ${skill} Course`, url: 'https://www.freecodecamp.org', icon: 'fa-graduation-cap' },
        { label: `${skill} on YouTube`, url: `https://www.youtube.com/results?search_query=${encodeURIComponent(skill + ' tutorial')}`, icon: 'fa-play-circle' },
        { label: `${skill} Documentation`, url: 'https://devdocs.io', icon: 'fa-book' }
    ];
    list.innerHTML = resources.map(r => `<a href="${r.url}" target="_blank" rel="noopener" class="resource-link"><i class="fas ${r.icon}"></i> ${escapeHtml(r.label)}</a>`).join('');
    box.classList.remove('hidden');
}

async function fetchAIFeedback(skill, score, total) {
    const box = document.getElementById('aiFeedbackBox');
    const text = document.getElementById('aiFeedbackText');
    if (!box || !text) return;
    box.classList.remove('hidden');
    text.innerText = 'Getting personalized feedback from AI...';
    try {
        const res = await authenticatedFetch('/ai/feedback', {
            method: 'POST',
            body: JSON.stringify({ skill, score, total })
        });
        const data = await safeJson(res);
        if (data.feedback) text.innerText = data.feedback;
        else box.classList.add('hidden');
    } catch (_) {
        box.classList.add('hidden');
    }
}

function retryCurrentSkill() {
    closeModal();
    setTimeout(() => { if (currentQuizSkill) startVerification(currentQuizSkill); }, 300);
}

function closeModal() {
    clearInterval(quizTimerInterval);
    document.getElementById('quizModal')?.classList.add('hidden');
    document.getElementById('quizLoading')?.classList.remove('hidden');
    document.getElementById('quizQuestions')?.classList.add('hidden');
    document.getElementById('quizResult')?.classList.add('hidden');
    const badge = document.getElementById('quizTimerBadge');
    if (badge) { badge.classList.add('hidden'); badge.style.background = ''; badge.style.color = ''; }
    document.getElementById('aiFeedbackBox')?.classList.add('hidden');
    document.getElementById('studyResourcesBox')?.classList.add('hidden');
    const matchContainer = document.getElementById('quizResultMatchContainer');
    if (matchContainer) matchContainer.innerHTML = '';
    const retryBtn = document.getElementById('retryBtn');
    if (retryBtn) retryBtn.style.display = 'none';
    const fill = document.getElementById('quizProgressFill');
    if (fill) fill.style.width = '0%';
}

// ==========================================
// AI SKILL GAP ANALYSIS
// ==========================================
function openSkillGapAnalysis() {
    document.getElementById('skillGapModal').classList.remove('hidden');
    document.getElementById('gapResult').classList.add('hidden');
}

async function runSkillGap() {
    const jobId = document.getElementById('gapJobSelect')?.value;
    if (!jobId) { showToast('Please select an opportunity first.', 'warning'); return; }
    const job = allOpportunities.find(j => String(j.id) === String(jobId));
    if (!job) return;

    const resultDiv = document.getElementById('gapResult');
    resultDiv.classList.remove('hidden');
    resultDiv.innerHTML = `<p class="workflow-state" role="status">Preparing your learning plan…</p>`;

    try {
        const res = await authenticatedFetch('/ai/skill-gap', {
            method: 'POST',
            body: JSON.stringify({ targetRole: job.role_title, requiredSkills: job.required_skills || [] })
        });
        const data = await safeJson(res);
        if (data.gapSkills?.length === 0) {
            resultDiv.innerHTML = `<div style="background:var(--surface-subtle);border:1px solid var(--border);border-radius:var(--radius);padding:1.5rem;text-align:center;"><h3>No skills missing</h3><p>You have all required skills for ${escapeHtml(job.role_title)}.</p></div>`;
            return;
        }
        const plan = data.plan || {};
        const weeks = Array.isArray(plan.weeks) ? plan.weeks : [];
        resultDiv.innerHTML = `
            <div style="padding:1rem 0;color:var(--text);">
                <h3>30-Day Learning Plan</h3>
                <p style="font-size:var(--type-secondary);margin:6px 0 12px;">${escapeHtml(plan.summary || '')}</p>
                <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px;">
                    ${(data.gapSkills || []).map(s => `<span class="skill-chip">${escapeHtml(s)}</span>`).join('')}
                </div>
                ${weeks.map(w => `
                    <div style="padding:10px 0;border-top:1px solid var(--border);">
                        <strong>Week ${w.week}: ${escapeHtml(w.focus || '')}</strong>
                        <p style="font-size:var(--type-secondary);color:var(--text-muted);margin:4px 0;">${escapeHtml(w.goal || '')}</p>
                        ${w.resource ? `<a href="${escapeHtml(w.resource)}" target="_blank" rel="noopener" style="color:var(--primary);font-size:var(--type-secondary);">Open Resource</a>` : ''}
                    </div>`).join('')}
            </div>`;
    } catch (_) {
        resultDiv.innerHTML = `<p style="color:var(--danger-text);text-align:center;">Failed to generate analysis.</p>`;
    }
}

// ==========================================
// ASSESSMENTS & TRAINING TAB
// ==========================================
async function loadTrainingAndAssessments() {
    try {
        const [aRes, tRes] = await Promise.all([
            authenticatedFetch('/assessments/my'),
            authenticatedFetch('/training/my')
        ]);
        const aJson = await safeJson(aRes);
        const tJson = await safeJson(tRes);

        const sum = aJson.summary || {};
        const scoreText = score => score == null ? '—' : `${escapeHtml(score)}%`;
        const interviewScore = sum.mock_count > 0 || sum.mock_pct != null || sum.post_training_pct != null
            ? sum.best_interview_pct : null;
        const aptitudeScore = sum.aptitude_count > 0 ? sum.aptitude_avg : null;
        document.getElementById('studentAssessSummary').innerHTML = `
            <div class="stat-card"><div class="stat-icon stat-icon-blue"><i class="fas fa-user-tie"></i></div><div><div class="stat-number tabular-nums">${scoreText(interviewScore)}</div><div class="stat-label">Best interview score</div></div></div>
            <div class="stat-card"><div class="stat-icon stat-icon-ok"><i class="fas fa-language"></i></div><div><div class="stat-number tabular-nums">${scoreText(sum.language_pct)}</div><div class="stat-label">Language &amp; Soft-Skills</div></div></div>
            <div class="stat-card"><div class="stat-icon stat-icon-warn"><i class="fas fa-calculator"></i></div><div><div class="stat-number tabular-nums">${scoreText(aptitudeScore)}</div><div class="stat-label">Aptitude average</div></div></div>
            <div class="stat-card"><div class="stat-icon stat-icon-ok"><i class="fas fa-award"></i></div><div><div><strong>${sum.grooming_completed ? 'Completed' : 'No completion recorded'}</strong></div><div class="stat-label">Interview &amp; grooming training</div></div></div>
        `;

        const needs = Array.isArray(tJson.needs) ? tJson.needs : [];
        document.getElementById('studentTrainingNeeds').innerHTML = needs.length
            ? `<ul style="padding-inline-start:1.25rem;">${needs.map(need => {
                const reason = String(need.reason || '').replace('English gradation:', 'English level on your profile:')
                    .replace(/\s*<\s*/g, ' is below ').replace(/;\s*/g, '. ');
                return `<li><strong>${escapeHtml(need.category)}</strong><div class="record-meta">${escapeHtml(reason)}</div></li>`;
            }).join('')}</ul>`
            : '<p>No training suggestions right now.</p>';

        const enr = Array.isArray(tJson.enrollments) ? tJson.enrollments : [];
        document.getElementById('studentTrainingSessions').innerHTML = enr.length
            ? enr.map(e => `
                <tr role="row">
                    <td role="cell" data-label="Session"><strong>${escapeHtml(e.title)}</strong></td>
                    <td role="cell" data-label="Category"><span class="tag">${escapeHtml(e.category)}</span></td>
                    <td role="cell" data-label="Schedule / venue">${e.schedule_datetime ? new Date(e.schedule_datetime).toLocaleString('en-IN') : 'TBA'}<br><span style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeHtml(e.venue || '')}</span></td>
                    <td role="cell" data-label="Source and reason" style="font-size:var(--type-secondary);">${escapeHtml(e.assignment_source)} — ${escapeHtml(e.trigger_reason)}</td>
                    <td role="cell" data-label="Status"><span class="record-status ${e.attendance_status === 'Completed' || e.attendance_status === 'Attended' ? 'status-positive' : e.attendance_status === 'Absent' ? 'status-negative' : 'status-neutral'}">${escapeHtml(e.attendance_status)}</span></td>
                </tr>`).join('')
            : '<tr role="row"><td role="cell" colspan="5" style="text-align:center;padding:2rem;color:var(--text-muted);">No training sessions assigned yet.</td></tr>';

        const rows = Array.isArray(aJson.data) ? aJson.data : [];
        document.getElementById('studentAssessmentRows').innerHTML = rows.length
            ? rows.map(r => `
                <tr role="row">
                    <td role="cell" data-label="Assessment type"><strong>${escapeHtml(r.assessment_type)}</strong></td>
                    <td role="cell" data-label="Round">${escapeHtml(r.round_label || '—')}</td>
                    <td role="cell" data-label="Score">${r.score_obtained} / ${r.max_score}</td>
                    <td role="cell" data-label="Percentage"><b>${r.percentage}%</b></td>
                    <td role="cell" data-label="Result"><span class="elig-pill ${r.passed ? 'elig-ok' : 'elig-no'}">${r.passed ? 'Passed' : 'Needs Improvement'}</span></td>
                    <td role="cell" data-label="Date">${r.conducted_on || '—'}</td>
                    <td role="cell" data-label="Remarks" style="font-size:var(--type-secondary);color:var(--text-muted);">${escapeHtml(r.remarks || '—')}</td>
                </tr>`).join('')
            : '<tr role="row"><td role="cell" colspan="7" style="text-align:center;padding:2rem;color:var(--text-muted);">No assessment scores recorded yet.</td></tr>';
    } catch (_) {
        showToast('Failed to load assessments & training.', 'error');
    }
}

// ==========================================
// INDUSTRIAL VISITS TAB
// ==========================================
async function loadStudentVisits() {
    const grid = document.getElementById('studentVisitsList');
    grid.innerHTML = '<div class="loading-state"><i class="fas fa-spinner fa-spin fa-2x"></i></div>';
    try {
        const res = await authenticatedFetch('/visits');
        const json = await safeJson(res);
        const visits = Array.isArray(json.data) ? json.data : [];
        if (!visits.length) {
            grid.innerHTML = '<div class="empty-state"><i class="fas fa-industry" style="font-size:3rem;color:var(--text-muted);"></i><p>No industrial visits scheduled for this year yet.</p></div>';
            return;
        }

        grid.innerHTML = visits.map(v => {
            const reg = v.my_registration;
            const isRegistered = reg && reg.rsvp_status === 'Registered';
            const full = v.max_capacity != null && v.registered_count >= v.max_capacity;
            const deadlinePassed = v.rsvp_deadline && new Date(v.rsvp_deadline) < new Date();
            return `
            <div class="job-card">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                    <span class="tag">${escapeHtml(v.status)}</span>
                    <span style="font-size:var(--type-secondary);color:var(--text-muted);">Seats: <b>${v.registered_count}${v.max_capacity ? '/' + v.max_capacity : ''}</b></span>
                </div>
                <div class="job-content">
                    <div class="job-role">${escapeHtml(v.company_name)}</div>
                    <div class="job-company">${escapeHtml(v.industry_domain || 'Industry Exposure')}</div>
                    <div class="job-meta-line" style="flex-direction:column;align-items:flex-start;gap:4px;">
                        <span><i class="fas fa-calendar"></i> ${new Date(v.visit_date).toLocaleString('en-IN')}</span>
                        <span><i class="fas fa-map-marker-alt"></i> ${escapeHtml(v.venue)}</span>
                        ${v.rsvp_deadline ? `<span><i class="fas fa-hourglass-end"></i> RSVP by ${new Date(v.rsvp_deadline).toLocaleString('en-IN')}</span>` : ''}
                    </div>
                    ${v.itinerary ? `<p style="font-size:var(--type-secondary);color:var(--text-muted);margin-bottom:10px;">${escapeHtml(v.itinerary)}</p>` : ''}
                    ${isRegistered ? `<div style="margin-bottom:8px;"><span class="elig-pill elig-ok">Registered (Attendance: ${escapeHtml(reg.attendance_status)})</span></div>` : ''}
                </div>
                ${v.status === 'Scheduled' && !deadlinePassed ? (
                    isRegistered
                        ? `<button class="btn btn-outline" style="width:100%;justify-content:center;margin-top:auto;" onclick="cancelVisitRsvp('${v.id}')">Cancel RSVP</button>`
                        : `<button class="btn btn-primary apply-btn" ${full ? 'disabled' : ''} onclick="rsvpVisit('${v.id}')">${full ? 'Capacity Full' : 'RSVP / Register'}</button>`
                ) : `<button class="btn btn-disabled" disabled style="width:100%;justify-content:center;margin-top:auto;">RSVP Closed</button>`}
            </div>`;
        }).join('');
    } catch (_) {
        grid.innerHTML = '<div class="empty-state" style="color:var(--danger);">Failed to load industrial visits.</div>';
    }
}

async function rsvpVisit(visitId) {
    try {
        const res = await authenticatedFetch(`/visits/${visitId}/rsvp`, { method: 'POST' });
        const json = await safeJson(res);
        if (res.ok) {
            showToast('RSVP confirmed!', 'success');
            loadStudentVisits();
        } else {
            showToast(getErrorMessage(json, 'Could not RSVP.'), 'error');
        }
    } catch (_) {
        showToast('Network error.', 'error');
    }
}

async function cancelVisitRsvp(visitId) {
    try {
        const res = await authenticatedFetch(`/visits/${visitId}/rsvp`, { method: 'DELETE' });
        const json = await safeJson(res);
        if (res.ok) {
            showToast('RSVP cancelled.', 'info');
            loadStudentVisits();
        } else {
            showToast(getErrorMessage(json, 'Could not cancel RSVP.'), 'error');
        }
    } catch (_) {
        showToast('Network error.', 'error');
    }
}

// ==========================================
// UTILITIES
// ==========================================
function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}
