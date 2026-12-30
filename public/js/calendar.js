const calendarUI = (() => {
    const root = document.getElementById('calendarRoot');
    const backlog = document.getElementById('backlogRoot');
    const staff = Boolean(backlog);
    const esc = staff ? escapeAdmin : escapeHtml;
    const zone = 'Asia/Kolkata';
    const campusToday = () => new Intl.DateTimeFormat('sv-SE', { timeZone: zone }).format(new Date());
    const asDate = day => new Date(day + 'T00:00:00Z');
    const iso = date => date.toISOString().slice(0, 10);
    const shift = (day, days) => iso(new Date(asDate(day).getTime() + days * 86400000));
    const firstOf = day => day.slice(0, 7) + '-01';
    function nextMonth(day, direction) {
        const date = asDate(firstOf(day));
        date.setUTCMonth(date.getUTCMonth() + direction);
        return iso(date);
    }
    const monday = day => shift(day, -((asDate(day).getUTCDay() + 6) % 7));
    const dateText = (day, options) => new Intl.DateTimeFormat('en-IN', {
        timeZone: 'UTC', ...options
    }).format(asDate(day));
    const dateLabel = day => dateText(day, { day: 'numeric', month: 'short', year: 'numeric' });
    const clockLabel = value => value ? new Intl.DateTimeFormat('en-IN', {
        hour: 'numeric', minute: '2-digit', timeZone: 'UTC'
    }).format(new Date('2000-01-01T' + value + ':00Z')) : 'All day';
    const categories = ['Recruitment drive', 'Mock interview', 'Aptitude test', 'Training', 'Industrial visit',
        'Guest lecture', 'Workshop', 'Company meeting', 'Other'];
    const destinations = {
        training: ['training', 'Open Training'],
        visit: ['visits', 'Open Visits'],
        'visit-deadline': ['visits', 'Open Visits'],
        drive: ['jobs', 'Open Opportunities'],
    };
    let anchor = campusToday(), view = staff ? 'month' : 'upcoming', picked = null;
    let nextSevenDays = false, reminderFilter = null;
    let events = [], tasks = [], reminders = [], calendarYear, tasksYear, taskToday;
    let calendarRequest, backlogRequest;

    async function api(path, options) {
        const result = await authenticatedFetch(path, options);
        const body = await safeJson(result);
        if (!result.ok) throw Object.assign(new Error(getErrorMessage(body, 'Could not complete this request.')), { status: result.status });
        return body;
    }

    function range() {
        if (view === 'upcoming' && nextSevenDays) return [shift(anchor, 1), shift(anchor, 8)];
        if (view === 'upcoming') return [campusToday(), shift(campusToday(), 90)];
        if (view === 'week') return [monday(anchor), shift(monday(anchor), 7)];
        return [firstOf(anchor), nextMonth(anchor, 1)];
    }

    function dateHeading(start, end) {
        if (view === 'month' || view === 'list') return dateText(start, { month: 'long', year: 'numeric' });
        return `${dateLabel(start)} – ${dateLabel(shift(end, -1))}`;
    }

    root.innerHTML = `
        <div class="header workflow-header">
            <div><h1>Calendar</h1><p class="workflow-context" id="calendarYear"></p></div>
            ${staff ? '<button class="btn btn-primary" type="button" data-calendar="new" disabled>Add event</button>' : ''}
        </div>
        <div class="card workflow-panel calendar-tools">
            <label class="filter-field">View
                <select id="calendarView" class="filter-select">
                    <option value="month">Month</option><option value="week">Week</option>
                    <option value="upcoming">Upcoming</option><option value="list">List by month</option>
                </select>
            </label>
            <div class="workflow-actions" id="calendarPaging">
                <button class="btn btn-outline" type="button" data-calendar="previous">Previous</button>
                <button class="btn btn-outline" type="button" data-calendar="today">Today</button>
                <button class="btn btn-outline" type="button" data-calendar="next">Next</button>
            </div>
            <p id="calendarRange" class="calendar-range" role="status"></p>
        </div>
        <div id="calendarBody"></div>
        <div id="calendarAgenda" class="card calendar-agenda" tabindex="-1"></div>`;
    const calendarView = root.querySelector('#calendarView');
    calendarView.value = view;
    const agenda = root.querySelector('#calendarAgenda');
    const body = root.querySelector('#calendarBody');

    function monthGrid(start, end) {
        const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
        const dayMap = new Map();
        for (const event of events) {
            const list = dayMap.get(event.day) || [];
            list.push(event);
            dayMap.set(event.day, list);
        }
        const firstCell = monday(start);
        const lastCell = shift(monday(shift(end, -1)), 7);
        const cells = [];
        for (let day = firstCell; day < lastCell; day = shift(day, 1)) {
            if (day < start || day >= end) {
                cells.push('<div class="calendar-blank" aria-hidden="true"></div>');
                continue;
            }
            const daily = dayMap.get(day) || [];
            const label = dateLabel(day) + ', ' + daily.length + ' events';
            cells.push(`<button type="button" data-day="${day}" aria-pressed="${picked === day}" aria-label="${esc(label)}"
                ${day === campusToday() ? 'aria-current="date"' : ''}>
                <span>${Number(day.slice(-2))}</span>
                ${daily.length ? `<span class="calendar-event-count">${daily.length}</span>
                    <span class="calendar-cell-title">${esc(daily[0].title)}</span>` : ''}
            </button>`);
        }
        return `<div class="card calendar-grid">
            ${weekdays.map(day => `<div class="calendar-weekday">${day}</div>`).join('')}
            ${cells.join('')}
        </div>`;
    }

    function renderCalendar() {
        const [start, end] = range();
        body.innerHTML = view === 'month' ? monthGrid(start, end) : '';
        const display = picked ? events.filter(event => event.day === picked) : events;
        const dayGroups = new Map();
        display.forEach(event => {
            if (!dayGroups.has(event.day)) dayGroups.set(event.day, []);
            dayGroups.get(event.day).push(event);
        });
        agenda.innerHTML = `<div class="calendar-section-heading">
            <h2>${picked ? esc(dateLabel(picked)) : view === 'upcoming' ? 'Upcoming events' : 'Events in this period'}</h2>
            ${picked ? '<button type="button" class="btn btn-outline" data-calendar="clear-day">Show all dates</button>' : ''}
        </div>
        ${display.length ? [...dayGroups].map(([day, items]) => `<section class="calendar-day">
            ${picked ? '' : `<h3>${esc(dateLabel(day))}</h3>`}
            ${items.map(event => `<div class="calendar-entry">
                <div><p class="record-meta">${esc(clockLabel(event.time))} · ${esc(event.kind)}${event.status ? ' · ' + esc(event.status) : ''}</p>
                    <strong>${esc(event.title)}</strong>
                    ${event.venue ? `<p>${esc(event.venue)}</p>` : ''}
                    ${event.description ? `<p class="calendar-description">${esc(event.description)}</p>` : ''}
                    ${event.staff_name ? `<p class="record-meta">Responsible staff · ${esc(event.staff_name)}</p>` : ''}
                </div>
                ${staff && event.source === 'custom' ? `<button type="button" class="btn btn-outline" data-edit-event="${event.id}">Edit event</button>` :
                    !staff && destinations[event.source] ? `<button type="button" class="btn btn-outline" data-calendar-source="${event.source}">${destinations[event.source][1]}</button>` : ''}
            </div>`).join('')}
        </section>`).join('') : '<p class="workflow-state">No events for these dates.</p>'}`;
    }

    async function load() {
        calendarRequest?.abort();
        calendarRequest = new AbortController();
        const { signal } = calendarRequest;
        calendarYear = staff ? activeWorkspaceYearId : null;
        const [start, end] = range();
        root.querySelector('#calendarRange').textContent = dateHeading(start, end) + ' · Campus time';
        root.querySelector('#calendarPaging').classList.toggle('hidden', view === 'upcoming');
        root.querySelector('#calendarYear').textContent = '';
        root.querySelector('[data-calendar="new"]')?.setAttribute('disabled', '');
        body.innerHTML = '';
        agenda.innerHTML = '<p class="workflow-state" role="status">Loading events…</p>';
        if (staff && !calendarYear) {
            agenda.textContent = 'Choose an academic year.';
            return;
        }
        const query = new URLSearchParams({ start, end });
        if (staff) query.set('academic_year_id', calendarYear);
        try {
            const data = await api((staff ? '/admin/calendar' : '/calendar/me') + '?' + query, { signal });
            if (signal.aborted || (staff && calendarYear !== activeWorkspaceYearId)) return;
            events = data.items;
            root.querySelector('#calendarYear').textContent = 'Academic year ' + data.year;
            root.querySelector('[data-calendar="new"]')?.removeAttribute('disabled');
            renderCalendar();
        } catch (error) {
            if (signal.aborted) return;
            agenda.innerHTML = `<div class="workflow-state" role="alert">${esc(error.message)}
                <button class="btn btn-outline" type="button" data-calendar="retry">Try again</button></div>`;
        }
    }

    calendarView.addEventListener('change', () => {
        view = calendarView.value;
        nextSevenDays = false;
        picked = null;
        load();
    });

    root.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        const action = button.dataset.calendar;
        if (button.dataset.day || action === 'clear-day') {
            const previousDay = picked;
            picked = button.dataset.day || null;
            renderCalendar();
            if (picked) agenda.focus();
            else (body.querySelector(`[data-day="${previousDay}"]`) || calendarView).focus();
            return;
        }
        if (button.dataset.calendarSource) {
            switchTab(destinations[button.dataset.calendarSource][0]);
            focusStudentContent();
            return;
        }
        if (button.dataset.editEvent) return openEditor('event', events.find(item => item.id === button.dataset.editEvent));
        if (action === 'new') return openEditor('event');
        if (action === 'retry') return load();
        if (!action) return;
        picked = null;
        if (action === 'today') anchor = campusToday();
        else {
            const direction = action === 'next' ? 1 : -1;
            anchor = view === 'week' ? shift(anchor, direction * 7) : nextMonth(anchor, direction);
        }
        load();
    });

    if (staff) {
        backlog.innerHTML = `
            <div class="header workflow-header">
                <div><h1>Activity Backlog</h1><p id="backlogYear" class="workflow-context"></p></div>
                <div class="workflow-actions">
                    <button type="button" class="btn btn-outline" data-backlog="refresh">Refresh</button>
                    <button type="button" class="btn btn-primary" data-backlog="new" disabled>Add task</button>
                </div>
            </div>
            <div class="card workflow-panel calendar-tools backlog-tools">
                <label class="filter-field">Tasks
                    <select id="backlogFilter" class="filter-select">
                        <option>Pending</option><option>Overdue</option><option>Completed</option><option>All tasks</option>
                    </select>
                </label>
                <label class="filter-field">Assigned to <select id="backlogOwner" class="filter-select">
                    <option value="">Everyone</option><option value="mine">Me</option><option value="unassigned">Unassigned</option>
                </select></label>
                <p id="backlogCount" role="status" class="calendar-range"></p>
            </div>
            <div id="backlogTasks" class="card calendar-agenda"></div>
            <div id="backlogReminders" class="card calendar-agenda"></div>`;
        backlog.querySelectorAll('select').forEach(select => select.addEventListener('change', renderBacklog));
        backlog.addEventListener('click', event => {
            const button = event.target.closest('button');
            if (!button) return;
            if (button.dataset.backlog === 'new') return openEditor('task');
            if (button.dataset.backlog === 'refresh') return loadBacklog();
            if (button.dataset.backlog === 'all-reminders') {
                reminderFilter = null;
                return renderBacklog();
            }
            if (button.dataset.editTask) return openEditor('task', tasks.find(item => item.id === button.dataset.editTask));
            if (button.dataset.reminder == null) return;
            const item = reminders[Number(button.dataset.reminder)];
            if (item.source === 'training') return manageSessionEnrollments(item.id, item.title);
            if (item.source === 'visit') return manageVisitAttendance(item.id, item.title);
            return viewCompanyComms(item.id, item.title);
        });
    }

    function renderBacklog() {
        if (!taskToday) return;
        const filter = backlog.querySelector('#backlogFilter').value;
        const owner = backlog.querySelector('#backlogOwner').value;
        const overdue = item => !item.completed && item.due_on && item.due_on < taskToday;
        const staffMatch = item => !owner || (owner === 'mine' ? item.staff_id === adminUser.id : !item.staff_id);
        const scoped = tasks.filter(staffMatch);
        const displayed = scoped.filter(item => filter === 'All tasks' ||
            (filter === 'Completed' ? item.completed : filter === 'Overdue' ? overdue(item) : !item.completed));
        backlog.querySelector('#backlogCount').textContent =
            `${scoped.filter(item => !item.completed).length} pending · ${scoped.filter(overdue).length} overdue`;
        backlog.querySelector('#backlogTasks').innerHTML = `<h2>Staff tasks</h2>
            ${displayed.length ? displayed.map(item => `<div class="calendar-entry">
                <div><p class="record-meta"><span class="${overdue(item) ? 'calendar-overdue' : ''}">${item.completed ? 'Completed' : overdue(item) ? 'Overdue' : 'Pending'}</span>
                    · ${item.due_on ? esc(dateLabel(item.due_on)) : 'No due date'}</p>
                    <strong>${esc(item.title)}</strong><p class="record-meta">${esc(item.staff_name || 'Unassigned')}</p>
                    ${item.description ? `<p class="calendar-description">${esc(item.description)}</p>` : ''}
                </div><button class="btn btn-outline" type="button" data-edit-task="${item.id}">Edit task</button>
            </div>`).join('') : '<p class="workflow-state">No tasks match these filters.</p>'}`;
        const label = { training: 'Training attendance', visit: 'Visit attendance', company: 'Company follow-up' };
        const visibleReminders = reminders.map((item, index) => ({ item, index })).filter(({ item }) =>
            !reminderFilter || (reminderFilter === 'company' ? item.source === 'company' && item.due_on <= taskToday :
                item.source === 'training' || item.source === 'visit'));
        backlog.querySelector('#backlogReminders').innerHTML = `<h2>Reminders from existing records</h2>
            <p class="record-meta">These update when attendance or company communication is recorded.</p>
            ${reminderFilter ? '<button class="btn btn-outline calendar-clear-reminders" type="button" data-backlog="all-reminders">Show all reminders</button>' : ''}
            ${visibleReminders.length ? visibleReminders.map(({ item, index }) => `<div class="calendar-entry">
                <div><p class="record-meta">${label[item.source]} · ${esc(dateLabel(item.due_on))}</p>
                    <strong>${esc(item.title)}</strong>
                    <p>${item.outstanding != null ? esc(item.outstanding) + ' awaiting attendance' : esc(item.subject || '')}</p>
                </div>
                <button class="btn btn-outline" type="button" data-reminder="${index}">${item.source === 'company' ? 'Open company log' : 'Mark attendance'}</button>
            </div>`).join('') : '<p class="workflow-state">No reminders match this view.</p>'}`;
    }

    async function loadBacklog() {
        backlogRequest?.abort();
        backlogRequest = new AbortController();
        const { signal } = backlogRequest;
        tasksYear = activeWorkspaceYearId;
        taskToday = null;
        backlog.querySelector('#backlogCount').textContent = '';
        backlog.querySelector('#backlogYear').textContent = '';
        backlog.querySelector('#backlogReminders').replaceChildren();
        backlog.querySelector('[data-backlog="new"]').disabled = true;
        const panel = backlog.querySelector('#backlogTasks');
        if (!tasksYear) {
            panel.textContent = 'Choose an academic year.';
            return;
        }
        panel.innerHTML = '<p class="workflow-state" role="status">Loading tasks…</p>';
        try {
            const data = await api('/admin/activity-backlog?academic_year_id=' + tasksYear, { signal });
            if (signal.aborted || tasksYear !== activeWorkspaceYearId) return;
            tasks = data.tasks;
            reminders = data.reminders;
            taskToday = data.today;
            backlog.querySelector('#backlogYear').textContent = 'Academic year ' + data.year;
            backlog.querySelector('[data-backlog="new"]').disabled = false;
            renderBacklog();
        } catch (error) {
            if (!signal.aborted) panel.innerHTML = `<p class="workflow-state" role="alert">${esc(error.message)} Select Refresh to retry.</p>`;
        }
    }

    async function openEditor(type, item) {
        const event = type === 'event';
        const year = event ? calendarYear : tasksYear;
        if (!year || year !== activeWorkspaceYearId) return;
        const dialog = document.createElement('dialog');
        dialog.className = 'calendar-dialog';
        dialog.setAttribute('aria-labelledby', 'calendarDialogTitle');
        dialog.innerHTML = `<form><h2 id="calendarDialogTitle">${item ? 'Edit' : 'Add'} ${type}</h2>
            <label class="filter-field">Title <input name="title" class="form-input" required maxlength="200" value="${esc(item?.title || '')}"></label>
            ${event ? `<div class="calendar-form-grid">
                <label class="filter-field">Type <select name="category" class="filter-select">${categories.map(category => `<option>${category}</option>`).join('')}</select></label>
                <label class="filter-field">Date <input name="day" class="form-input" type="date" required value="${item?.day || picked || anchor}"></label>
                <label class="filter-field">Time (optional) <input name="at" class="form-input" type="time" value="${item?.time || ''}"></label>
                <label class="filter-field">Venue <input name="venue" class="form-input" maxlength="200" value="${esc(item?.venue || '')}"></label>
            </div>` : `<label class="filter-field">Due date <input name="due_on" type="date" class="form-input" value="${item?.due_on || ''}"></label>`}
            <label class="filter-field">${event ? 'Responsible staff' : 'Assign to'} <select class="filter-select" name="staff_id"><option value="">Unassigned</option></select></label>
            ${event ? `<label class="filter-field">Visible to <select name="audience" class="filter-select"><option value="Staff">Staff only</option><option value="Students">Staff and students</option></select></label>
                <details id="eventAudience"><summary>Limit to branches or study years</summary>
                    <p class="record-meta">Leave a group empty to include all.</p>
                    <fieldset><legend>Branches</legend><div class="calendar-checks">${branchesCache.map(branch =>
                        `<label><input type="checkbox" name="branch_ids" value="${esc(branch.id)}" ${item?.branch_ids.includes(branch.id) ? 'checked' : ''}> ${esc(branch.code)}</label>`).join('')}</div></fieldset>
                    <fieldset><legend>Study years</legend><div class="calendar-checks">${[1, 2, 3, 4].map(n =>
                        `<label><input type="checkbox" name="study_years" value="${n}" ${item?.study_years.includes(n) ? 'checked' : ''}> Year ${n}</label>`).join('')}</div></fieldset>
                </details>` : ''}
            <label class="filter-field">Details <textarea name="description" maxlength="1500" class="form-input" rows="3">${esc(item?.description || '')}</textarea></label>
            ${item ? `<label class="calendar-check"><input type="checkbox" name="${event ? 'cancelled' : 'completed'}" ${(event ? item.cancelled : item.completed) ? 'checked' : ''}>
                ${event ? 'Cancel event' : 'Task completed'}</label>` : ''}
            <p class="calendar-error" role="alert" tabindex="-1"></p>
            <div class="workflow-actions"><button type="button" class="btn btn-outline" data-dialog-close>Close</button>
                <button type="submit" class="btn btn-primary" disabled>Save ${type}</button></div></form>`;

        function audienceControls() {
            const audience = dialog.querySelector('#eventAudience');
            if (audience) audience.hidden = form.elements.audience.value !== 'Students';
        }

        const form = dialog.querySelector('form');
        if (event) {
            form.elements.category.value = item?.kind || 'Workshop';
            form.elements.audience.value = item?.audience || 'Staff';
            form.elements.audience.addEventListener('change', audienceControls);
            audienceControls();
        }
        const errorBox = dialog.querySelector('.calendar-error');
        const save = dialog.querySelector('[type="submit"]');
        const close = dialog.querySelector('[data-dialog-close]');
        close.onclick = () => dialog.close();
        dialog.addEventListener('close', () => dialog.remove());
        dialog.addEventListener('cancel', e => { if (close.disabled) e.preventDefault(); });
        document.body.append(dialog);
        dialog.showModal();

        try {
            const staffList = await api('/admin/calendar/staff');
            if (!dialog.open) return;
            for (const user of staffList.data) form.elements.staff_id.add(new Option(user.full_name, user.id));
            if (item?.staff_id && !staffList.data.some(user => user.id === item.staff_id)) {
                form.elements.staff_id.add(new Option(item.staff_name || 'Former staff', item.staff_id));
            }
            form.elements.staff_id.value = item?.staff_id || '';
            save.disabled = false;
        } catch {
            errorBox.textContent = 'Could not load the staff list. Close the form and try again.';
            return;
        }
        form.addEventListener('submit', async e => {
            e.preventDefault();
            if (save.disabled || year !== activeWorkspaceYearId) return;
            const fields = new FormData(form);
            const payload = Object.fromEntries(fields);
            payload.academic_year_id = year;
            payload.staff_id ||= null;
            if (item) Object.assign(payload, { id: item.id, revision: item.revision });
            if (event) {
                payload.at ||= null;
                payload.branch_ids = fields.getAll('branch_ids');
                payload.study_years = fields.getAll('study_years').map(Number);
                payload.cancelled = fields.has('cancelled');
            } else {
                payload.due_on ||= null;
                payload.completed = fields.has('completed');
            }
            save.disabled = close.disabled = true;
            errorBox.textContent = '';
            try {
                await api(event ? '/admin/calendar/events' : '/admin/activity-backlog/tasks', {
                    method: 'POST', body: JSON.stringify(payload)
                });
                dialog.close();
                if (event) {
                    anchor = payload.day;
                    if (view === 'upcoming') {
                        view = 'month';
                        calendarView.value = view;
                    }
                    picked = view === 'month' ? payload.day : null;
                    load();
                } else {
                    if (payload.completed) backlog.querySelector('#backlogFilter').value = 'Completed';
                    loadBacklog();
                }
                toast(event ? 'Event saved.' : 'Task saved.', 'success');
            } catch (error) {
                save.disabled = close.disabled = false;
                errorBox.textContent = error.message;
                errorBox.focus();
            }
        });
    }
    async function open(target) {
        if (target?.day) {
            anchor = target.day;
            picked = target.upcoming ? null : target.day;
            view = target.upcoming ? 'upcoming' : 'month';
            nextSevenDays = Boolean(target.upcoming);
            calendarView.value = view;
        } else if (nextSevenDays) {
            nextSevenDays = false;
        }
        await load();
        if (target?.create && !root.closest('.hidden') && !root.querySelector('[data-calendar="new"]').disabled) {
            if (!target.day) {
                anchor = campusToday();
                picked = null;
            }
            openEditor('event');
        }
    }

    async function openBacklog(target) {
        reminderFilter = target?.reminders || null;
        backlog.querySelector('#backlogFilter').value = target?.filter || 'Pending';
        backlog.querySelector('#backlogOwner').value = '';
        await loadBacklog();
        if (backlog.closest('.hidden')) return;
        if (target?.create && !backlog.querySelector('[data-backlog="new"]').disabled) {
            openEditor('task');
        } else if (reminderFilter && taskToday) {
            const section = backlog.querySelector('#backlogReminders');
            section.tabIndex = -1;
            section.focus({ preventScroll: true });
            section.scrollIntoView({ block: 'start' });
        }
    }
    return { load, loadBacklog, open, openBacklog };
})();
