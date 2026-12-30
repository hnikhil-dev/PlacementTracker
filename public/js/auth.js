// --- LOGIN LOGIC ---
document.getElementById('loginForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();

    const email = document.getElementById('email').value;
    const password = document.getElementById('password').value;

    const btnText = document.getElementById('btnText');
    const loader = document.getElementById('loader');
    const errorMsg = document.getElementById('errorMsg');

    setLoading(true, btnText, loader, errorMsg, 'Signing in…');

    try {
        const response = await fetch(`${API_BASE_URL}/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password })
        });

        const data = await safeJson(response);

        if (response.ok) {
            localStorage.setItem('token', data.token);
            localStorage.setItem('user', JSON.stringify(data.user));

            const role = (data.user.role || '').toLowerCase();
            if (role === 'admin') {
                window.location.href = 'admin.html';
            } else if (role === 'exam_section') {
                window.location.href = 'exam.html';
            } else {
                window.location.href = 'dashboard.html';
            }
        } else {
            throw new Error(getErrorMessage(data, 'Unable to sign in. Check your email address and password.'));
        }
    } catch (err) {
        showError(err.message, btnText, loader, errorMsg, 'Sign in');
    }
});

// --- POPULATE BRANCHES ON REGISTER PAGE ---
document.addEventListener('DOMContentLoaded', async () => {
    const branchSel = document.getElementById('regBranch');
    if (!branchSel) return;
    try {
        const res = await fetch(`${API_BASE_URL}/branches`);
        const json = await safeJson(res);
        const branches = Array.isArray(json.data) ? json.data : [];
        if (branches.length > 0) {
            branchSel.innerHTML = '<option value="">Select a branch</option>' +
                branches.map(b => `<option value="${b.id}">${b.code} – ${b.name}</option>`).join('');
        } else {
            branchSel.removeAttribute('required');
            branchSel.innerHTML = '<option value="">Default branch (assigned automatically)</option>';
        }
    } catch (_) {
        branchSel.removeAttribute('required');
        branchSel.innerHTML = '<option value="">Default branch (assigned automatically)</option>';
    }
});

// --- REGISTER LOGIC (Strictly Student Self-Registration) ---
document.getElementById('registerForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();

    const full_name = document.getElementById('regName').value;
    const email = document.getElementById('regEmail').value;
    const password = document.getElementById('regPassword').value;
    const branch_id = document.getElementById('regBranch')?.value || null;
    const study_year = parseInt(document.getElementById('regStudyYear')?.value || '4', 10);
    const is_dse = (document.getElementById('regAdmissionType')?.value || 'regular') === 'dse';
    const batchRaw = document.getElementById('regBatchYear')?.value;
    const batch_year = batchRaw ? parseInt(batchRaw, 10) : null;
    const roll_number = document.getElementById('regRollNo')?.value?.trim() || null;

    const btnText = document.getElementById('regBtnText');
    const loader = document.getElementById('regLoader');
    const errorMsg = document.getElementById('regErrorMsg');

    setLoading(true, btnText, loader, errorMsg, 'Creating account…');

    try {
        const response = await fetch(`${API_BASE_URL}/auth/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                full_name,
                email,
                password,
                branch_id: branch_id || null,
                study_year,
                is_dse,
                batch_year,
                roll_number
            })
        });

        const data = await safeJson(response);

        if (response.ok) {
            alert("Account created. Sign in and complete your academic records and consent in My Profile.");
            window.location.href = 'index.html';
        } else {
            throw new Error(getErrorMessage(data, 'Registration failed. Please check your details.'));
        }
    } catch (err) {
        showError(err.message, btnText, loader, errorMsg, 'Create account');
    }
});

// --- HELPERS ---
function setLoading(isLoading, btnText, loader, errorMsg, loadingText) {
    if (!btnText || !loader) return;
    if (isLoading) {
        btnText.innerText = loadingText;
        loader.classList.remove('hidden');
        if (errorMsg) errorMsg.classList.add('hidden');
    }
}

function showError(msg, btnText, loader, errorMsg, defaultText) {
    if (errorMsg) {
        errorMsg.innerText = msg;
        errorMsg.classList.remove('hidden');
    } else {
        alert(msg);
    }
    if (btnText) btnText.innerText = defaultText;
    if (loader) loader.classList.add('hidden');
}
