function outcomeTable(columns, body, label) {
    return `<table class="outcomes-table" aria-label="${escapeAdmin(label)}">
        <thead><tr>${columns.map(column => `<th scope="col">${escapeAdmin(column)}</th>`).join('')}</tr></thead>
        <tbody>${body.map(row => `<tr>${row.map((cell, index) =>
            `<td data-label="${escapeAdmin(columns[index])}">${cell}</td>`).join('')}</tr>`).join('')}</tbody>
    </table>`;
}

function outcomePager(page, pages) {
    if (pages < 2) return '';
    return `<div class="pagination-bar">
        <button class="btn btn-outline" type="button" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>Previous</button>
        <span>Page ${page} of ${pages}</span>
        <button class="btn btn-outline" type="button" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''}>Next</button>
    </div>`;
}

const higherStudiesUI = (() => {
    const el = id => document.getElementById(id);
    const form = el('admissionForm');
    const register = el('admissionRegister');
    const list = el('admissionList');
    const saveButton = el('admissionSave');
    const selectStudent = el('admissionStudent');
    const studentSearch = el('admissionStudentSearch');
    const pageSize = 30;
    let records = [], students = [], editing = null, year, page = 1;
    let registerRequest, studentRequest;
    let changed = false, saving = false, loaded = false;

    function canLeave() {
        if (form.classList.contains('hidden') || el('tab-higher-studies').classList.contains('hidden')) return true;
        if (saving) return false;
        if (changed && !confirm('Discard unsaved admission changes?')) return false;
        changed = false;
        return true;
    }

    function render() {
        if (!loaded) return;
        const status = el('admissionFilter').value;
        const search = el('admissionSearch').value.trim().toLowerCase();
        const matches = records.filter(record => (!status || status === record.status) &&
            [record.full_name, record.roll_number, record.email, record.institution, record.course]
                .some(value => value?.toLowerCase().includes(search)));
        const n = matches.length;
        el('admissionCount').textContent = `${n} admission record${n === 1 ? '' : 's'}`;
        if (!n) {
            list.innerHTML = records.length
                ? '<p class="workflow-state">No records match these filters.</p>'
                : '<p class="workflow-state">No admissions recorded for this academic year.</p>';
            return;
        }
        const pages = Math.ceil(n / pageSize);
        page = Math.min(page, pages);
        const rows = matches.slice((page - 1) * pageSize, page * pageSize).map(record => [
            `<strong>${escapeAdmin(record.full_name)}</strong>
             <div class="record-meta">${escapeAdmin([record.branch_code, record.roll_number].filter(Boolean).join(' · ') || record.email)}</div>`,
            `${escapeAdmin(record.institution)}<div class="record-meta">${escapeAdmin(record.course)} · ${escapeAdmin(record.country)}</div>`,
            escapeAdmin(record.admission_year), escapeAdmin(record.status),
            `<button type="button" class="btn btn-outline" data-admission="${escapeAdmin(record.id)}">View / edit</button>`
        ]);
        list.innerHTML = outcomeTable(['Student', 'Institution and course', 'Admission year', 'Status', 'Details'],
                                      rows, 'Higher studies register') + outcomePager(page, pages);
    }

    async function load() {
        studentRequest?.abort();
        registerRequest?.abort();
        registerRequest = new AbortController();
        const { signal } = registerRequest;
        year = activeWorkspaceYearId;
        changed = false;
        page = 1;
        records = [];
        loaded = false;
        form.classList.add('hidden');
        register.classList.remove('hidden');
        el('admissionSearch').value = el('admissionFilter').value = '';
        el('admissionNew').disabled = true;
        list.replaceChildren();
        el('admissionCount').textContent = year ? 'Loading admissions…' : 'Select an academic year.';
        if (!year) return;
        try {
            const response = await authenticatedFetch(`/admin/higher-studies?academic_year_id=${year}`, { signal });
            const json = await safeJson(response);
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            if (!response.ok || !Array.isArray(json.data)) throw new Error();
            records = json.data;
            loaded = true;
            el('admissionNew').disabled = false;
            render();
        } catch {
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            el('admissionCount').textContent = 'Could not load admissions.';
            list.innerHTML = '<div class="workflow-state"><button type="button" class="btn btn-outline" data-retry>Try again</button></div>';
        }
    }

    function identity(student) {
        el('admissionIdentity').textContent = student
            ? [student.full_name, student.branch_code, student.roll_number && 'Roll no. ' + student.roll_number,
               student.email].filter(Boolean).join(' · ')
            : '';
    }

    function studentChoices() {
        const search = studentSearch.value.trim().toLowerCase();
        const matches = students.filter(student => [student.full_name, student.email, student.roll_number]
            .some(value => value?.toLowerCase().includes(search)));
        const selected = selectStudent.value;
        selectStudent.replaceChildren(new Option(matches.length ? 'Choose a student' : 'No matching students', ''));
        for (const student of matches) {
            const label = [student.full_name, student.branch_code, student.roll_number || student.email].filter(Boolean).join(' · ');
            selectStudent.add(new Option(label, student.id));
        }
        selectStudent.value = matches.some(student => student.id === selected) ? selected : '';
        identity(matches.find(student => student.id === selectStudent.value));
    }

    async function openForm(record = null) {
        studentRequest?.abort();
        studentRequest = new AbortController();
        const { signal } = studentRequest;
        editing = record;
        form.reset();
        changed = false;
        el('admissionError').textContent = '';
        register.classList.add('hidden');
        form.classList.remove('hidden');
        el('admissionHeading').textContent = record ? 'Admission details' : 'Record admission';
        el('admissionYear').textContent = 'Academic year ' + (academicYearsCache.find(item => item.id === year)?.label || '');
        el('admissionPicker').classList.toggle('hidden', Boolean(record));
        selectStudent.disabled = Boolean(record);
        saveButton.textContent = record ? 'Save changes' : 'Save admission';
        saveButton.disabled = !record;
        el('admissionDownload').classList.toggle('hidden', !record?.file_name);
        el('admissionProofHelp').textContent = record?.file_name
            ? 'Choose a PDF, JPG or PNG up to 5 MB to replace the current proof.'
            : 'Optional PDF, JPG or PNG, up to 5 MB. Placement staff only.';
        if (record) {
            for (const field of form.querySelectorAll('[name]')) field.value = record[field.name] ?? '';
        }
        identity(record);
        window.scrollTo(0, 0);
        el('admissionHeading').focus({ preventScroll: true });
        if (record) return;
        students = [];
        studentSearch.disabled = true;
        selectStudent.replaceChildren(new Option('Loading students…', ''));
        try {
            const response = await authenticatedFetch(`/admin/higher-studies/students?academic_year_id=${year}`, { signal });
            const json = await safeJson(response);
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            if (!response.ok || !Array.isArray(json.data)) throw new Error();
            students = json.data;
            studentSearch.disabled = false;
            studentChoices();
            saveButton.disabled = !students.length;
            if (!students.length) el('admissionIdentity').textContent = 'All students in this academic year already have a record, or there are no students.';
        } catch {
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            selectStudent.replaceChildren(new Option('Students unavailable', ''));
            showError('Could not load students. Go back and try again.');
        }
    }

    function showError(message) {
        el('admissionError').textContent = message;
        el('admissionError').focus();
    }

    form.addEventListener('input', () => { changed = true; });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (saving || saveButton.disabled || year !== activeWorkspaceYearId) return;
        const details = Object.fromEntries(new FormData(form));
        details.academic_year_id = year;
        details.user_id = editing?.user_id || selectStudent.value;
        if (editing) Object.assign(details, { id: editing.id, revision: editing.revision });
        const proof = el('admissionProof').files[0];
        if (proof && proof.size > 5 * 1024 * 1024) return showError('Choose a file up to 5 MB.');
        const payload = new FormData();
        payload.set('details', JSON.stringify(details));
        if (proof) payload.set('proof', proof);
        saving = true;
        saveButton.disabled = el('admissionFields').disabled = el('admissionCancel').disabled = true;
        saveButton.textContent = 'Saving…';
        el('admissionError').textContent = '';
        try {
            const response = await authenticatedFetch('/admin/higher-studies', { method: 'POST', body: payload });
            const json = await safeJson(response);
            if (!response.ok) throw new Error(getErrorMessage(json, 'Could not save the admission.'));
            toast('Admission saved.', 'success');
            await load();
            window.scrollTo(0, 0);
            el('admissionNew').focus();
        } catch (error) {
            showError(error.message || 'Could not save the admission. Try again.');
        } finally {
            saving = false;
            el('admissionFields').disabled = el('admissionCancel').disabled = false;
            saveButton.disabled = false;
            saveButton.textContent = editing ? 'Save changes' : 'Save admission';
        }
    });

    el('admissionNew').onclick = () => openForm();
    el('admissionCancel').onclick = () => {
        if (!canLeave()) return;
        studentRequest?.abort();
        form.classList.add('hidden');
        register.classList.remove('hidden');
        window.scrollTo(0, 0);
        el('admissionNew').focus();
    };
    el('admissionDownload').onclick = async () => {
        try {
            await downloadAuthenticatedFile(`/admin/higher-studies/${editing.id}/proof`, 'admission-proof');
        } catch (error) {
            showError(error.message || 'Could not download admission proof.');
        }
    };
    for (const filter of [el('admissionSearch'), el('admissionFilter')]) {
        filter.addEventListener('input', () => { page = 1; render(); });
    }
    studentSearch.addEventListener('input', studentChoices);
    selectStudent.addEventListener('change', () => identity(students.find(student => student.id === selectStudent.value)));
    list.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-retry')) return load();
        if (button.dataset.admission) return openForm(records.find(record => record.id === button.dataset.admission));
        if (button.dataset.page) {
            page = Number(button.dataset.page);
            render();
            register.scrollIntoView();
        }
    });
    return { load, canLeave };
})();

