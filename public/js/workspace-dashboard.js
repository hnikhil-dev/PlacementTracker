const workspaceDashboard = (() => {
    const content = document.getElementById('workspaceDashboardContent');
    const context = document.getElementById('workspaceDashboardContext');
    const refresh = document.getElementById('workspaceDashboardRefresh');
    const esc = escapeAdmin;
    const formatter = new Intl.NumberFormat('en-IN');
    const labelDate = (day, options) => new Intl.DateTimeFormat('en-IN', {
        timeZone: 'UTC', ...options,
    }).format(new Date(day + 'T00:00:00Z'));
    let request, snapshot;

    const metrics = [
        ['current', 'Current students'],
        ['final_year', 'Current final-year students'],
        ['selected', 'Selected students'],
        ['joined', 'Joined students'],
        ['higher_studies', 'Higher studies'],
    ];
    const checks = [
        ['pending_tasks', 'Pending tasks'],
        ['overdue_tasks', 'Overdue tasks'],
        ['attendance', 'Attendance to record'],
        ['company', 'Company follow-ups due'],
        ['missing_proof', 'Active offers without a file'],
        ['alumni_followups', 'Alumni follow-ups due'],
    ];

    function eventList(period, title, bucket, empty) {
        const upcoming = period === 'upcoming';
        const rows = bucket.items.map(item => {
            const day = upcoming ? labelDate(item.day, { day: 'numeric', month: 'short' }) : '';
            const time = item.time ? new Intl.DateTimeFormat('en-IN', {
                hour: 'numeric', minute: '2-digit', timeZone: 'UTC',
            }).format(new Date('2000-01-01T' + item.time + ':00Z')) : 'All day';
            return `<li><div><strong>${esc(item.title)}</strong>
                <p class="record-meta">${[day, time, item.kind, item.venue].filter(Boolean).map(esc).join(' · ')}</p></div></li>`;
        });
        return `<section class="card dashboard-section">
            <div class="dashboard-section-title"><h2>${title}</h2>
                <button type="button" class="btn btn-outline" data-dashboard="${period}">
                    ${bucket.count ? (bucket.count === 1 ? 'View event' : `View all ${formatter.format(bucket.count)} events`) : 'Open calendar'}
                </button>
            </div>
            ${rows.length ? `<ul class="dashboard-list">${rows.join('')}</ul>` : `<p class="dashboard-empty">${empty}</p>`}
        </section>`;
    }

    function render(data) {
        context.textContent = 'Academic year ' + data.year + ' · ' + labelDate(data.date, {
            weekday: 'long', day: 'numeric', month: 'short', year: 'numeric',
        });
        content.innerHTML = `
            <section class="card dashboard-section">
                <h2>Student outcomes</h2>
                <div class="dashboard-figures">
                    ${metrics.map(([key, label]) => `<button type="button" data-dashboard="${key}">
                        <strong>${formatter.format(data.students[key])}</strong><span>${label}</span>
                    </button>`).join('')}
                </div>
            </section>
            <div class="workflow-actions dashboard-actions" aria-label="Quick actions">
                <button class="btn btn-primary" type="button" data-dashboard="post-drive">Post drive</button>
                <button class="btn btn-outline" type="button" data-dashboard="record-placement">Record placement</button>
                <button class="btn btn-outline" type="button" data-dashboard="add-event">Add event</button>
                <button class="btn btn-outline" type="button" data-dashboard="add-task">Add task</button>
            </div>
            <div class="dashboard-columns">
                <div>
                    ${eventList('today', 'Today', data.today, 'Nothing scheduled today.')}
                    ${eventList('upcoming', 'Next 7 days', data.upcoming, 'Nothing scheduled in the next 7 days.')}
                </div>
                <section class="card dashboard-section dashboard-attention">
                    <h2>Needs attention</h2>
                    <ul class="dashboard-list">
                        ${checks.map(([key, label]) => `<li><button type="button" data-dashboard="${key}">
                            <span>${label}</span><strong>${formatter.format(data.attention[key])}</strong>
                        </button></li>`).join('')}
                    </ul>
                </section>
            </div>`;
    }

    async function load() {
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        const year = activeWorkspaceYearId;
        snapshot = null;
        context.textContent = '';
        refresh.disabled = Boolean(year);
        content.setAttribute('aria-busy', String(Boolean(year)));
        content.innerHTML = year ? '<p class="workflow-state" role="status">Loading dashboard…</p>' :
            '<p class="workflow-state">Choose an academic year to view the dashboard.</p>';
        if (!year) return;
        try {
            const query = new URLSearchParams({ academic_year_id: year });
            const result = await authenticatedFetch('/admin/dashboard?' + query, { signal });
            const json = await safeJson(result);
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            if (!result.ok || !json.students || !json.attention) throw new Error();
            snapshot = { year, data: json };
            render(json);
        } catch {
            if (!signal.aborted && year === activeWorkspaceYearId) {
                content.innerHTML = '<p class="workflow-state" role="alert">Could not load the dashboard. Select Refresh to try again.</p>';
            }
        } finally {
            if (!signal.aborted) {
                refresh.disabled = false;
                content.setAttribute('aria-busy', 'false');
            }
        }
    }

    refresh.addEventListener('click', load);
    content.addEventListener('click', event => {
        const action = event.target.closest('button[data-dashboard]')?.dataset.dashboard;
        if (!action || !snapshot || snapshot.year !== activeWorkspaceYearId) return;
        const day = snapshot.data.date;
        const actions = {
            current: ['students', { reset: true }],
            final_year: ['students', { reset: true, studyYear: '4' }],
            selected: ['reports', 'selected'],
            joined: ['reports', 'joined'],
            higher_studies: ['reports', 'higher-studies'],
            today: ['calendar', { day }],
            upcoming: ['calendar', { day, upcoming: true }],
            pending_tasks: ['backlog', { filter: 'Pending' }],
            overdue_tasks: ['backlog', { filter: 'Overdue' }],
            attendance: ['backlog', { reminders: 'attendance' }],
            company: ['backlog', { reminders: 'company' }],
            missing_proof: ['placements', { missingProof: true }],
            alumni_followups: ['alumni', { due: true, cohort: snapshot.year }],
            'post-drive': ['post-job'],
            'record-placement': ['placements', { create: true }],
            'add-event': ['calendar', { day, create: true }],
            'add-task': ['backlog', { create: true }],
        };
        if (!Object.hasOwn(actions, action)) return;
        const result = switchTab(...actions[action]);
        if (result === false) return;
        const heading = document.querySelector('main > :not(.hidden) h1');
        if (heading) {
            heading.tabIndex = -1;
            heading.focus({ preventScroll: true });
        }
    });
    return { load };
})();
