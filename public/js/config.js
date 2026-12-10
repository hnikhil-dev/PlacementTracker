// If deploying Frontend separately and Backend elsewhere, paste your Backend URL here:
const REMOTE_BACKEND_URL = '';

const API_BASE_URL = (() => {
    if (REMOTE_BACKEND_URL && REMOTE_BACKEND_URL.trim()) {
        return `${REMOTE_BACKEND_URL.replace(/\/+$/, '')}/api`;
    }
    if (typeof window !== 'undefined' && window.location && window.location.origin) {
        return `${window.location.origin}/api`;
    }
    return 'http://localhost:3000/api';
})();

/**
 * Safely parse JSON from a fetch Response.
 */
async function safeJson(response, fallback = {}) {
    if (!response) return fallback;
    if (response.status === 204 || response.headers?.get('content-length') === '0') {
        return fallback;
    }
    try {
        const text = await response.text();
        if (!text || text.trim().length === 0) return fallback;
        return JSON.parse(text);
    } catch (e) {
        console.warn('safeJson: Could not parse response as JSON:', e.message);
        return fallback;
    }
}

/**
 * Extracts a user-friendly error message from FastAPI/REST responses,
 * including structured CSV dry-run error lists.
 */
function getErrorMessage(data, fallback = 'Operation failed') {
    if (!data) return fallback;
    if (typeof data === 'string') return data;
    if (data.detail) {
        if (typeof data.detail === 'string') return data.detail;
        if (typeof data.detail === 'object' && data.detail.message) {
            if (Array.isArray(data.detail.errors) && data.detail.errors.length > 0) {
                const preview = data.detail.errors
                    .slice(0, 5)
                    .map(e => `Row ${e.row_number} (${e.email || 'N/A'}): ${e.error_message}`)
                    .join(' | ');
                return `${data.detail.message} ${preview}`;
            }
            return data.detail.message;
        }
        if (Array.isArray(data.detail) && data.detail.length > 0) {
            return data.detail.map(d => d.msg || (typeof d === 'string' ? d : JSON.stringify(d))).join(', ');
        }
    }
    if (data.message && typeof data.message === 'string') return data.message;
    if (data.error && typeof data.error === 'string') return data.error;
    if (data.errors && Array.isArray(data.errors) && data.errors.length > 0) {
        return data.errors[0].msg || data.errors[0].message || JSON.stringify(data.errors[0]);
    }
    return fallback;
}

/**
 * Fetch wrapper with JWT Auth Token.
 * Only logs out on 401 Unauthorized (NOT 403 Forbidden, so role-restricted actions don't nuke session).
 */
async function authenticatedFetch(url, options = {}) {
    const token = localStorage.getItem('token');

    const headers = {
        ...options.headers,
    };

    if (!(options.body instanceof FormData)) {
        headers['Content-Type'] = 'application/json';
    }

    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
    }

    const response = await fetch(`${API_BASE_URL}${url}`, {
        ...options,
        headers
    });

    if (response.status === 401) {
        alert("Session expired. Please login again.");
        localStorage.clear();
        window.location.href = 'index.html';
        throw new Error('SESSION_EXPIRED');
    }

    return response;
}

/**
 * Download a binary/CSV/PDF endpoint via authenticated fetch and trigger browser save.
 */
async function downloadAuthenticatedFile(url, defaultFilename = 'download') {
    const res = await authenticatedFetch(url);
    if (!res.ok) {
        const err = await safeJson(res);
        throw new Error(getErrorMessage(err, 'Download failed'));
    }
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const match = disp.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : defaultFilename;

    const blobUrl = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => window.URL.revokeObjectURL(blobUrl), 1000);
}

/**
 * Revoke JWT server-side on logout before clearing localStorage.
 */
async function logoutWithRevocation() {
    try {
        await authenticatedFetch('/auth/logout', { method: 'POST' });
    } catch (_) {}
    localStorage.clear();
    window.location.href = 'index.html';
}

/**
 * Prompts user to change default/temporary password if flagged by server.
 */
function checkMustChangePassword() {
    const u = JSON.parse(localStorage.getItem('user') || 'null');
    if (!u || !u.must_change_password) return;
    if (document.getElementById('forcePwModal')) return;

    const modal = document.createElement('div');
    modal.id = 'forcePwModal';
    modal.className = 'modal';
    modal.innerHTML = `
        <div class="modal-content" style="max-width:440px;">
            <h3 style="margin-bottom:8px;color:var(--danger-text);"><i class="fas fa-key"></i> Password Change Required</h3>
            <p style="font-size:0.85rem;color:var(--text-muted);margin-bottom:14px;">
                You are signed in with a default or temporary password. Please set a new secure password to continue.
            </p>
            <form id="forcePwForm">
                <div class="form-group">
                    <label class="form-label">Current Password *</label>
                    <input type="password" id="fpCurrent" class="form-input" required>
                </div>
                <div class="form-group">
                    <label class="form-label">New Password (min 6 chars) *</label>
                    <input type="password" id="fpNew" class="form-input" minlength="6" required>
                </div>
                <button type="submit" class="btn btn-primary" style="width:100%;justify-content:center;">Update Password</button>
                <p id="fpMsg" style="font-size:0.82rem;color:var(--danger-text);margin-top:8px;"></p>
            </form>
        </div>
    `;
    document.body.appendChild(modal);

    document.getElementById('forcePwForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const currentPassword = document.getElementById('fpCurrent').value;
        const newPassword = document.getElementById('fpNew').value;
        const msgEl = document.getElementById('fpMsg');
        try {
            const res = await authenticatedFetch('/auth/update-password', {
                method: 'PATCH',
                body: JSON.stringify({ currentPassword, newPassword }),
            });
            const json = await safeJson(res);
            if (res.ok) {
                if (json.token) localStorage.setItem('token', json.token);
                u.must_change_password = false;
                localStorage.setItem('user', JSON.stringify(u));
                modal.remove();
            } else {
                msgEl.textContent = getErrorMessage(json, 'Could not update password.');
            }
        } catch (_) {
            msgEl.textContent = 'Network error.';
        }
    });
}