const annualReportsUI = (() => {
    const kind = document.getElementById('annualReportKind');
    const content = document.getElementById('annualReportContent');
    const status = document.getElementById('reportStatus');
    const downloads = document.getElementById('annualReportDownloads');
    const pageSize = 40;
    let request, report, query, page = 1;

    function render() {
        const summary = kind.value === 'summary';
        const sections = report.tables.map((section, index) => {
            if (summary && index < 2) {
                return `<section class="card report-section">
                    <h2>${index === 0 ? 'Student outcomes' : escapeAdmin(section.title)}</h2>
                    <dl class="report-figures">${section.rows.map(([label, value]) =>
                        `<div><dt>${escapeAdmin(label)}${index === 1 ? ' (LPA)' : ''}</dt>
                         <dd>${value == null ? '—' : index === 1 ? Number(value).toFixed(2) : escapeAdmin(value)}</dd></div>`).join('')}</dl>
                    ${index === 1 ? `<p class="record-meta report-coverage">${escapeAdmin(report.package_coverage)}</p>` : ''}
                </section>`;
            }
            const from = summary ? 0 : (page - 1) * pageSize;
            const rows = (summary ? section.rows : section.rows.slice(from, from + pageSize)).map(row =>
                row.map((value, column) => escapeAdmin(value == null ? '—' :
                    section.columns[column] === 'Package (LPA)' ? Number(value).toFixed(2) : value)));
            return `<section class="card report-section report-records">
                <h2>${escapeAdmin(section.title)}</h2>
                ${rows.length ? outcomeTable(section.columns, rows, section.title) :
                    '<p class="workflow-state">No records for this academic year.</p>'}
                ${summary ? '' : outcomePager(page, Math.ceil(section.rows.length / pageSize))}
            </section>`;
        });
        content.innerHTML = sections.join('') + `<details class="report-notes">
            <summary>How the report is counted</summary>
            <ul>${report.notes.map(note => `<li>${escapeAdmin(note)}</li>`).join('')}</ul>
        </details>`;
    }

    async function load(target) {
        if (typeof target === 'string') kind.value = target;
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        const year = activeWorkspaceYearId;
        const yearLabel = academicYearsCache.find(item => item.id === year)?.label;
        document.getElementById('reportsYear').textContent = yearLabel ? `Academic year ${yearLabel}` : '';
        report = null;
        page = 1;
        content.replaceChildren();
        downloads.querySelectorAll('button').forEach(button => { button.disabled = true; });
        status.textContent = year ? 'Loading report…' : 'Select an academic year.';
        if (!year) return;
        query = new URLSearchParams({ academic_year_id: year, kind: kind.value });
        try {
            const response = await authenticatedFetch(`/admin/annual-reports?${query}`, { signal });
            const json = await safeJson(response);
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            if (!response.ok || !Array.isArray(json.tables)) throw new Error();
            report = json;
            render();
            downloads.querySelectorAll('button').forEach(button => { button.disabled = false; });
            status.textContent = '';
        } catch {
            if (signal.aborted || year !== activeWorkspaceYearId) return;
            status.textContent = 'Could not load the report.';
            content.innerHTML = '<button type="button" class="btn btn-outline" data-retry>Try again</button>';
        }
    }

    kind.addEventListener('change', load);
    downloads.addEventListener('click', async event => {
        const button = event.target.closest('button[data-format]');
        if (!button || !report || query.get('academic_year_id') !== activeWorkspaceYearId) return;
        const format = button.dataset.format;
        const current = request;
        button.disabled = true;
        try {
            await downloadAuthenticatedFile(`/admin/annual-reports/download?${query}&format=${format}`, `annual-report.${format}`);
        } catch (error) {
            toast(error.message || 'Could not download this report.', 'error');
        } finally {
            if (current === request) button.disabled = false;
        }
    });
    content.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-retry')) return load();
        if (button.dataset.page) {
            page = Number(button.dataset.page);
            render();
            content.scrollIntoView({ block: 'start' });
        }
    });
    return { load };
})();
