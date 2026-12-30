const alumniUI = (() => {
    const el = id => document.getElementById(id);
    const profile = el('alumniProfile');
    const staff = Boolean(el('alumniRegister'));
    const esc = staff ? escapeAdmin : escapeHtml;
    const activityTypes = ['Employed', 'Higher studies', 'Self-employed', 'Preparing for exams', 'Seeking employment', 'Other'];
    const pageSize = 30;
    const dateFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
    let items = [], currentProfile, openId = null, page = 1, request;
    let changed = false, saving = false, listLoaded = false;
    const localDate = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const dateLabel = value => value ? dateFormat.format(new Date(value.slice(0, 10) + 'T00:00:00Z')) : '';
    const group = parts => parts.filter(Boolean).map(esc).join(' · ');

    function canLeave() {
        if (el('tab-alumni').classList.contains('hidden') || (staff && el('alumniDetail').classList.contains('hidden'))) return true;
        if (saving) return false;
        if (changed) {
            if (!confirm('Discard unsaved alumni changes?')) return false;
            renderProfile(currentProfile);
        }
        changed = false;
        return true;
    }

    function followUpLabel(alumnus) {
        if (!alumnus.follow_up_due_on) return 'Needs first update';
        return (alumnus.follow_up_due ? 'Due ' : 'Scheduled for ') + dateLabel(alumnus.follow_up_due_on);
    }

    function historyList(title, entries, empty) {
        return `<details class="card alumni-section">
            <summary>${title}</summary>
            ${entries.length ? `<ul class="alumni-history">${entries.map(entry => `<li>${entry}</li>`).join('')}</ul>`
                : `<p class="record-meta">${empty}</p>`}
        </details>`;
    }

    function activityForm(activity) {
        const current = activity || {};
        return `<form id="alumniActivityForm" class="alumni-form">
            <div class="alumni-fields">
                <label class="filter-field">Current activity *
                    <select name="activity" class="filter-select" required>
                        <option value="">Choose an activity</option>
                        ${activityTypes.map(type => `<option ${type === current.activity ? 'selected' : ''}>${type}</option>`).join('')}
                    </select>
                </label>
                <label class="filter-field">Company, business or institution
                    <input name="organization" class="form-input" maxlength="255" value="${esc(current.organization || '')}">
                </label>
                <label class="filter-field">Role or course
                    <input name="role_or_course" class="form-input" maxlength="255" value="${esc(current.role_or_course || '')}">
                </label>
                <label class="filter-field">Location
                    <input name="location" class="form-input" maxlength="255" value="${esc(current.location || '')}">
                </label>
                <label class="filter-field">Started on
                    <input name="started_on" class="form-input" type="date" max="${localDate()}" value="${esc(current.started_on || '')}">
                </label>
            </div>
            <label class="filter-field">Additional details
                <textarea name="details" class="form-input" maxlength="1000" rows="2">${esc(current.details || '')}</textarea>
            </label>
            <p class="record-meta">Activity details are visible to the alumnus and placement staff.</p>
            <button class="btn btn-primary alumni-save" type="submit">Save activity</button>
        </form>`;
    }

    function followUpForm(alumnus) {
        return `<form id="alumniFollowUpForm" class="alumni-form">
            <div class="alumni-fields">
                <label class="filter-field">Contact result *
                    <select name="outcome" class="filter-select" required>
                        <option value="">Choose a result</option><option>Reached</option>
                        <option>No response</option><option>Contact details outdated</option>
                    </select>
                </label>
                <label class="filter-field">Next follow-up
                    <input name="next_on" class="form-input" type="date" min="${localDate()}">
                </label>
            </div>
            <p class="record-meta">Leave the date blank to follow up in ${alumnus.activity ? '180 days if reached, or 14 days otherwise' : '14 days'}.</p>
            <label class="filter-field alumni-notes-label">Staff notes
                <textarea name="notes" class="form-input" maxlength="1000" rows="2"></textarea>
            </label>
            <button type="submit" class="btn btn-primary alumni-save">Save follow-up</button>
        </form>`;
    }

    function renderProfile(data, message = '') {
        if (!data) return;
        currentProfile = data;
        const { graduate, activities, college_placements, college_admissions } = data;
        const current = activities[0];
        if (staff) el('alumniTitle').textContent = graduate.full_name;
        el('alumniContext').textContent = [
            'Graduation year ' + graduate.graduation_year, graduate.branch_code,
            graduate.roll_number && 'Roll no. ' + graduate.roll_number,
            staff && graduate.email, staff && !graduate.is_active && 'Sign-in disabled',
        ].filter(Boolean).join(' · ');

        const history = activities.map(item => `
            <strong>${esc(item.activity)}</strong>
            <div>${group([item.organization, item.role_or_course, item.location])}</div>
            ${item.details ? `<div class="alumni-entry-notes">${esc(item.details)}</div>` : ''}
            <div class="record-meta">${group([
                item.started_on && 'Started ' + dateLabel(item.started_on),
                'Recorded ' + dateLabel(item.recorded_at),
                item.recorded_by === 'Staff' ? 'Placement staff' : 'Alumnus',
            ])}</div>`);
        const college = [
            ...college_placements.map(item => `<strong>${esc(item.company_name)}</strong>
                <div class="record-meta">${group([item.role_title, 'Joined', dateLabel(item.joined_on), 'AY ' + item.academic_year])}</div>`),
            ...college_admissions.map(item => `<strong>${esc(item.institution)}</strong>
                <div class="record-meta">${group([item.course, item.country, item.status, item.admission_year])}</div>`),
        ];
        const followUps = staff ? data.follow_ups.map(item => `<strong>${esc(item.outcome)}</strong>
            <div class="record-meta">${group([dateLabel(item.recorded_at), 'Next check ' + dateLabel(item.next_on)])}</div>
            ${item.notes ? `<div class="alumni-entry-notes">${esc(item.notes)}</div>` : ''}`) : [];

        profile.innerHTML = `
            <p class="workflow-context alumni-result" role="status">${esc(message)}</p>
            <div class="card alumni-section">
                <h2>Current activity</h2>
                ${current ? `<p class="alumni-current">${esc(current.activity)}</p>
                    <p>${group([current.organization, current.role_or_course, current.location])}</p>
                    <p class="record-meta">${group([current.started_on && 'Started ' + dateLabel(current.started_on),
                                                     'Last updated ' + dateLabel(current.recorded_at)])}</p>`
                    : '<p class="record-meta">No current activity recorded.</p>'}
                <details class="alumni-edit" ${!current && !staff ? 'open' : ''}>
                    <summary>${current ? 'Update or confirm activity' : 'Record activity'}</summary>
                    ${activityForm(current)}
                </details>
            </div>
            ${staff ? `<div class="card alumni-section">
                <h2>Follow-up</h2><p class="record-meta">${esc(followUpLabel(graduate))}</p>
                <details class="alumni-edit"><summary>Record contact</summary>${followUpForm(graduate)}</details>
            </div>` : ''}
            ${historyList('Activity history', history, 'No activity updates yet.')}
            ${historyList('College records', college, 'No joined placements or confirmed admissions on file.')}
            ${staff ? historyList('Contact history', followUps, 'No contact recorded yet.') : ''}`;
        changed = false;
    }

    async function read(url, signal) {
        const res = await authenticatedFetch(url, { signal });
        const json = await safeJson(res);
        if (!res.ok) throw new Error(getErrorMessage(json, 'Could not load alumni details.'));
        return json;
    }

    async function openProfile(userId, message = '') {
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        openId = userId;
        currentProfile = null;
        changed = false;
        if (staff) {
            el('alumniRegister').classList.add('hidden');
            el('alumniDetail').classList.remove('hidden');
            el('alumniTitle').textContent = 'Alumni record';
            el('alumniContext').textContent = '';
            window.scrollTo(0, 0);
            el('alumniTitle').focus({ preventScroll: true });
        }
        profile.innerHTML = '<p class="workflow-state" role="status">Loading alumni record…</p>';
        try {
            const record = await read(staff ? `/admin/alumni/${userId}` : '/alumni/me', signal);
            if (signal.aborted || !record.data) return;
            renderProfile(record.data, message);
        } catch {
            if (signal.aborted) return;
            profile.innerHTML = '<div class="workflow-state" role="alert">Could not load the alumni record. <button class="btn btn-outline" type="button" data-reload>Try again</button></div>';
        }
    }

    async function loadSelf() {
        try {
            const record = await read('/alumni/me');
            if (!record.is_alumni || !record.data) return false;
            renderProfile(record.data);
            el('nav-alumni').classList.remove('hidden');
            el('alumniProfileLink').classList.remove('hidden');
            return true;
        } catch {
            return false;
        }
    }

    function renderList() {
        if (!listLoaded) return;
        const search = el('alumniSearch').value.trim().toLowerCase();
        const cohort = el('alumniCohort').value;
        const follow = el('alumniFollowFilter').value;
        const eligible = items.filter(alumnus => (!cohort || alumnus.academic_year_id === cohort) &&
            [alumnus.full_name, alumnus.email, alumnus.roll_number, alumnus.organization].some(value => value?.toLowerCase().includes(search)));
        const dueCount = eligible.filter(alumnus => alumnus.follow_up_due).length;
        const matches = !follow ? eligible : eligible.filter(alumnus => alumnus.follow_up_due === (follow === 'due'));
        if (follow === 'due') {
            // Date-only priority puts records with no update first, then the earliest due date.
            matches.sort((a, b) => (a.follow_up_due_on || '').localeCompare(b.follow_up_due_on || ''));
        }
        const pages = Math.ceil(matches.length / pageSize);
        el('alumniDue').textContent = `Pending follow-ups (${dueCount})`;
        el('alumniDue').setAttribute('aria-pressed', String(follow === 'due'));
        el('alumniCount').textContent = `${matches.length} graduate${matches.length === 1 ? '' : 's'} shown`;
        if (!matches.length) {
            const message = !items.length ? 'Students appear here when marked graduated in Academic Years.'
                : follow === 'due' ? 'No follow-ups due for this selection.' : 'No alumni match these filters.';
            el('alumniList').innerHTML = `<p class="workflow-state">${message}</p>`;
            return;
        }
        page = Math.min(page, pages);
        const rows = matches.slice((page - 1) * pageSize, page * pageSize).map(alumnus => [
            `<strong>${esc(alumnus.full_name)}</strong><div class="record-meta">${group([alumnus.branch_code, alumnus.roll_number])}</div>`,
            esc(alumnus.graduation_year),
            `${esc(alumnus.activity || 'Awaiting update')}<div class="record-meta">${group([alumnus.organization, alumnus.role_or_course])}</div>`,
            dateLabel(alumnus.activity_updated_at) || '—',
            esc(followUpLabel(alumnus)),
            `<button type="button" class="btn btn-outline" data-graduate="${esc(alumnus.user_id)}">View record</button>`,
        ]);
        el('alumniList').innerHTML = outcomeTable(['Graduate', 'Graduation year', 'Current activity', 'Last updated', 'Follow-up', 'Details'],
                                                  rows, 'Alumni register') + outcomePager(page, pages);
    }

    async function loadRegister(target) {
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        changed = false;
        openId = null;
        el('alumniRegister').classList.remove('hidden');
        el('alumniDetail').classList.add('hidden');
        listLoaded = false;
        el('alumniDue').disabled = true;
        el('alumniCount').textContent = 'Loading alumni…';
        el('alumniList').replaceChildren();
        try {
            const result = await read('/admin/alumni', signal);
            if (signal.aborted) return;
            items = result.data;
            const option = el('alumniCohort');
            const selected = target?.cohort || option.value;
            const years = new Map(items.map(item => [item.academic_year_id, item.graduation_year]));
            if (target?.cohort && !years.has(target.cohort)) {
                const year = academicYearsCache.find(item => item.id === target.cohort);
                if (year) years.set(year.id, year.label);
            }
            option.replaceChildren(new Option('All years', ''));
            for (const [id, label] of [...years].sort((a, b) => b[1].localeCompare(a[1]))) option.add(new Option(label, id));
            option.value = years.has(selected) ? selected : '';
            if (target?.due) {
                el('alumniFollowFilter').value = 'due';
                el('alumniSearch').value = '';
                page = 1;
            }
            el('alumniDue').disabled = false;
            listLoaded = true;
            renderList();
        } catch {
            if (signal.aborted) return;
            el('alumniCount').textContent = 'Could not load alumni.';
            el('alumniList').innerHTML = '<div class="workflow-state"><button type="button" class="btn btn-outline" data-retry>Try again</button></div>';
        }
    }

    profile.addEventListener('input', () => { changed = true; });
    profile.addEventListener('click', event => {
        if (event.target.closest('[data-reload]') && canLeave()) openProfile(openId);
    });
    profile.addEventListener('submit', async event => {
        event.preventDefault();
        if (saving || !currentProfile) return;
        const isFollow = event.target.id === 'alumniFollowUpForm';
        const latest = isFollow ? currentProfile.follow_ups[0] : currentProfile.activities[0];
        const details = Object.fromEntries(new FormData(event.target));
        details.revision = latest?.revision || 0;
        const dateField = isFollow ? 'next_on' : 'started_on';
        details[dateField] ||= null;
        const path = isFollow ? 'follow-up' : 'activity';
        const url = staff ? `/admin/alumni/${openId}/${path}` : '/alumni/me/activity';
        const previous = profile.querySelector('.alumni-save-error');
        previous?.remove();
        const controls = [...profile.querySelectorAll('form :is(button, input, select, textarea)')];
        controls.forEach(control => { control.disabled = true; });
        saving = true;
        try {
            const res = await authenticatedFetch(url, { method: 'POST', body: JSON.stringify(details) });
            const json = await safeJson(res);
            if (!res.ok) throw new Error(getErrorMessage(json, 'Could not save this update.'));
            await openProfile(openId, isFollow ? 'Follow-up saved.' : 'Activity saved.');
        } catch (error) {
            const message = document.createElement('div');
            message.className = 'alumni-save-error';
            message.setAttribute('role', 'alert');
            message.tabIndex = -1;
            message.textContent = error.message;
            const reload = document.createElement('button');
            reload.className = 'btn btn-outline';
            reload.type = 'button';
            reload.dataset.reload = '';
            reload.textContent = 'Reload record';
            message.append(' ', reload);
            event.target.append(message);
            message.focus();
        } finally {
            saving = false;
            controls.forEach(control => { control.disabled = false; });
        }
    });

    if (staff) {
        el('alumniBack').onclick = () => {
            if (!canLeave()) return;
            loadRegister();
            window.scrollTo(0, 0);
            el('alumniRegister').querySelector('h1').tabIndex = -1;
            el('alumniRegister').querySelector('h1').focus({ preventScroll: true });
        };
        el('alumniDue').onclick = () => {
            const filter = el('alumniFollowFilter');
            filter.value = filter.value === 'due' ? '' : 'due';
            page = 1;
            renderList();
        };
        for (const filter of [el('alumniSearch'), el('alumniCohort'), el('alumniFollowFilter')]) {
            filter.addEventListener('input', () => { page = 1; renderList(); });
        }
        el('alumniList').addEventListener('click', event => {
            const button = event.target.closest('button');
            if (!button) return;
            if (button.dataset.graduate) return openProfile(button.dataset.graduate);
            if (button.hasAttribute('data-retry')) return loadRegister();
            if (button.dataset.page) {
                page = Number(button.dataset.page);
                renderList();
                el('alumniRegister').scrollIntoView();
            }
        });
    }

    return { canLeave, loadRegister, loadSelf };
})();
