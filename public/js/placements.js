/* The register is scoped to the academic year selected in the Admin workspace. */
const placementRegisterUI = (() => {
    const el = id => document.getElementById(id);
    const form = el('placementForm');
    const field = name => form.elements.namedItem(name);
    const filters = ['placementSearch', 'placementFilter', 'placementSource', 'placementEvidence'];
    const closed = ['Declined', 'Revoked', 'Declined / revoked'];
    const statuses = ['Offered', 'Accepted', 'Joined', 'Declined', 'Revoked'];
    const pageSize = 30;
    let rows = [], students = [], editing = null, year, request, page = 1;
    const esc = escapeAdmin;
    let changed = false;
    form.addEventListener('input', () => { changed = true; });

    function canLeave() {
        if (form.classList.contains('hidden') || el('tab-placements').classList.contains('hidden')) return true;
        if (el('placementFields').disabled) return false;
        if (changed && !confirm('Discard unsaved placement changes?')) return false;
        changed = false;
        return true;
    }

    function resetFilters() {
        filters.forEach(id => { el(id).value = ''; });
        page = 1;
    }

    function render() {
        const search = el('placementSearch').value.trim().toLowerCase();
        const status = el('placementFilter').value;
        const source = el('placementSource').value;
        const proof = el('placementEvidence').value;
        const matching = rows.filter(r =>
            (!search || [r.full_name, r.roll_number, r.email, r.company_name, r.role_title].some(v => v?.toLowerCase().includes(search))) &&
            (!status || status === r.status || (status === 'active' && ['Offered', 'Accepted', 'Joined'].includes(r.status))) &&
            (!source || source === r.source) &&
            (!proof || (proof === 'yes') === Boolean(r.proofs.length)));
        const n = matching.length;
        const distinct = new Set(matching.map(r => r.user_id)).size;
        el('placementCount').textContent = `${n} record${n === 1 ? '' : 's'} · ${studentCount(distinct)}`;
        const list = el('placementList');
        if (!n) {
            list.innerHTML = rows.length
                ? '<div class="workflow-state">No offers match. <button class="btn btn-outline" data-clear>Clear filters</button></div>'
                : '<p class="workflow-state">No offers recorded for this academic year.</p>';
            return;
        }
        const pages = Math.ceil(n / pageSize);
        page = Math.min(page, pages);
        list.innerHTML = `<table class="placement-table" aria-label="Placement records">
            <thead><tr><th>Student</th><th>Company and role</th><th>Package</th><th>Status</th><th>Confirmation</th><th>Details</th></tr></thead>
            <tbody>${matching.slice((page-1)*pageSize, page*pageSize).map(r => `
                <tr>
                    <td><strong>${esc(r.full_name)}</strong><div class="record-meta">${esc([r.branch_code, r.roll_number].filter(Boolean).join(' · ') || r.email)}</div></td>
                    <td>${esc(r.company_name)}<div class="record-meta">${esc(r.role_title)} · ${esc(r.source)}</div></td>
                    <td data-label="Package" class="tabular-nums">${r.package_lpa == null ? 'Pending' : '₹' + Number(r.package_lpa).toFixed(2) + ' LPA'}</td>
                    <td data-label="Status">${esc(r.status)}${r.joined_on ? `<div class="record-meta">${esc(r.joined_on)}</div>` : ''}</td>
                    <td data-label="Confirmation">${esc(r.confirmation || 'Pending')}<div class="record-meta">${r.proofs.length ? `${r.proofs.length} file${r.proofs.length === 1 ? '' : 's'} attached` : 'No file'}</div></td>
                    <td><button class="btn btn-outline" data-edit="${esc(r.id)}">${r.selection_date ? 'View / edit' : 'Add details'}</button></td>
                </tr>`).join('')}</tbody></table>
            ${pages > 1 ? `<div class="pagination-bar">
                <button class="btn btn-outline" data-page="${page-1}" ${page===1?'disabled':''}>Previous</button>
                <span>${page} of ${pages}</span><button class="btn btn-outline" data-page="${page+1}" ${page===pages?'disabled':''}>Next</button>
            </div>` : ''}`;
    }

    async function load(target = null) {
        if (!activeWorkspaceYearId) {
            el('placementCount').textContent = 'Select an academic year to view placements.';
            el('placementNew').disabled = true;
            return;
        }
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        year = activeWorkspaceYearId;
        resetFilters();
        if (target?.missingProof) {
            el('placementFilter').value = 'active';
            el('placementEvidence').value = 'no';
        }
        rows = [];
        form.reset();
        form.classList.add('hidden');
        el('placementRegister').classList.remove('hidden');
        el('placementNew').disabled = true;
        el('placementCount').textContent = 'Loading offers…';
        el('placementList').replaceChildren();
        try {
            const res = await authenticatedFetch(`/admin/placements?academic_year_id=${year}`, { signal });
            const json = await safeJson(res);
            if (signal.aborted || activeWorkspaceYearId !== year) return;
            if (!res.ok || !Array.isArray(json.data)) throw new Error();
            rows = json.data;
            el('placementNew').disabled = false;
            render();
            if (target?.create && !document.getElementById('tab-placements').classList.contains('hidden')) {
                edit(null);
            } else if (typeof target === 'string') {
                const linked = rows.find(r => r.application_id === target);
                if (linked) edit(linked);
                else toast('This offer is unavailable in the selected academic year.', 'error');
            }
        } catch {
            if (signal.aborted) return;
            el('placementCount').textContent = 'Could not load offers.';
            el('placementList').innerHTML = '<div class="workflow-state"><button class="btn btn-outline" data-retry>Try again</button></div>';
        }
    }

    function identity(s) {
        el('placementIdentity').textContent = s
            ? [s.full_name, s.branch_code, s.roll_number && 'Roll no. ' + s.roll_number,
               s.batch_year && 'Passing year ' + s.batch_year, s.email].filter(Boolean).join(' · ')
            : '';
    }

    function studentChoices() {
        const query = el('placementStudentSearch').value.trim().toLowerCase();
        const matches = students.filter(s => [s.full_name, s.email, s.roll_number].some(v => v?.toLowerCase().includes(query)));
        const select = el('placementStudent');
        select.replaceChildren(new Option(matches.length ? 'Choose a student' : 'No students found', ''));
        for (const s of matches) select.add(new Option([s.full_name, s.branch_code, s.roll_number || s.email].filter(Boolean).join(' · '), s.id));
        identity(null);
    }

    function updateOutcome() {
        const status = field('status').value;
        const closing = closed.includes(status);
        for (const [name, shown] of [['joined_on', status === 'Joined'], ['closure_reason', closing]]) {
            field(name).closest('label').classList.toggle('hidden', !shown);
            field(name).required = shown;
        }
        el('placementOutcome').textContent = closed.includes(editing?.status)
            ? 'This offer is closed. You can still add proof and correct the details.'
            : closing
            ? 'Closing the offer is final. It frees one offer slot.' + (editing?.application_id ? ' The student will see the reason.' : '')
            : status === 'Joined' ? 'Joining is a final outcome. You can still update other details.'
            : 'Leave the package blank if the company has yet to confirm it.';
    }

    async function edit(row) {
        changed = false;
        editing = row;
        form.reset();
        el('placementError').textContent = '';
        el('placementRegister').classList.add('hidden');
        form.classList.remove('hidden');
        el('placementHeading').textContent = row ? 'Offer details' : 'Record placement';
        el('placementYear').textContent = 'Academic year ' + (academicYearsCache.find(y => y.id === year)?.label || '');
        el('placementPicker').classList.toggle('hidden', Boolean(row));
        el('placementStudent').disabled = Boolean(row);
        el('placementStudentSearch').disabled = Boolean(row);
        const today = new Date();
        const localDate = new Date(today.getTime() - today.getTimezoneOffset()*60000).toISOString().slice(0,10);
        field('selection_date').max = field('joined_on').max = localDate;
        const choices = row && (closed.includes(row.status) || row.status === 'Joined')
            ? [row.status] : row?.status === 'Accepted' ? statuses.slice(1) : statuses;
        field('status').replaceChildren(...choices.map(v => new Option(v,v)));
        field('source').disabled = Boolean(row?.application_id);
        for (const input of form.querySelectorAll('[name]')) {
            if (row) input.value = row[input.name] ?? '';
        }
        updateOutcome();
        const files = row?.proofs || [];
        el('placementDownloads').replaceChildren();
        for (const f of files) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'directory-details-link';
            button.textContent = 'Download ' + f.file_name;
            button.onclick = async () => {
                try { await downloadAuthenticatedFile(`/admin/placements/proofs/${f.id}`, f.file_name); }
                catch { showError('Could not download this file. Please try again.'); }
            };
            el('placementDownloads').append(button);
        }
        el('placementFiles').disabled = files.length >= 3;
        el('placementSave').disabled = !row;
        el('placementFields').disabled = false;
        el('placementCancel').disabled = false;
        el('placementSave').textContent = row ? 'Save changes' : 'Save placement';
        window.scrollTo(0,0);
        el('placementHeading').focus({preventScroll:true});
        if (row) return identity(row);
        students = [];
        el('placementStudent').replaceChildren(new Option('Loading students…', ''));
        el('placementIdentity').textContent = '';
        const { signal } = request;
        try {
            const res = await authenticatedFetch(`/admin/students?academic_year_id=${year}`, { signal });
            const json = await safeJson(res);
            if (signal.aborted || editing || activeWorkspaceYearId !== year) return;
            if (!res.ok || !Array.isArray(json.data)) throw new Error();
            students = json.data;
            studentChoices();
            el('placementSave').disabled = !students.length;
            if (!students.length) el('placementIdentity').textContent = 'No current students in this academic year.';
        } catch {
            if (!signal.aborted) el('placementIdentity').textContent = 'Could not load students. Go back and try again.';
        }
    }

    function showError(message) {
        el('placementError').textContent = message;
        el('placementError').focus();
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (el('placementSave').disabled || year !== activeWorkspaceYearId) return;
        const data = {academic_year_id: year, user_id: editing?.user_id || el('placementStudent').value};
        if (editing) Object.assign(data, {id: editing.id, revision: editing.revision});
        for (const input of form.querySelectorAll('[name]')) data[input.name] = input.value.trim();
        for (const key of ['package_lpa','expected_joining','joined_on','confirmation']) data[key] ||= null;
        if (data.status !== 'Joined') data.joined_on = null;
        if (!closed.includes(data.status)) data.closure_reason = '';
        const files = el('placementFiles').files;
        if (files.length + (editing?.proofs.length || 0) > 3) return showError('Attach up to three files per offer.');
        if ([...files].some(f => f.size > 5*1024*1024)) return showError('Each file must be 5 MB or smaller.');
        if (data.status !== editing?.status && (closed.includes(data.status) || data.status === 'Joined')) {
            if (!confirm(`Save “${data.status}” as the final outcome for ${data.company_name}? You can still edit the other details.`)) return;
        }
        const payload = new FormData();
        payload.set('details', JSON.stringify(data));
        for (const file of files) payload.append('proofs', file);
        el('placementError').textContent = '';
        el('placementFields').disabled = el('placementCancel').disabled = el('placementSave').disabled = true;
        el('placementSave').textContent = 'Saving…';
        const current = request;
        try {
            const response = await authenticatedFetch('/admin/placements', { method:'POST', body:payload });
            const result = await safeJson(response);
            if (current !== request) return;
            if (!response.ok) throw new Error(getErrorMessage(result, 'Could not save placement.'));
            toast('Placement saved.', 'success');
            await load();
            window.scrollTo(0,0);
        } catch (error) {
            if (current !== request) return;
            el('placementFields').disabled = el('placementCancel').disabled = el('placementSave').disabled = false;
            el('placementSave').textContent = 'Try again';
            showError(error.message || 'Could not save placement. Please try again.');
        }
    });

    field('status').addEventListener('change', updateOutcome);
    el('placementStudentSearch').addEventListener('input', studentChoices);
    el('placementStudent').addEventListener('change', e => identity(students.find(s => s.id === e.target.value)));
    el('placementNew').onclick = () => edit(null);
    el('placementCancel').onclick = () => {
        if (!canLeave()) return;
        form.reset();
        form.classList.add('hidden');
        el('placementRegister').classList.remove('hidden');
        window.scrollTo(0,0);
        el('placementNew').focus({preventScroll:true});
    };
    for (const id of filters) el(id).addEventListener('input', () => { page = 1; render(); });
    el('placementList').addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-retry')) return load();
        if (button.dataset.edit) return edit(rows.find(r => r.id === button.dataset.edit));
        if (button.hasAttribute('data-clear')) resetFilters();
        if (button.dataset.page) page = Number(button.dataset.page);
        render();
        window.scrollTo(0,0);
    });
    return { load, canLeave };
})();
