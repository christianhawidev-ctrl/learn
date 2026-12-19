/* School Hub portal — vanilla JS, same-origin API, no external assets. */
const API = '/api/school-hub';
const app = document.getElementById('app');
const modalRoot = document.getElementById('modal-root');
const toastRoot = document.getElementById('toast-root');
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const DAY = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
const ROLE_LABELS = {school_admin:'School Administrator',principal:'Principal',deputy_principal:'Deputy Principal',deputy_welfare:'Deputy — Student Welfare',deputy_academics_discipline:'Deputy — Academics & Discipline',head_of_studies:'Head of Studies',head_of_subject:'Head of Subject',head_of_department:'Head of Department',class_teacher:'Class Teacher',subject_teacher:'Subject Teacher',teacher:'Teacher',staff:'Staff',custom_admin:'Custom Administrator',custom:'Custom Position',student:'Student',parent:'Parent / Guardian',guardian:'Parent / Guardian'};
const state = {token:localStorage.getItem('school_hub_token') || '',data:null,page:'dashboard',selectedAssignment:null,selectedGroup:null,attendanceClass:'',attendanceDay:today()};

function updateConnectivity() {
  let banner = document.getElementById('connectivity-status');
  if (!banner) { banner = document.createElement('div'); banner.id = 'connectivity-status'; banner.setAttribute('role','status'); document.body.prepend(banner); }
  const online = navigator.onLine;
  banner.className = 'notice ' + (online ? 'success' : 'error');
  banner.style.cssText = 'position:fixed;left:12px;right:12px;bottom:12px;z-index:300;margin:0;text-align:center;box-shadow:0 8px 30px rgba(16,24,40,.18)';
  banner.textContent = online ? 'Online · school records synchronize with the server' : 'Offline · private records are not cached. Changes are not saved until you reconnect.';
  banner.style.display = online ? 'none' : 'block';
}
window.addEventListener('online', updateConnectivity); window.addEventListener('offline', updateConnectivity); updateConnectivity();
if ('serviceWorker' in navigator && (location.protocol === 'https:' || ['localhost','127.0.0.1'].includes(location.hostname))) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/school-hub-sw.js', {scope:'/school-hub/'}).catch(() => {}));
}

function toast(message, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = message;
  toastRoot.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}
function fmt(value, withTime = false) {
  if (!value) return '—';
  const d = new Date(String(value).replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, withTime ? {dateStyle:'medium',timeStyle:'short'} : {dateStyle:'medium'});
}
function badge(text, kind = '') { return `<span class="badge ${kind}">${esc(text)}</span>`; }
function statusBadge(status) {
  const map = {present:['Present','green'],joined:['Joined','green'],accepted:['Accepted','green'],graded:['Graded','green'],active:['Active','green'],pending:['Pending','amber'],late:['Late','amber'],invited:['Invited','blue'],submitted:['Submitted','blue'],draft:['Draft','blue'],published:['Published','green'],unpublished:['Unpublished',''],archived:['Archived',''],absent:['Absent','red'],declined:['Declined','red'],inactive:['Inactive','red'],late_submitted:['Late submission','amber'],reconciliation_required:['Reconciliation required','amber'],paid:['Paid','green'],partial:['Partially paid','amber'],requested:['Requested','blue'],issued:['Issued','blue'],shortlisted:['Shortlisted','blue'],interview:['Interview','amber'],waitlisted:['Waitlisted','amber'],enrolled:['Enrolled','green'],rejected:['Rejected','red'],approved:['Approved','green']};
  const x = map[status] || [status, '']; return badge(x[0], x[1]);
}
function attachmentBadge(status) {
  if (!status) return '';
  const map = {PENDING_REVIEW:['File awaiting review','amber'],APPROVED:['File approved','green'],REJECTED:['File rejected','red'],SUPERSEDED:['File replaced','']};
  const x = map[status] || [status.replaceAll('_',' '), '']; return badge(x[0], x[1]);
}
// Downloadable only when the server would actually serve the bytes:
// legacy ('') and APPROVED files yes; pending/rejected/superseded are gated.
function fileDownloadable(s) { return !!s.has_file && (!s.attachment_status || s.attachment_status === 'APPROVED'); }
function empty(text) { return `<div class="empty">${esc(text)}</div>`; }
function pageHead(title, subtitle, actions = '') { return `<div class="page-head"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div><div class="page-actions">${actions}</div></div>`; }
function stat(label, value, sub = '') { return `<div class="stat"><span class="label">${esc(label)}</span><span class="value">${esc(value)}</span>${sub ? `<span class="sub">${esc(sub)}</span>` : ''}</div>`; }
function table(headers, rows) {
  if (!rows.length) return empty('Nothing to show yet.');
  return `<div class="table-wrap"><table><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function classOptions(selected = '', includeBlank = false) {
  const classes = state.data?.classes || [];
  return `${includeBlank ? '<option value="">No class</option>' : ''}${classes.map(c => `<option value="${c.id}" ${String(c.id) === String(selected) ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}`;
}
const staffOnly = (user) => !['student','parent','guardian'].includes(user.role);
function staffOptions(selected = '', includeBlank = false) {
  const staff = (state.data?.staff || []).filter(staffOnly);
  return `${includeBlank ? '<option value="">No teacher</option>' : ''}${staff.map(u => `<option value="${u.id}" ${String(u.id) === String(selected) ? 'selected' : ''}>${esc(u.full_name)} · ${esc(u.role_label || ROLE_LABELS[u.role])}</option>`).join('')}`;
}
function studentOptions(selected = '', includeBlank = false) {
  const students = state.data?.students || [];
  return `${includeBlank ? '<option value="">Choose a student</option>' : ''}${students.map(u => `<option value="${u.id}" ${String(u.id) === String(selected) ? 'selected' : ''}>${esc(u.full_name)} · ${esc(u.username)}</option>`).join('')}`;
}
function allPeopleOptions(selected = '') {
  const people = [...(state.data?.staff || []), ...(state.data?.students || [])];
  return people.map(u => `<option value="${u.id}" ${String(u.id) === String(selected) ? 'selected' : ''}>${esc(u.full_name)} · ${esc(u.role_label || ROLE_LABELS[u.role])}</option>`).join('');
}
function fileUrl(id) { return `${API}/submissions/${id}/file`; }

// ---- offline queue (Phase 10) --------------------------------------------
const offlineQ = (typeof ELIMUVEXQueue !== 'undefined') ? ELIMUVEXQueue.makeQueue({}) : null;
function updateQueueChip() {
  const chip = document.getElementById('queue-chip');
  if (!chip || !offlineQ) return;
  const n = offlineQ.pending().length, f = offlineQ.failed().length;
  if (!n && !f) { chip.style.display = 'none'; return; }
  chip.style.display = '';
  chip.textContent = f ? `⚠ ${n} offline · ${f} failed` : `⏳ ${n} offline`;
}
async function syncOfflineQueue() {
  if (!offlineQ || !navigator.onLine || !state.token || !offlineQ.pending().length) return null;
  const headers = {'Content-Type':'application/json'};
  headers.Authorization = `Bearer ${state.token}`; headers['X-Auth-Token'] = state.token;
  const res = await offlineQ.flush((entry) => fetch(API + entry.url, {
    method: entry.method, headers,
    body: entry.body != null ? JSON.stringify(entry.body) : undefined,
  }));
  updateQueueChip();
  if (res.synced) { toast(`${res.synced} offline change${res.synced > 1 ? 's' : ''} synced`); try { await load(); } catch { /* noop */ } }
  if (res.failed) toast(`${res.failed} offline change${res.failed > 1 ? 's' : ''} rejected — open the sync queue to review`, 'error');
  return res;
}
function openQueueModal() {
  if (!offlineQ) return;
  const p = offlineQ.pending(), f = offlineQ.failed();
  const row = (e, failed) => `<div class="list-item"><div class="meta"><b>${esc(e.meta?.label || e.key)}</b><span>${esc(e.method)} ${esc(e.url)}</span>${failed ? badge(e.error, 'red') : badge('waiting to sync', 'amber')}</div><div class="actions">${failed ? `<button class="btn small" data-action="queue-retry" data-key="${esc(e.key)}">Retry</button><button class="btn small" data-action="queue-discard" data-key="${esc(e.key)}">Discard</button>` : `<button class="btn small" data-action="queue-discard" data-key="${esc(e.key)}">Discard</button>`}</div></div>`;
  showModal('Offline sync queue', `<div class="modal-body"><p class="muted">Changes saved on this device while offline. They replay automatically when you reconnect; rejected ones stay here until you retry or discard them.</p>${p.length ? `<div class="list">${p.map((e) => row(e, false)).join('')}</div>` : '<p class="muted">No pending changes.</p>'}${f.length ? `<h3 style="margin-top:14px">Rejected</h3><div class="list">${f.map((e) => row(e, true)).join('')}</div>` : ''}<div class="form-actions"><button class="btn primary" data-action="queue-flush">Sync now</button><button class="btn" data-close-modal>Close</button></div></div>`);
}
window.addEventListener('online', () => { syncOfflineQueue().catch(() => {}); });

async function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = {'Content-Type':'application/json'};
  if (state.token) { headers.Authorization = `Bearer ${state.token}`; headers['X-Auth-Token'] = state.token; }
  let response;
  try { response = await fetch(API + path, {method, headers, body:options.body !== undefined ? JSON.stringify(options.body) : undefined}); }
  catch {
    // Permitted offline actions (attendance, lesson drafts) are queued,
    // deduplicated and replayed when the connection returns — see
    // offline-queue.js and docs/OFFLINE_SYNC.md.
    if (options.offline && typeof ELIMUVEXQueue !== 'undefined') {
      offlineQ.enqueue({ ...options.offline, method, url: path, body: options.body });
      updateQueueChip();
      toast('Offline — saved on this device. It will sync automatically when you reconnect.');
      return { __queued: true };
    }
    throw new Error('You are offline or the server is unreachable. This change was not saved; reconnect and try again.');
  }
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (response.status === 401 && !['/login','/register-school'].includes(path)) {
    state.token = ''; localStorage.removeItem('school_hub_token'); state.data = null; renderAuth('Your session has expired. Please sign in again.');
  }
  if (!response.ok) throw new Error(data?.detail || data?.error || `Request failed (${response.status})`);
  return data;
}
function saveSession(result) {
  state.token = result.token;
  localStorage.setItem('school_hub_token', result.token);
  state.data = null;
  if (location.pathname.includes('/online')) renderOnline(); else load();
}
async function logout() {
  try { if (state.token) await api('/logout', {method:'POST', body:{}}); } catch {}
  state.token = ''; localStorage.removeItem('school_hub_token'); state.data = null;
  // Shared-device hygiene: never leave the previous user's queued offline
  // changes (attendance, drafts) visible or replayable by the next person.
  try {
    localStorage.removeItem(typeof ELIMUVEXQueue !== 'undefined' ? ELIMUVEXQueue.PENDING_KEY : 'elimuvex_offline_queue_v1');
    localStorage.removeItem(typeof ELIMUVEXQueue !== 'undefined' ? ELIMUVEXQueue.FAILED_KEY : 'elimuvex_offline_failed_v1');
  } catch { /* storage unavailable */ }
  renderAuth();
}

function renderRecovery(token) {
  state.data = null;
  app.innerHTML = `<div class="auth-page"><div class="auth-wrap" style="max-width:520px"><section class="auth-card"><h2>Choose a new password</h2><p class="muted">This recovery link is single-use and expires after one hour.</p><form id="recovery-form"><label class="field"><span>New password</span><input name="new_password" type="password" required minlength="8" autocomplete="new-password"></label><div class="form-error" id="recovery-error"></div><button class="btn primary block" type="submit">Reset password and revoke old sessions</button></form><a href="/school-hub">Back to sign in</a></section></div></div>`;
  $('#recovery-form').onsubmit = async event => {
    event.preventDefault(); const error = $('#recovery-error'); error.textContent = '';
    try { await api('/password-recovery/reset', {method:'POST',body:{token,new_password:new FormData(event.target).get('new_password')}}); history.replaceState(null,'',location.pathname); renderAuth('Password reset. Sign in with your new password.'); }
    catch (err) { error.textContent = err.message; }
  };
}

function renderAuth(message = '') {
  const recovery = location.hash.match(/^#recover=(.+)$/);
  if (recovery) return renderRecovery(decodeURIComponent(recovery[1]));
  state.data = null;
  app.innerHTML = `<div class="auth-page"><div class="auth-wrap">
    <img src="/static/elimuvex-logo.png" alt="ELIMUVEX — Schools, Colleges and University Campuses" style="display:block;width:min(360px,100%);margin:0 0 24px">
    <div class="auth-brand"><div class="brand-mark" style="background:#fff;padding:3px;overflow:hidden"><img src="/static/icons/icon-192.png" alt="ELIMUVEX" style="width:100%;height:100%;object-fit:cover;display:block;border-radius:11px"></div><div><h1>ELIMUVEX Campus</h1><p>Learning, attendance and school life — together</p></div></div>
    <div class="auth-grid">
      <section class="auth-card"><h2>Sign in</h2><p class="muted">Use the account given by your school.</p>
        <form id="login-form">
          <label class="field"><span>School address / slug</span><input name="school_slug" required placeholder="your-school" autocomplete="organization"></label>
          <label class="field"><span>Username</span><input name="username" required autocomplete="username"></label>
          <label class="field"><span>Password</span><input name="password" type="password" required autocomplete="current-password"></label>
          <div class="form-error" id="login-error">${esc(message)}</div>
          <button class="btn primary block" type="submit">Sign in to ELIMUVEX Campus</button>
        </form>
        <button type="button" class="link-btn" id="forgot-password" style="margin-top:12px">Forgot password?</button>
      </section>
      <section class="auth-card"><h2>Register a school</h2><p class="muted">Create a private school space and its first administrator.</p>
        <form id="register-form">
          <label class="field"><span>School name</span><input name="name" required placeholder="e.g. Green Hills School"></label>
          <label class="field"><span>School slug <small>Optional; used in the sign-in link</small></span><input name="slug" placeholder="green-hills"></label>
          <label class="field"><span>Administrator name</span><input name="admin_name" required></label>
          <label class="field"><span>Administrator username</span><input name="username" required autocomplete="username"></label>
          <label class="field"><span>Password <small>At least 8 characters</small></span><input name="password" type="password" required autocomplete="new-password"></label>
          <div class="form-error" id="register-error"></div>
          <button class="btn primary block" type="submit">Create school space</button>
        </form>
      </section>
    </div>
    <div class="auth-links"><a href="/">← ELIMUVEX Vision</a><a href="/learnlive/">ELIMUVEX Learning →</a><span>School data is separated by school.</span></div>
  </div></div>`;
  $('#login-form').onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target); const error = $('#login-error'); error.textContent = '';
    try { const result = await api('/login', {method:'POST',body:{school_slug:f.get('school_slug'),username:f.get('username'),password:f.get('password')}}); saveSession(result); }
    catch (err) { error.textContent = err.message; }
  };
  $('#register-form').onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target); const error = $('#register-error'); error.textContent = '';
    try { const result = await api('/register-school', {method:'POST',body:Object.fromEntries(f)}); saveSession(result); }
    catch (err) { error.textContent = err.message; }
  };
  $('#forgot-password').onclick = () => openForm('Recover your password', [
    {name:'school_slug',label:'School address / slug',required:true},
    {name:'username',label:'Username',required:true},
  ], async values => api('/password-recovery/request', {method:'POST',body:values}));
}

function closeModal() { modalRoot.innerHTML = ''; }
function showModal(title, body, wide = false) {
  modalRoot.innerHTML = `<div class="modal-backdrop"><div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true"><div class="modal-head"><h2>${esc(title)}</h2><button type="button" class="modal-close" data-close-modal aria-label="Close">×</button></div>${body}</div></div>`;
}
function fieldHtml(f) {
  const value = f.value ?? '';
  const common = `name="${esc(f.name)}" id="field-${esc(f.name)}" ${f.required ? 'required' : ''}`;
  let control;
  if (f.type === 'textarea') control = `<textarea ${common} placeholder="${esc(f.placeholder || '')}">${esc(value)}</textarea>`;
  else if (f.type === 'select' || f.type === 'multi') control = `<select ${common} ${f.type === 'multi' ? 'multiple' : ''}>${(f.options || []).map(o => { const ov = typeof o === 'object' ? o.value : o; const ol = typeof o === 'object' ? o.label : o; const selected = f.type === 'multi' ? (value || []).map(String).includes(String(ov)) : String(value) === String(ov); return `<option value="${esc(ov)}" ${selected ? 'selected' : ''}>${esc(ol)}</option>`; }).join('')}</select>`;
  else if (f.type === 'checkbox') control = `<label class="check-field"><input type="checkbox" name="${esc(f.name)}" ${value ? 'checked' : ''}> ${esc(f.label || '')}</label>`;
  else if (f.type === 'file') control = `<input ${common} type="file" accept=".pdf,.txt,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.jpg,.jpeg,.png,.gif,.webp,.mp4,.mov,.mp3,.wav,.zip">`;
  else control = `<input ${common} type="${esc(f.type || 'text')}" value="${esc(value)}" placeholder="${esc(f.placeholder || '')}" ${f.min !== undefined ? `min="${esc(f.min)}"` : ''} ${f.max !== undefined ? `max="${esc(f.max)}"` : ''}>`;
  if (f.type === 'checkbox') return control;
  return `<label class="field"><span>${esc(f.label)}${f.required ? ' *' : ''}</span>${control}${f.help ? `<small>${esc(f.help)}</small>` : ''}</label>`;
}
function readFile(file) {
  return new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = reject; reader.readAsDataURL(file); });
}
function openForm(title, fields, onSubmit, wide = false) {
  showModal(title, `<form id="school-form"><div class="modal-body">${fields.map(fieldHtml).join('')}<div class="form-error" id="form-error"></div><div class="form-actions"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-close-modal>Cancel</button></div></div></form>`, wide);
  const form = $('#school-form');
  form.onsubmit = async (e) => {
    e.preventDefault(); const error = $('#form-error'); error.textContent = ''; const values = {};
    try {
      for (const f of fields) {
        if (f.type === 'checkbox') values[f.name] = !!form.elements[f.name]?.checked;
        else if (f.type === 'multi') values[f.name] = new FormData(form).getAll(f.name);
        else if (f.type === 'file') {
          const file = form.elements[f.name]?.files?.[0];
          if (file) { values.file_base64 = await readFile(file); values.file_name = file.name; values.content_type = file.type || 'application/octet-stream'; }
        } else values[f.name] = new FormData(form).get(f.name) || '';
      }
      const result = await onSubmit(values);
      closeModal(); toast(result?.message || 'Request saved or submitted. Check the displayed status.', 'success'); await load();
    } catch (err) { error.textContent = err.message; }
  };
}

function navItems() {
  const p = state.data.permissions, parent = ['parent','guardian'].includes(state.data.me.role);
  const items = [['dashboard','Dashboard','⌂'],['timetable','Timetable','▦'],['classes','Classes','▤'],['assignments','Assignments','✓'],['announcements','Announcements','◉'],['assemblies','Assemblies','★'],['exams','Exams & results','∑'],['report-cards','Report cards','▤']];
  if (!parent) items.push(['requests','Requests','↗']);
  if (p.is_staff) items.push(['groups','Teacher groups','◌'],['attendance','Attendance','✓'],['lessons','Lesson plans','✎']);
  if (p.manage_users) items.push(['people','People & positions','♟'],['parents','Parent links','♧'],['admissions','Admissions','⇉']);
  if (state.data.me.role === 'student') items.push(['lessons','Lesson plans','✎']);
  if (parent) items.push(['parents','My children','♧']);
  if (p.manage_settings) items.push(['settings','School settings','⚙']);
  if (p.manage_finance || !p.is_staff) items.push(['finance','Finance','₹']);
  if (p.manage_aurascan) items.push(['aurascan','AuraScan sync','⟳']);
  if (p.manage_reports) items.push(['audit','Audit log','≡']);
  return items;
}
// ---------------------------------------------------------------- Admissions
const ADMISSION_NEXT = {
  submitted: ['shortlisted', 'interview', 'waitlisted', 'rejected'],
  shortlisted: ['interview', 'accepted', 'waitlisted', 'rejected'],
  interview: ['accepted', 'waitlisted', 'rejected'],
  waitlisted: ['shortlisted', 'interview', 'accepted', 'rejected'],
  accepted: ['enrolled', 'rejected'],
  enrolled: [], rejected: [],
};
function renderAdmissions() {
  const d = state.data;
  const list = d.admissions || [];
  const counts = {};
  list.forEach(a => { counts[a.status] = (counts[a.status] || 0) + 1; });
  const chips = Object.entries(counts).map(([k, v]) => `<span class="badge ${k === 'enrolled' ? 'green' : k === 'rejected' ? 'red' : 'blue'}">${esc(k)}: ${v}</span>`).join(' ');
  const rows = list.map(a => {
    const moves = (ADMISSION_NEXT[a.status] || []).map(s => `<button class="btn small" data-action="admission-status" data-id="${a.id}" data-status="${s}">→ ${esc(s)}</button>`).join(' ');
    return `<div class="list-item"><div class="meta"><b>${esc(a.applicant_name)}</b>${statusBadge(a.status)}<span>${esc(a.class_name || 'No class chosen')}</span><span>${esc(a.guardian_phone || a.guardian_email || '')}</span></div>${(a.previous_school || a.notes) ? `<p class="muted">${esc(a.previous_school || a.notes)}</p>` : ''}<div class="actions">${moves}</div></div>`;
  }).join('');
  return pageHead('Admissions', 'Applicant pipeline: submitted → shortlisted → interview → accepted → enrolled',
    `<button class="btn primary" data-action="new-admission">+ Record applicant</button>`) +
    `<section class="card"><div class="meta muted" style="margin-bottom:10px">${chips || 'No applicants yet'}</div>${list.length ? `<div class="list">${rows}</div>` : empty('No applicants recorded yet. Use “Record applicant” to start the pipeline.')}</section>`;
}
function openAdmissionForm() {
  const d = state.data;
  openForm('Record applicant', [
    { name: 'applicant_name', label: 'Applicant full name', required: true },
    { name: 'dob', label: 'Date of birth', placeholder: 'YYYY-MM-DD' },
    { name: 'guardian_name', label: 'Guardian name' },
    { name: 'guardian_phone', label: 'Guardian phone' },
    { name: 'guardian_email', label: 'Guardian email' },
    { name: 'class_applying', label: 'Class applying for', type: 'select',
      options: [{ value: '0', label: '— Not decided yet —' }, ...(d.classes || []).map(c => ({ value: String(c.id), label: c.name }))] },
    { name: 'previous_school', label: 'Previous school' },
    { name: 'notes', label: 'Notes', type: 'textarea' },
  ], async v => {
    await api('/admissions', { method: 'POST', body: { ...v, class_applying: Number(v.class_applying) || 0 } });
    return { message: 'Applicant recorded.' };
  });
}

// -------------------------------------------------------------- Lesson plans
function renderLessons() {
  const d = state.data, me = d.me;
  const list = d.lesson_plans || [];
  const canApprove = ['school_admin', 'principal', 'deputy_principal', 'head_of_studies', 'head_of_subject', 'head_of_department', 'deputy_academics_discipline', 'deputy_welfare'].includes(me.role);
  const rows = list.map(p => {
    const mine = p.created_by === me.id;
    const actions = [];
    if (mine && p.status === 'draft') actions.push(`<button class="btn small primary" data-action="lesson-status" data-id="${p.id}" data-status="submitted">Submit</button>`);
    if (canApprove && p.status === 'submitted') actions.push(`<button class="btn small primary" data-action="lesson-status" data-id="${p.id}" data-status="approved">Approve</button>`);
    if (canApprove && p.status === 'approved') actions.push(`<button class="btn small" data-action="lesson-status" data-id="${p.id}" data-status="draft">Return to draft</button>`);
    return `<div class="list-item"><div class="meta"><b>${esc(p.subject)}</b>${statusBadge(p.status)}<span>${esc(p.class_name || 'Class ' + p.class_id)}</span>${p.week_label ? `<span>${esc(p.week_label)}</span>` : ''}<span>${esc(p.created_by_name || '')}</span></div><p class="muted">${esc(p.objective || 'No objective written yet.')}</p><div class="actions">${actions.join(' ')}</div></div>`;
  }).join('');
  const writer = ['school_admin', 'principal', 'deputy_principal', 'head_of_studies', 'head_of_subject', 'head_of_department', 'deputy_academics_discipline', 'deputy_welfare', 'class_teacher', 'subject_teacher', 'teacher'].includes(me.role);
  return pageHead('Lesson plans', 'Draft → submit → leadership approves; students only see approved plans',
    writer ? `<button class="btn primary" data-action="new-lesson">+ New lesson plan</button>` : '') +
    `<section class="card">${list.length ? `<div class="list">${rows}</div>` : empty('No lesson plans yet.')}</section>`;
}
function openLessonForm() {
  const d = state.data;
  openForm('New lesson plan', [
    { name: 'subject', label: 'Subject', required: true },
    { name: 'class_id', label: 'Class', type: 'select', required: true,
      options: (d.classes || []).map(c => ({ value: String(c.id), label: c.name })) },
    { name: 'week_label', label: 'Week / period', placeholder: 'e.g. Week 3, Term 2' },
    { name: 'academic_year', label: 'Academic year', placeholder: 'e.g. 2026' },
    { name: 'objective', label: 'Learning objective', type: 'textarea' },
    { name: 'activities', label: 'Activities & teaching methods', type: 'textarea' },
    { name: 'reflection', label: 'Reflection (after the lesson)', type: 'textarea' },
  ], async v => {
    const body = { ...v, class_id: Number(v.class_id) };
    const r = await api('/lesson-plans', { method: 'POST', body, offline: {
      key: `lp:${(crypto.randomUUID && crypto.randomUUID()) || Date.now()}`,
      meta: { label: `Lesson draft · ${v.subject || ''}` },
    } });
    if (r.__queued) return { message: 'Lesson plan saved offline — it will sync when you reconnect.' };
    return { message: 'Lesson plan saved as draft.' };
  });
}

function renderShell() {
  const d = state.data, me = d.me, items = navItems();
  if (!items.some(x => x[0] === state.page)) state.page = 'dashboard';
  const unread = d.notifications.filter(n => !n.read_at).length;
  app.innerHTML = `<header class="topbar"><div class="topbar-brand"><div class="brand-mark" style="background:#fff;padding:3px;overflow:hidden"><img src="/static/icons/icon-192.png" alt="ELIMUVEX" style="width:100%;height:100%;object-fit:cover;display:block;border-radius:9px"></div><div><b>${esc(d.school.name)}</b><small>ELIMUVEX Campus · ${esc(d.school.slug)}</small></div></div><div class="topbar-actions"><span class="role-pill">${esc(me.position || me.role_label || ROLE_LABELS[me.role])}</span><span class="badge blue">${unread} new</span><button class="btn small" id="queue-chip" data-action="queue-status" style="display:none" title="Offline changes pending — click to review"></button><button class="btn small" data-action="logout">Log out</button></div></header>
    <div class="shell"><aside class="sidebar">${items.map(([id,label,icon]) => `<button class="nav-button ${state.page === id || (state.page === 'assignment-detail' && id === 'assignments') || (state.page === 'group-detail' && id === 'groups') ? 'active' : ''}" data-page="${id}"><span class="nav-icon">${icon}</span>${esc(label)}</button>`).join('')}<div class="sidebar-foot"><a href="/">ELIMUVEX Vision</a><br><a href="/learnlive/" data-action="bridge-learning">ELIMUVEX Learning</a><br><button class="linklike" data-action="link-status-learning" style="background:none;border:0;padding:0;color:inherit;font:inherit;cursor:pointer;text-decoration:underline">Learning link status</button></div></aside><main class="content" id="content"></main></div>`;
  renderPage();
}
function navigate(page) { state.page = page; if (location.hash.slice(1) !== page) location.hash = page; else renderPage(); }
function renderPage() {
  if (!state.data) return;
  const renderers = {dashboard:renderDashboard,timetable:renderTimetable,classes:renderClasses,people:renderPeople,parents:renderParents,settings:renderSettings,assignments:renderAssignments,'assignment-detail':renderAssignmentDetail,exams:renderExams,'report-cards':renderReportCards,finance:renderFinance,announcements:renderAnnouncements,assemblies:renderAssemblies,groups:renderGroups,'group-detail':renderGroupDetail,requests:renderRequests,attendance:renderAttendance,aurascan:renderAurascan,audit:renderAudit,admissions:renderAdmissions,lessons:renderLessons};
  const fn = renderers[state.page] || renderDashboard;
  $('#content').innerHTML = fn();
  $$('.nav-button').forEach(b => b.classList.toggle('active', b.dataset.page === state.page || (state.page === 'assignment-detail' && b.dataset.page === 'assignments') || (state.page === 'group-detail' && b.dataset.page === 'groups')));
}
async function load() {
  if (!state.token) return renderAuth();
  try {
    state.data = await api('/bootstrap');
    if (state.data.permissions.manage_finance || !state.data.permissions.is_staff) state.data.finance = await api('/finance/overview');
    // Phase 4 modules: admissions (people managers) + lesson plans (staff/students).
    if (state.data.permissions.manage_users) { try { state.data.admissions = (await api('/admissions')).admissions; } catch { state.data.admissions = []; } }
    if (state.data.permissions.is_staff || state.data.me.role === 'student') { try { state.data.lesson_plans = (await api('/lesson-plans')).lesson_plans; } catch { state.data.lesson_plans = []; } }
    if (location.hash.slice(1)) state.page = location.hash.slice(1); renderShell();
    updateQueueChip();
    // Replay anything queued from a previous offline session (non-blocking).
    if (navigator.onLine) syncOfflineQueue().catch(() => {});
  }
  catch (err) { toast(err.message, 'error'); if (!state.data) renderAuth(err.message); }
}

function renderDashboard() {
  const d = state.data, me = d.me;
  const pending = d.requests.filter(r => r.recipient_id === me.id && r.status === 'pending').length;
  const unread = d.notifications.filter(n => !n.read_at).length;
  const entries = d.timetable?.entries || [];
  const next = entries.slice(0, 5);
  const announcements = d.announcements.slice(0, 5);
  const parent = ['parent','guardian'].includes(me.role);
  return pageHead(`Welcome, ${me.full_name}`, `${d.school.name} · ${me.role_label || ROLE_LABELS[me.role]}`, parent ? '' : `<button class="btn primary" data-action="new-request">Request a meeting</button>`) +
    `<div class="stats">${stat('Classes',d.classes.length,'Available to you')}${stat(parent ? 'Linked children' : 'Students',d.students.length,d.permissions.is_staff ? 'In your school' : parent ? 'Only your linked children' : 'Your account')}${stat('Pending requests',pending,'Waiting for you')}${stat('Unread updates',unread,'Notifications')}</div>
    <div class="grid two"><section class="card"><h2>Next lessons</h2>${next.length ? `<div class="list">${next.map(e => `<div class="list-item"><h3>${esc(e.subject)} · ${esc(e.class_name)}</h3><p class="muted">${DAY[e.weekday]} · ${esc(e.start)}–${esc(e.end)} · ${esc(e.teacher_name || 'Teacher')}</p>${e.room ? `<span class="badge">${esc(e.room)}</span>` : ''}</div>`).join('')}</div>` : empty('No published lessons yet.')}</section>
    <section class="card"><h2>Recent announcements</h2>${announcements.length ? `<div class="list">${announcements.map(a => `<div class="list-item"><h3>${esc(a.title)}</h3><p>${esc(a.body)}</p><span class="meta">${esc(a.author_name)} · ${fmt(a.created_at)}</span></div>`).join('')}</div>` : empty('No announcements for you yet.')}</section></div>
    <section class="card" style="margin-top:16px"><h2>Notifications ${unread ? badge(unread + ' unread','blue') : ''}</h2>${d.notifications.length ? d.notifications.map(n => `<div class="notification ${n.read_at ? '' : 'unread'}"><div><b>${esc(n.title)}</b><div class="small muted">${esc(n.body)} · ${fmt(n.created_at,true)}</div></div>${n.read_at ? '' : `<button class="btn small" data-action="read-notification" data-id="${n.id}">Mark read</button>`}</div>`).join('') : empty('You are all caught up.')}${unread ? `<div class="form-actions"><button class="btn small" data-action="read-all-notifications">Mark all read</button></div>` : ''}</section>`;
}

function renderTimetable() {
  const d = state.data, p = d.permissions, t = d.timetable;
  let html = pageHead('Timetable','Published lessons and class allocations',p.manage_timetable ? `<button class="btn primary" data-action="new-timetable">+ New timetable</button>` : '');
  if (t) {
    html += `<section class="card"><h2>${esc(t.name)} ${statusBadge('published')}</h2><p class="muted small">Published ${fmt(t.published_at,true)}</p>${table(['Day','Time','Class','Subject','Teacher','Room',''],t.entries.map(e => [DAY[e.weekday],`${esc(e.start)}–${esc(e.end)}`,esc(e.class_name),esc(e.subject),esc(e.teacher_name),esc(e.room || '—'),p.manage_timetable ? `<button class="btn small" data-action="substitute-teacher" data-timetable="${t.id}" data-entry="${e.id}">Substitute</button>` : '']))}${p.manage_timetable ? `<button class="btn small danger" data-action="unpublish-timetable" data-id="${t.id}" style="margin-top:12px">Unpublish</button>` : ''}</section>`;
  } else html += empty('No timetable has been published yet.');
  if (p.manage_timetable) {
    html += `<section class="card" style="margin-top:16px"><h2>Timetable versions</h2><p class="muted small">Publishing a new version updates teacher allocations and class-teacher assignments.</p><div class="list">${d.timetables.map(x => `<div class="list-item"><div class="meta">${statusBadge(x.status)}<span>${esc(x.name)}</span><span>${x.entries.length} lessons</span></div><div class="actions">${x.status === 'draft' ? `<button class="btn small" data-action="edit-timetable" data-id="${x.id}">Edit</button><button class="btn small primary" data-action="publish-timetable" data-id="${x.id}">Publish</button><button class="btn small danger" data-action="delete-timetable" data-id="${x.id}">Delete</button>` : ''}</div></div>`).join('') || empty('No timetable drafts yet.')}</div></section>`;
  }
  return html;
}

function renderClasses() {
  const d = state.data, p = d.permissions;
  const actions = `${p.can_manage_class_admin ? '<button class="btn" data-action="new-class">+ New class</button>' : ''}${p.can_enroll_students ? '<button class="btn primary" data-action="new-student">Register student</button>' : ''}`;
  return pageHead('Classes & enrolment','Classes, class teachers and student registration',actions) + table(['Class','Class teacher','Students','Subjects','Actions'],d.classes.map(c => [esc(c.name),esc(c.class_teacher_name || 'Not assigned'),String(c.student_count),esc(c.subjects.join(', ') || '—'),`<div class="actions">${p.can_manage_class_admin ? `<button class="btn small" data-action="edit-class" data-id="${c.id}">Edit</button><button class="btn small" data-action="assign-teacher" data-id="${c.id}">Assign teacher</button>` : ''}${p.can_enroll_students ? `<button class="btn small" data-action="enroll-student" data-id="${c.id}">Enrol student</button>` : ''}</div>`]) || empty('No classes available.'));
}

function renderPeople() {
  const d = state.data;
  if (!d.permissions.manage_users) return pageHead('People & positions','Your school directory') + empty('You do not have permission to manage people.');
  const userRow = u => [esc(u.full_name),esc(u.username),esc(u.role_label || ROLE_LABELS[u.role]),esc(u.position),statusBadge(u.active ? 'active' : 'inactive'),`<button class="btn small" data-action="edit-user" data-id="${u.id}">Edit</button>`];
  return pageHead('People & positions','Register teachers, students and school leadership',`<button class="btn primary" data-action="new-user">+ Add person</button>`) + `<div class="grid two"><section class="card"><h2>Staff & leadership</h2>${table(['Name','Username','Position','Title','Status',''],d.staff.map(userRow))}</section><section class="card"><h2>Students</h2>${table(['Name','Username','Position','Title','Status',''],d.students.map(userRow))}</section></div>`;
}

function renderAssignments() {
  const d = state.data;
  return pageHead('Assignments','Work sent to classes and submissions received',d.permissions.manage_classes ? `<button class="btn primary" data-action="new-assignment">+ New assignment</button>` : '') + (d.assignments.length ? `<div class="list">${d.assignments.map(a => `<div class="list-item"><div class="meta">${badge(a.class_name,'blue')}${badge(a.subject)}${a.due_date ? `<span>Due ${fmt(a.due_date)}</span>` : ''}</div><h3 style="margin-top:8px">${esc(a.title)}</h3><p class="muted">${esc(a.description || 'No description')}</p><div class="meta"><span>By ${esc(a.teacher_name)}</span><span>${a.submission_count} submissions</span><span>${a.max_points} points</span></div><div class="actions"><button class="btn small primary" data-action="open-assignment" data-id="${a.id}">Open assignment</button></div></div>`).join('')}</div>` : empty('No assignments yet.'));
}
function renderAssignmentDetail() {
  const d = state.data, a = d.assignments.find(x => x.id === Number(state.selectedAssignment));
  if (!a) return pageHead('Assignment not found','') + `<button class="btn back-button" data-action="back-assignments">← Back to assignments</button>`;
  const own = d.submissions.find(s => s.assignment_id === a.id && s.student_id === d.me.id);
  const subs = d.submissions.filter(s => s.assignment_id === a.id);
  let html = `<button class="btn small back-button" data-action="back-assignments">← Back to assignments</button>` + pageHead(a.title,`${a.class_name} · ${a.subject} · ${a.max_points} points`,d.permissions.manage_classes ? `<button class="btn" data-action="new-assignment">+ New assignment</button>` : '');
  html += `<section class="card"><h2>Assignment</h2><p>${esc(a.description || 'No description')}</p><div class="meta muted">Due ${fmt(a.due_date)} · Sent by ${esc(a.teacher_name)}</div></section>`;
  if (d.me.role === 'student') {
    html += `<section class="card" style="margin-top:16px"><h2>Your submission</h2>${own ? `<p>${esc(own.content || 'Attached project')}</p><div class="meta">${statusBadge(own.status)} ${attachmentBadge(own.attachment_status)} ${own.grade !== null ? `<b>Grade: ${own.grade} / ${own.max_points}</b>` : ''}</div>${own.feedback ? `<p class="notice">Feedback: ${esc(own.feedback)}</p>` : ''}${own.has_file && own.attachment_status !== 'REJECTED' && own.attachment_status !== 'SUPERSEDED' ? `<button class="btn small" data-action="download-file" data-id="${own.id}">Download attached file</button>` : ''}<div class="form-actions"><button class="btn primary" data-action="submit-work" data-id="${a.id}">${own ? 'Resubmit work' : 'Submit work'}</button></div>` : `<p class="muted">You have not submitted this assignment yet.</p><button class="btn primary" data-action="submit-work" data-id="${a.id}">Submit work</button>`}</section>`;
  } else if (['parent','guardian'].includes(d.me.role)) {
    html += `<section class="card" style="margin-top:16px"><h2>Linked children’s submissions (${subs.length})</h2>${subs.length ? `<div class="list">${subs.map(s => `<div class="list-item"><div class="meta"><b>${esc(s.student_name)}</b>${statusBadge(s.status)} ${attachmentBadge(s.attachment_status)}<span>${fmt(s.submitted_at,true)}</span></div><p style="margin-top:8px">${esc(s.content || 'Attached project')}</p>${fileDownloadable(s) ? `<button class="btn small" data-action="download-file" data-id="${s.id}">Download file</button>` : ''}${s.grade !== null ? `<p class="notice success"><b>${s.grade} / ${s.max_points}</b> · ${esc(s.feedback || 'No feedback')}</p>` : ''}</div>`).join('')}</div>` : empty('No linked-child submissions yet.')}</section>`;
  } else {
    html += `<section class="card" style="margin-top:16px"><h2>Submissions (${subs.length})</h2>${subs.length ? `<div class="list">${subs.map(s => `<div class="list-item"><div class="meta"><b>${esc(s.student_name)}</b>${statusBadge(s.status)} ${attachmentBadge(s.attachment_status)}<span>${fmt(s.submitted_at,true)}</span></div><p style="margin-top:8px">${esc(s.content || 'Attached project')}</p>${s.has_file && s.attachment_status !== 'REJECTED' && s.attachment_status !== 'SUPERSEDED' ? `<button class="btn small" data-action="download-file" data-id="${s.id}">Download file</button>` : ''}${s.grade !== null ? `<p class="notice success"><b>${s.grade} / ${s.max_points}</b> · ${esc(s.feedback || 'No feedback')}</p>` : `<div class="form-actions"><button class="btn small primary" data-action="grade-submission" data-id="${s.id}">Mark & return result</button></div>`}${s.attachment_status === 'PENDING_REVIEW' ? `<div class="form-actions"><button class="btn small primary" data-action="approve-attachment" data-id="${s.id}">Approve file</button><button class="btn small danger" data-action="reject-attachment" data-id="${s.id}">Reject file</button></div>` : ''}</div>`).join('')}</div>` : empty('No students have submitted yet.')}</section>`;
  }
  return html;
}

function renderAnnouncements() {
  const d = state.data;
  return pageHead('Announcements','School, staff, student and class notices',(d.permissions.is_leadership || d.permissions.manage_classes) ? `<button class="btn primary" data-action="new-announcement">+ New announcement</button>` : '') + (d.announcements.length ? `<div class="list">${d.announcements.map(a => `<div class="list-item"><div class="meta">${badge(a.audience === 'class' ? 'Class: ' + a.class_name : a.audience,'blue')}<span>${esc(a.author_name)} · ${fmt(a.created_at,true)}</span></div><h3 style="margin-top:8px">${esc(a.title)}</h3><p>${esc(a.body)}</p>${a.author_id === d.me.id || d.permissions.can_manage_all ? `<div class="actions"><button class="btn small danger" data-action="delete-announcement" data-id="${a.id}">Delete</button></div>` : ''}</div>`).join('')}</div>` : empty('No announcements for you.'));
}
function renderAssemblies() {
  const d = state.data;
  return pageHead('Assemblies','Whole-school, student and class gatherings',d.permissions.is_leadership ? `<button class="btn primary" data-action="new-assembly">+ New assembly</button>` : '') + (d.assemblies.length ? `<div class="list">${d.assemblies.map(a => `<div class="list-item request-card"><div class="meta">${badge(a.audience === 'class' ? 'Class: ' + a.class_name : a.audience,'blue')}<span>${fmt(a.starts_at,true)}</span><span>${a.present} present</span></div><h3 style="margin-top:8px">${esc(a.title)}</h3><p>${esc(a.body)}</p><div class="actions">${a.joined ? badge('You joined','green') : `<button class="btn small primary" data-action="join-assembly" data-id="${a.id}">Join assembly</button>`}${d.permissions.is_leadership ? `<button class="btn small" data-action="assembly-attendance" data-id="${a.id}">Mark attendance</button>` : ''}</div></div>`).join('')}</div>` : empty('No assemblies for you.'));
}
function renderGroups() {
  const d = state.data;
  return pageHead('Teacher groups','Purpose-based staff conversations',d.permissions.is_staff ? `<button class="btn primary" data-action="new-group">+ New group</button>` : '') + (d.groups.length ? `<div class="grid two">${d.groups.map(g => `<div class="list-item"><div class="meta">${badge(g.member_count + ' members','blue')}</div><h3 style="margin-top:8px">${esc(g.name)}</h3><p class="muted">${esc(g.purpose || 'Teacher conversation')}</p><button class="btn small primary" data-action="open-group" data-id="${g.id}">Open chat</button></div>`).join('')}</div>` : empty('You are not in a teacher group yet.'));
}
function renderGroupDetail() {
  const d = state.data, g = d.groups.find(x => x.id === Number(state.selectedGroup));
  if (!g) return pageHead('Group not found','') + `<button class="btn" data-action="back-groups">← Back to groups</button>`;
  return `<button class="btn small back-button" data-action="back-groups">← Back to groups</button>` + pageHead(g.name,g.purpose || 'Teacher group') + `<section class="card"><div class="chat-box">${g.messages.length ? g.messages.map(m => `<div class="message ${m.sender_id === d.me.id ? 'own' : ''}"><div>${esc(m.body)}</div><div class="meta">${esc(m.sender_name)} · ${fmt(m.created_at,true)}</div></div>`).join('') : empty('No messages yet. Start the conversation.')}</div><div class="chat-form"><textarea class="input" id="group-message" placeholder="Write a message…" maxlength="2000"></textarea><button class="btn primary" data-action="send-group-message" data-id="${g.id}">Send</button></div></section>`;
}
function renderRequests() {
  const d = state.data, me = d.me;
  const rows = d.requests.map(r => {
    const incoming = r.recipient_id === me.id;
    return `<div class="list-item request-card ${esc(r.status)}"><div class="meta">${badge(incoming ? 'Incoming' : 'Outgoing','blue')}${badge(r.kind.replaceAll('_',' '))}${badge(r.mode)}</div><h3 style="margin-top:8px">${esc(incoming ? r.sender_name : r.recipient_name)}</h3><p>${esc(r.reason || 'No reason provided')}</p><div class="meta"><span>${fmt(r.created_at,true)}</span>${statusBadge(r.status)}</div><div class="actions">${incoming && r.status === 'pending' ? `<button class="btn small primary" data-action="respond-request" data-id="${r.id}" data-status="accepted">Accept</button><button class="btn small danger" data-action="respond-request" data-id="${r.id}" data-status="declined">Decline</button>` : ''}${r.meeting_url ? `<a class="btn small primary" href="${esc(r.meeting_url)}">Open online room</a>` : ''}</div></div>`;
  });
  const canRequest = !['parent','guardian'].includes(me.role);
  return pageHead('Calls & meeting requests','Requests show who contacted you and whether they are accepted',canRequest ? `<button class="btn primary" data-action="new-request">+ New request</button>` : '') + (rows.length ? `<div class="list">${rows.join('')}</div>` : empty('No meeting requests yet.'));
}
function renderAttendance() {
  const d = state.data;
  if (!d.permissions.manage_classes) return pageHead('Attendance','') + empty('Attendance is available to class managers and assigned teachers.');
  if (!state.attendanceClass && d.classes.length) state.attendanceClass = String(d.classes[0].id);
  const cid = Number(state.attendanceClass), day = state.attendanceDay;
  const roster = d.students.filter(s => (s.class_ids || []).map(Number).includes(cid));
  const records = d.attendance.filter(a => a.class_id === cid && a.day === day);
  return pageHead('Attendance','Mark students present, late or absent') + `<section class="card"><div class="entry-grid"><label class="field"><span>Class</span><select data-attendance-filter="class">${classOptions(cid)}</select></label><label class="field"><span>Day</span><input type="date" data-attendance-filter="day" value="${esc(day)}"></label></div></section><section class="card" style="margin-top:16px"><h2>${esc(d.classes.find(c => c.id === cid)?.name || 'Class')} · ${esc(day)}</h2>${roster.length ? table(['Student','Status','Mark'],roster.map(s => { const r = records.find(a => a.student_id === s.id); return [esc(s.full_name),r ? statusBadge(r.status) : badge('Not marked'),`<div class="actions">${['present','late','absent'].map(st => `<button class="btn small ${r?.status === st ? 'primary' : ''}" data-action="mark-attendance" data-class="${cid}" data-student="${s.id}" data-day="${esc(day)}" data-status="${st}">${st[0].toUpperCase()+st.slice(1)}</button>`).join('')}</div>`];})) : empty('No students in this class. Register or enrol students first.')}</section>`;
}
function renderAurascan() {
  const d = state.data;
  if (!d.permissions.manage_aurascan) return pageHead('AuraScan sync','') + empty('Only the school administrator can manage this connection.');
  const a = d.aurascan || {enabled:false,data_dir:'',database:'',synced_people:0};
  return pageHead('AuraScan sync','Independent AuraScan storage for this school') + `<section class="card"><div class="meta">${statusBadge(a.enabled ? 'active' : 'inactive')}<span>${a.synced_people} synced people</span></div><h2 style="margin-top:12px">${a.enabled ? 'Dedicated sync is enabled' : 'Sync is disabled'}</h2><p class="muted">School Hub attendance continues to work without AuraScan sync. When enabled, people and attendance are written only to this school’s dedicated AuraScan database; face images are not copied.</p><p class="small"><b>Data directory:</b> <code>${esc(a.data_dir || 'Not created yet')}</code></p><p class="small muted">Start a separate AuraScan instance with this directory as <code>AURASCAN_DATA</code>. Keep each school’s instance and credentials separate.</p><div class="form-actions"><button class="btn primary" data-action="edit-aurascan">${a.enabled ? 'Change sync setting' : 'Enable dedicated sync'}</button></div></section>`;
}
function renderAudit() {
  const d = state.data;
  if (!d.permissions.manage_reports) return pageHead('Audit log','') + empty('You do not have permission to view this log.');
  return pageHead('Audit log','Recent security and school administration actions') + table(['When','User','Action','Detail'],(d.audit || []).map(a => [fmt(a.created_at,true),esc(a.user_id || 'System'),esc(a.action),esc(a.detail)]));
}

function renderParents() {
  const d = state.data, parentView = ['parent','guardian'].includes(d.me.role);
  const links = d.parent_links || [];
  const rows = links.map(l => [esc(parentView ? l.student_name : l.parent_name), parentView ? '' : esc(l.parent_name), esc(l.relationship || 'Parent/Guardian'), statusBadge(l.active ? 'active' : 'inactive'), parentView ? '' : `<button class="btn small danger" data-action="unlink-parent" data-parent="${l.parent_id}" data-student="${l.student_id}">Unlink</button>`]);
  return pageHead(parentView ? 'My children' : 'Parent & guardian links', parentView ? 'Only records for your active linked children are shown.' : 'Link parent accounts to students within this school.', !parentView && d.permissions.manage_users ? `<button class="btn primary" data-action="link-parent">+ Link a child</button>` : '') + table(parentView ? ['Child','Relationship','Status'] : ['Parent','Child','Relationship','Status',''], parentView ? rows.map(r => [r[0],r[2],r[3]]) : rows) + (parentView && !links.length ? empty('No active child links yet. Contact your school administrator.') : '');
}

function renderSettings() {
  const d = state.data, s = d.settings || {}, can = d.permissions.manage_settings;
  return pageHead('School settings','Branding, academic years, terms and subjects',can ? `<button class="btn primary" data-action="edit-settings">Edit school settings</button>` : '') + `<div class="grid two"><section class="card"><h2>${esc(s.brand_name || d.school.name)}</h2><p class="muted">${esc(s.academic_year || 'No academic year set')} · ${esc(s.current_term || 'No current term')}</p><p class="small">Timezone: ${esc(s.timezone || 'Africa/Nairobi')}</p>${s.logo_url ? `<img src="${esc(s.logo_url)}" alt="School logo" style="max-height:80px;max-width:100%">` : ''}</section><section class="card"><h2>Academic terms</h2>${table(['Term','Year','Dates'],(d.terms || []).map(t => [esc(t.name),esc(t.academic_year),`${esc(t.start_date || '—')} – ${esc(t.end_date || '—')}`]))}${can ? `<button class="btn small" data-action="new-term" style="margin-top:12px">+ Add term</button>` : ''}</section></div><section class="card" style="margin-top:16px"><h2>Subjects</h2>${table(['Subject','Class'],(d.subjects || []).map(x => [esc(x.name),esc(x.class_id ? (d.classes.find(c => c.id === x.class_id)?.name || x.class_id) : 'All classes')]))}${can ? `<button class="btn small" data-action="new-subject" style="margin-top:12px">+ Add subject</button>` : ''}</section>`;
}

function renderExams() {
  const d = state.data, canManage = d.permissions.manage_classes || d.permissions.manage_grading, canCreate = d.permissions.manage_classes;
  const exams = d.exams || [], results = d.exam_results || [];
  return pageHead('Exams & results','Exam allocations, approved marks and result visibility',canCreate ? `<button class="btn primary" data-action="new-exam">+ New exam</button>` : '') + (exams.length ? exams.map(e => {
    const ownResults = results.filter(r => r.exam_id === e.id);
    return `<section class="card" style="margin-bottom:16px"><div class="meta">${badge(e.class_name,'blue')}${statusBadge(e.status)}<span>${esc(e.exam_date)} · ${e.max_marks} marks</span></div><h2 style="margin-top:10px">${esc(e.title)} · ${esc(e.subject)}</h2><p class="muted small">${esc(e.academic_year || 'Academic year not set')} · ${ownResults.length} visible result(s)</p>${ownResults.length ? table(['Student','Marks','Grade','Status'],ownResults.map(r => [esc(r.student_name),`${r.marks ?? '—'} / ${e.max_marks}`,esc(r.grade || '—'),statusBadge(r.approved ? 'published' : 'draft')])) : empty('No visible approved results.')}<div class="actions">${canManage ? `<button class="btn small" data-action="enter-marks" data-id="${e.id}">Enter marks</button>` : ''}${d.permissions.manage_grading ? `<button class="btn small primary" data-action="publish-exam" data-id="${e.id}">Publish exam</button>` : ''}${ownResults.filter(r => !r.approved && d.permissions.manage_grading).map(r => `<button class="btn small primary" data-action="approve-result" data-exam="${e.id}" data-student="${r.student_id}">Approve ${esc(r.student_name)}</button>`).join('')}</div></section>`;
  }).join('') : empty('No exams available.'));
}

function renderReportCards() {
  const d = state.data, cards = d.report_cards || [];
  return pageHead('Report cards','Versioned snapshots of approved exam results',d.permissions.manage_grading ? `<button class="btn primary" data-action="new-report-card">+ Generate report card</button>` : '') + (cards.length ? table(['Student','Year / term','Version','Status','Actions'],cards.map(c => [esc(c.student_name),`${esc(c.academic_year)} · ${c.term_id || 'School year'}`,String(c.version),statusBadge(c.status),`<button class="btn small" data-action="view-report-card" data-id="${c.id}">View</button>${c.status !== 'published' && d.permissions.manage_grading ? ` <button class="btn small primary" data-action="publish-report-card" data-id="${c.id}">Publish</button>` : ''}`])) : empty('No report cards available.'));
}

function renderFinance() {
  const d = state.data, f = d.finance;
  if (!f) return pageHead('Finance','School fees, invoices and verified receipts') + empty('Finance records are unavailable or you do not have permission.');
  const canManage = d.permissions.manage_finance;
  const callback = state.mpesaCallback ? `<div class="notice success"><b>One-time M-Pesa callback URL:</b><br><code>${esc(state.mpesaCallback)}</code><p class="small">Copy it now. It will not be shown again; rotate it if exposed.</p></div>` : '';
  return pageHead('Finance','Fees, balances, invoices, payments and receipts',canManage ? `<button class="btn" data-action="mpesa-settings">M-Pesa setup</button> <button class="btn" data-action="new-fee">+ Fee structure</button> <button class="btn primary" data-action="new-invoice">+ Invoice</button>` : '') + callback + `<div class="stats">${stat('Invoiced','KES ' + Number(f.summary.invoiced).toFixed(2))}${stat('Verified paid','KES ' + Number(f.summary.paid).toFixed(2))}${stat('Outstanding','KES ' + Number(f.summary.balance).toFixed(2))}${stat('Receipts',f.receipts.length,'Provider receipts only')}</div><section class="card"><h2>Invoices & balances</h2>${table(['Invoice','Student','Amount','Paid','Balance','Status'],f.invoices.map(i => [esc(i.invoice_number),esc(i.student_name),Number(i.amount).toFixed(2),Number(i.paid).toFixed(2),Number(i.balance).toFixed(2),statusBadge(i.status) + (i.available_for_payment > 0 ? ` <button class="btn small primary" data-action="pay-invoice" data-id="${i.id}">Pay</button>` : '')])) || empty('No invoices yet.')}</section><section class="card" style="margin-top:16px"><h2>Payment attempts & receipts</h2>${f.payments.length ? table(['Reference','Amount','Status','Receipt','Result'],f.payments.map(p => [esc(p.reference),Number(p.amount).toFixed(2),statusBadge(p.status),esc(p.receipt_number || '—'),esc(p.result_desc || '—')])) : empty('No payment attempts. No payment has been fabricated.')}</section>${canManage ? `<section class="card" style="margin-top:16px"><h2>Adjustments & refunds</h2><p class="muted small">Adjustments are authorized ledger entries. Refund requests do not move money until a real provider confirms them.</p><button class="btn small" data-action="new-adjustment">+ New adjustment / refund request</button></section>` : ''}`;
}

function openTermForm() {
  openForm('Add academic term', [
    {name:'name',label:'Term name',required:true,value:'Term 1'}, {name:'academic_year',label:'Academic year',required:true},
    {name:'start_date',label:'Start date',type:'date'}, {name:'end_date',label:'End date',type:'date'},
  ], async values => api('/terms', {method:'POST',body:values}));
}
function openSubjectForm() {
  openForm('Add subject', [
    {name:'name',label:'Subject name',required:true}, {name:'class_id',label:'Class (optional)',type:'select',options:[{value:'',label:'All classes'},...state.data.classes.map(c => ({value:c.id,label:c.name}))]},
  ], async values => api('/subjects', {method:'POST',body:values}));
}
function openReportCardForm() {
  openForm('Generate report card from approved marks', [
    {name:'student_id',label:'Student',type:'select',required:true,options:state.data.students.map(s => ({value:s.id,label:s.full_name}))},
    {name:'term_id',label:'Term',type:'select',options:[{value:'',label:'School year'},...state.data.terms.map(t => ({value:t.id,label:`${t.name} · ${t.academic_year}`}))]},
    {name:'academic_year',label:'Academic year (if no term)',value:state.data.settings?.academic_year || ''},
  ], async values => api(`/students/${values.student_id}/report-cards`, {method:'POST',body:{term_id:values.term_id || 0,academic_year:values.academic_year}}));
}
function openParentLinkForm() {
  const parents = state.data.staff.filter(u => ['parent','guardian'].includes(u.role));
  if (!parents.length) return toast('Create a parent or guardian account first.','error');
  openForm('Link a parent or guardian to children', [
    {name:'parent_id',label:'Parent / guardian',type:'select',required:true,options:parents.map(u => ({value:u.id,label:`${u.full_name} · ${u.username}`}))},
    {name:'student_ids',label:'Children',type:'multi',required:true,options:state.data.students.map(u => ({value:u.id,label:`${u.full_name} · ${u.username}`}))},
    {name:'relationship',label:'Relationship',value:'Parent/Guardian'},
  ], async values => api(`/parents/${values.parent_id}/links`, {method:'POST',body:{student_ids:values.student_ids,relationship:values.relationship}}));
}
function openSettingsForm() {
  const s = state.data.settings || {};
  openForm('School branding and academic settings', [
    {name:'brand_name',label:'School display name',required:true,value:s.brand_name || state.data.school.name},
    {name:'logo_url',label:'Logo path or HTTPS URL',value:s.logo_url || ''},
    {name:'primary_color',label:'Primary color (hex)',value:s.primary_color || '#4f46e5'},
    {name:'academic_year',label:'Academic year',value:s.academic_year || ''},
    {name:'current_term',label:'Current term',value:s.current_term || ''},
    {name:'timezone',label:'Timezone',value:s.timezone || 'Africa/Nairobi'},
  ], async values => api('/settings', {method:'PUT',body:values}));
}
function openExamForm() {
  openForm('Create exam', [
    {name:'class_id',label:'Class',type:'select',required:true,options:state.data.classes.map(c => ({value:c.id,label:c.name}))},
    {name:'term_id',label:'Term',type:'select',options:[{value:'',label:'School year'},...state.data.terms.map(t => ({value:t.id,label:`${t.name} · ${t.academic_year}`}))]},
    {name:'title',label:'Exam title',required:true}, {name:'subject',label:'Subject',required:true,value:'General'},
    {name:'exam_date',label:'Exam date',type:'date',required:true}, {name:'max_marks',label:'Maximum marks',type:'number',required:true,value:100,min:1},
    {name:'grading_scheme_id',label:'Grading scheme',type:'select',options:state.data.grading_schemes.map(s => ({value:s.id || '',label:s.name}))},
  ], async values => api('/exams', {method:'POST',body:values}));
}
function openMarkForm(exam) {
  const students = state.data.students.filter(s => (s.class_ids || []).map(Number).includes(Number(exam.class_id)));
  openForm(`Enter marks · ${exam.title}`, [
    {name:'student_id',label:'Student',type:'select',required:true,options:students.map(s => ({value:s.id,label:s.full_name}))},
    {name:'marks',label:`Marks (maximum ${exam.max_marks})`,type:'number',required:true,min:0,max:exam.max_marks},
    {name:'feedback',label:'Feedback',type:'textarea'}, {name:'reason',label:'Reason for editing approved marks',help:'Required when replacing an approved mark'},
  ], async values => api(`/exams/${exam.id}/results/${values.student_id}`, {method:'PUT',body:values}));
}
async function viewReportCard(id) {
  const result = await api(`/report-cards/${id}`), c = result.card;
  showModal(`Report card · ${result.student.full_name}`, `<div class="modal-body"><p><b>${esc(result.school.name)}</b> · ${esc(c.academic_year)} · version ${c.version} ${statusBadge(c.status)}</p>${table(['Subject','Marks','Grade','Feedback'],result.entries.map(e => [esc(e.subject),`${e.marks} / ${e.max_marks}`,esc(e.grade),esc(e.feedback || '—')]))}</div>`, true);
}
function openMpesaForm() {
  openForm('M-Pesa Daraja setup (server secrets)', [
    {name:'environment',label:'Environment',type:'select',value:'sandbox',options:[{value:'sandbox',label:'Sandbox'},{value:'live',label:'Live'}]},
    {name:'shortcode',label:'Business shortcode',required:true}, {name:'till_number',label:'Till number (if Buy Goods)',value:''},
    {name:'public_url',label:'Public HTTPS callback base URL',required:true,placeholder:'https://school.example.com'},
    {name:'consumer_key',label:'Daraja consumer key',type:'password',required:true}, {name:'consumer_secret',label:'Daraja consumer secret',type:'password',required:true},
    {name:'passkey',label:'Daraja passkey',type:'password',required:true}, {name:'callback_secret',label:'Optional callback relay HMAC secret',type:'password'},
  ], async values => { const result = await api('/finance/mpesa', {method:'PUT',body:values}); state.mpesaCallback = result.callback_url || ''; });
}
function openInvoiceForm() {
  openForm('Create school invoice', [
    {name:'student_id',label:'Student',type:'select',required:true,options:state.data.students.map(s => ({value:s.id,label:s.full_name}))},
    {name:'description',label:'Description',required:true,value:'School fees'}, {name:'amount',label:'Amount (KES)',type:'number',required:true,min:1},
    {name:'due_date',label:'Due date',type:'date'},
  ], async values => api('/finance/invoices', {method:'POST',body:values}));
}
function openFeeForm() {
  openForm('Create fee structure', [
    {name:'name',label:'Fee name',required:true}, {name:'class_id',label:'Class (optional)',type:'select',options:[{value:'',label:'All eligible students'},...state.data.classes.map(c => ({value:c.id,label:c.name}))]},
    {name:'amount',label:'Amount (KES)',type:'number',required:true,min:1}, {name:'due_date',label:'Due date',type:'date'}, {name:'academic_year',label:'Academic year'},
  ], async values => api('/finance/fee-structures', {method:'POST',body:values}));
}
function openAdjustmentForm() {
  const f = state.data.finance;
  openForm('Adjustment or refund request', [
    {name:'invoice_id',label:'Invoice',type:'select',required:true,options:f.invoices.map(i => ({value:i.id,label:`${i.invoice_number} · ${i.student_name}`}))},
    {name:'kind',label:'Type',type:'select',value:'adjustment',options:[{value:'adjustment',label:'Ledger adjustment'},{value:'refund',label:'Refund request (not paid automatically)'}]},
    {name:'amount',label:'Amount (KES)',type:'number',required:true}, {name:'reason',label:'Reason',type:'textarea',required:true},
  ], async values => api('/finance/adjustments', {method:'POST',body:values}));
}
function openPayForm(invoice) {
  const key = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2));
  openForm(`Pay invoice ${invoice.invoice_number}`, [
    {name:'phone',label:'M-Pesa phone number',required:true,placeholder:'0712 345 678'},
    {name:'amount',label:'Amount (KES)',type:'number',required:true,min:1,value:invoice.available_for_payment},
  ], async values => api(`/finance/invoices/${invoice.id}/pay`, {method:'POST',body:{...values,idempotency_key:key}}));
}

function openAurascanForm() {
  const a = state.data.aurascan || {};
  openForm('AuraScan synchronization', [
    {name:'enabled',label:'Sync this school to its dedicated AuraScan instance',type:'checkbox',value:!!a.enabled,help:'Uses a separate database for this school only. Disabling stops future writes but preserves AuraScan history.'},
  ], async values => api('/aurascan', {method:'PUT',body:{enabled:values.enabled}}));
}
function openUserForm(existing = null, defaults = {}) {
  const d = state.data, edit = !!existing;
  const canManage = d.permissions.manage_users;
  const canGrant = !!d.permissions.can_grant_permissions;
  const current = existing || {full_name:'',email:'',role:defaults.role || 'student',position:'',active:true,class_id:defaults.class_id || '',permissions:[]};
  const privilegedRoles = new Set(['school_admin','principal','deputy_principal','deputy_welfare','deputy_academics_discipline','head_of_studies','head_of_subject','head_of_department','custom_admin','custom']);
  const canChangeRole = canGrant || !edit;
  const roles = canGrant ? Object.entries(ROLE_LABELS).map(([value,label]) => ({value,label})) : canManage && canChangeRole
    ? Object.entries(ROLE_LABELS).filter(([role]) => !privilegedRoles.has(role) && (role !== 'student' || defaults.role === 'student' || d.permissions.can_manage_class_admin)).map(([value,label]) => ({value,label}))
    : [{value:current.role || 'student',label:ROLE_LABELS[current.role] || 'Student'}];
  const canAllocateClass = !!d.permissions.can_manage_class_admin || (!edit && defaults.role === 'student' && !!d.permissions.can_enroll_students);
  const fields = [
    {name:'full_name',label:'Full name',required:true,value:current.full_name},
    ...(canGrant || !edit ? [{name:'email',label:'Email for password recovery',type:'email',value:current.email || ''}] : []),
    ...(!edit ? [{name:'username',label:'Username',required:true,value:''},{name:'password',label:'Temporary password',type:'password',required:true,help:'At least 8 characters'}] : []),
    {name:'role',label:'School position',type:'select',required:true,value:current.role,options:roles},
    {name:'position',label:'Display title',value:current.position || ROLE_LABELS[current.role] || ''},
    ...(canAllocateClass ? [{name:'class_id',label:'Class (required for students)',type:'select',value:current.class_id || '',options:[{value:'',label:'No class'},...d.classes.map(c => ({value:c.id,label:c.name}))]}] : []),
  ];
  if (canGrant) fields.push({name:'permissions',label:'Limited permissions (optional)',type:'multi',value:current.permissions || [],help:'Staff only; student and parent accounts cannot retain staff grants.',options:Object.entries({view_all:'View all classes',manage_users:'Manage people',manage_classes:'Manage classes',manage_timetable:'Manage timetables',manage_settings:'School settings',manage_finance:'Finance',manage_reports:'Reports',manage_grading:'Marks approval',manage_aurascan:'AuraScan sync'})});
  if (edit) fields.push({name:'active',label:'Active account',type:'checkbox',value:!!current.active});
  openForm(edit ? 'Edit person and position' : (current.role === 'student' ? 'Register student' : 'Add school person'), fields, async values => {
    const body = {...values,class_id:values.class_id || null,permissions:values.permissions || []};
    if (!canGrant || ['student','parent','guardian'].includes(body.role)) delete body.permissions;
    if (edit) await api(`/users/${existing.id}`, {method:'PUT',body:{...body,active:values.active}});
    else await api('/users', {method:'POST',body});
  });
}
function openClassForm(existing = null) {
  const c = existing || {};
  openForm(existing ? 'Edit class' : 'Create class', [
    {name:'name',label:'Class name',required:true,value:c.name || ''},
    {name:'class_teacher_id',label:'Class teacher',type:'select',value:c.class_teacher_id || '',options:[{value:'',label:'Not assigned'},...state.data.staff.filter(staffOnly).map(u => ({value:u.id,label:`${u.full_name} · ${u.role_label}`}))]},
    {name:'subject',label:'Main subject',value:c.subjects?.[0] || 'General'},
  ], async values => { if (existing) await api(`/classes/${existing.id}`,{method:'PUT',body:values}); else await api('/classes',{method:'POST',body:values}); });
}
function openAssignTeacherForm(cid) {
  openForm('Assign a teacher', [
    {name:'teacher_id',label:'Teacher',type:'select',required:true,options:state.data.staff.filter(staffOnly).map(u => ({value:u.id,label:`${u.full_name} · ${u.role_label}`}))},
    {name:'subject',label:'Subject',required:true,value:'General'},
    {name:'is_class_teacher',label:'Make this the class teacher',type:'checkbox'},
  ], async values => api(`/classes/${cid}/teachers`,{method:'POST',body:values}));
}
function openEnrollForm(cid) {
  if (!state.data.students.length) return toast('Create a student account first.','error');
  openForm('Enrol an existing student', [{name:'student_id',label:'Student',type:'select',required:true,options:state.data.students.map(s => ({value:s.id,label:`${s.full_name} · ${s.username}`}))}], async values => api(`/classes/${cid}/enroll`,{method:'POST',body:values}));
}
function entryRow(entry = {}) {
  return `<div class="entry-editor" data-entry><div class="entry-grid">
    <label class="field"><span>Class</span><select data-k="class_id">${classOptions(entry.class_id || '')}</select></label>
    <label class="field"><span>Teacher</span><select data-k="teacher_id">${staffOptions(entry.teacher_id || '')}</select></label>
    <label class="field"><span>Subject</span><input data-k="subject" value="${esc(entry.subject || 'General')}"></label>
    <label class="field"><span>Weekday</span><select data-k="weekday">${DAY.map((x,i) => `<option value="${i}" ${Number(entry.weekday ?? 0) === i ? 'selected' : ''}>${x}</option>`).join('')}</select></label>
    <label class="field"><span>Start</span><input data-k="start" type="time" value="${esc(entry.start || '08:00')}"></label>
    <label class="field"><span>End</span><input data-k="end" type="time" value="${esc(entry.end || '08:40')}"></label>
    <label class="field"><span>Room / online room</span><input data-k="room" value="${esc(entry.room || '')}"></label>
  </div><div class="entry-actions"><label class="check-field"><input type="checkbox" data-k="class_teacher" ${entry.class_teacher ? 'checked' : ''}> Class teacher</label><button type="button" class="btn small danger" data-remove-entry>Remove</button></div></div>`;
}
function openSubstitutionForm(timetable, entry) {
  openForm('Substitute timetable teacher', [
    {name:'new_teacher_id',label:'Replacement teacher',type:'select',required:true,options:state.data.staff.filter(u => !['student','parent','guardian'].includes(u.role)).map(u => ({value:u.id,label:`${u.full_name} · ${u.role_label}`}))},
    {name:'reason',label:'Reason',type:'textarea',required:true,value:'Teacher substitution'},
  ], async values => api(`/timetables/${timetable.id}/entries/${entry.id}/substitute`, {method:'POST',body:values}));
}
function openTimetableForm(existing = null) {
  const entries = existing?.entries?.length ? existing.entries : [{}];
  showModal(existing ? 'Edit timetable draft' : 'Create timetable', `<form id="timetable-form"><div class="modal-body"><label class="field"><span>Timetable name</span><input id="timetable-name" required value="${esc(existing?.name || 'School timetable')}"></label><div id="timetable-entries">${entries.map(entryRow).join('')}</div><button type="button" class="btn" id="add-timetable-entry">+ Add lesson</button><div class="form-error" id="timetable-error"></div><div class="form-actions"><button class="btn primary" type="submit">Save draft</button><button type="button" class="btn" data-close-modal>Cancel</button></div></div></form>`, true);
  const form = $('#timetable-form'), list = $('#timetable-entries');
  $('#add-timetable-entry').onclick = () => list.insertAdjacentHTML('beforeend',entryRow());
  list.addEventListener('click',e => { const b = e.target.closest('[data-remove-entry]'); if (b) b.closest('[data-entry]').remove(); });
  form.onsubmit = async e => {
    e.preventDefault(); const error = $('#timetable-error'); error.textContent = '';
    try {
      const items = $$('[data-entry]',form).map(row => { const get = k => row.querySelector(`[data-k="${k}"]`); return {class_id:get('class_id').value,teacher_id:get('teacher_id').value,subject:get('subject').value,weekday:get('weekday').value,start:get('start').value,end:get('end').value,room:get('room').value,class_teacher:get('class_teacher').checked}; });
      const body = {name:$('#timetable-name').value,entries:items};
      const result = existing ? await api(`/timetables/${existing.id}`,{method:'PUT',body}) : await api('/timetables',{method:'POST',body});
      closeModal(); toast(result.conflicts?.length ? `Draft saved with ${result.conflicts.length} conflict warning(s); publishing is blocked until resolved.` : 'Timetable draft saved', result.conflicts?.length ? 'error' : 'success'); await load();
    } catch (err) { error.textContent = err.message; }
  };
}
function openAssignmentForm() {
  openForm('Create assignment',[
    {name:'class_id',label:'Class',type:'select',required:true,options:state.data.classes.map(c => ({value:c.id,label:c.name}))},
    {name:'subject',label:'Subject',required:true,value:'General'},
    {name:'title',label:'Title',required:true},
    {name:'description',label:'Instructions',type:'textarea'},
    {name:'due_date',label:'Due date',type:'date'},
    {name:'max_points',label:'Maximum points',type:'number',value:100,min:0},
  ],async values => api('/assignments',{method:'POST',body:values}));
}
function openSubmissionForm(assignment) {
  openForm('Submit your work',[
    {name:'content',label:'Written answer or project description',type:'textarea'},
    {name:'file',label:'Attach a project file (optional, 8 MB max)',type:'file',help:'PDF, document, image, audio, video or zip'},
  ],async values => api('/submissions',{method:'POST',body:{assignment_id:assignment.id,...values}}));
}
function openGradeForm(submission) {
  openForm('Mark and return result',[
    {name:'grade',label:`Score (maximum ${submission.max_points})`,type:'number',required:true,min:0,max:submission.max_points,value:submission.grade ?? ''},
    {name:'feedback',label:'Feedback for the student',type:'textarea',value:submission.feedback || ''},
  ],async values => api(`/submissions/${submission.id}`,{method:'PUT',body:values}));
}
function openAnnouncementForm() {
  openForm('Publish announcement',[
    {name:'title',label:'Title',required:true},
    {name:'body',label:'Message',type:'textarea',required:true},
    {name:'audience',label:'Who should see it?',type:'select',value:'all',options:[{value:'all',label:'Whole school'},{value:'teachers',label:'Teachers and staff only'},{value:'students',label:'Students only'},{value:'class',label:'One class'}]},
    {name:'class_id',label:'Class (for class notices)',type:'select',options:[{value:'',label:'No class'},...state.data.classes.map(c => ({value:c.id,label:c.name}))]},
  ],async values => api('/announcements',{method:'POST',body:values}));
}
function openAssemblyForm() {
  openForm('Create assembly',[
    {name:'title',label:'Title',required:true},
    {name:'body',label:'Details',type:'textarea'},
    {name:'starts_at',label:'Date and time',placeholder:'2026-12-19 10:00'},
    {name:'audience',label:'Who is invited?',type:'select',value:'all',options:[{value:'all',label:'All students and teachers'},{value:'students',label:'All students'},{value:'teachers',label:'Teachers and staff'},{value:'class',label:'One class'}]},
    {name:'class_id',label:'Class (for class assembly)',type:'select',options:[{value:'',label:'No class'},...state.data.classes.map(c => ({value:c.id,label:c.name}))]},
  ],async values => api('/assemblies',{method:'POST',body:values}));
}
function openGroupForm() {
  const staff = state.data.staff.filter(u => staffOnly(u) && u.id !== state.data.me.id);
  openForm('Create teacher group',[
    {name:'name',label:'Group name',required:true},
    {name:'purpose',label:'Purpose',type:'textarea'},
    {name:'member_ids',label:'Add staff members',type:'multi',options:staff.map(u => ({value:u.id,label:`${u.full_name} · ${u.role_label}`}))},
  ],async values => api('/groups',{method:'POST',body:values}));
}
function openRequestForm() {
  const me = state.data.me;
  const recipients = me.role === 'student' ? state.data.staff.filter(staffOnly) : [...state.data.staff.filter(u => staffOnly(u) && u.id !== me.id),...state.data.students.filter(u => u.id !== me.id)];
  openForm('Request a meeting or call',[
    {name:'recipient_id',label:'Who do you want to contact?',type:'select',required:true,options:recipients.map(u => ({value:u.id,label:`${u.full_name} · ${u.role_label}`}))},
    {name:'mode',label:'Meeting type',type:'select',value:'physical',options:[{value:'physical',label:'Physical talk'},{value:'online',label:'Online / digital talk'}]},
    {name:'reason',label:'Reason',type:'textarea',placeholder:'What would you like to discuss?'},
  ],async values => api('/requests',{method:'POST',body:values}));
}
function openAssemblyAttendanceForm(aid) {
  openForm('Mark assembly attendance',[
    {name:'uid',label:'Person',type:'select',required:true,options:allPeopleOptions()},
    {name:'status',label:'Status',type:'select',value:'present',options:[{value:'present',label:'Present'},{value:'absent',label:'Absent'},{value:'joined',label:'Joined online'}]},
  ],async values => api(`/assemblies/${aid}/attendance/${values.uid}`,{method:'PUT',body:{status:values.status}}));
}

async function downloadFile(id) {
  const response = await fetch(fileUrl(id),{headers:{Authorization:`Bearer ${state.token}`,'X-Auth-Token':state.token}});
  if (!response.ok) { const d = await response.json().catch(() => null); throw new Error(d?.detail || 'Could not download file'); }
  const blob = await response.blob(), url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url; a.download = 'submission'; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url),1000);
}

async function handleAction(action, data) {
  const d = state.data;
  if (action === 'logout') return logout();
  if (action === 'bridge-learning') {
    // Single sign-on into ELIMUVEX Learning: mint a 2-minute single-use grant
    // and hand the browser over; falls back to a plain visit when unavailable.
    try {
      const g = await api('/identity/bridge-grant', { method: 'POST', body: {} });
      location.href = '/learnlive/?bridge=' + encodeURIComponent(g.grant);
    } catch (e) { location.href = '/learnlive/'; }
    return;
  }
  if (action === 'link-status-learning') {
    try {
      const s = await api('/identity/link-status');
      showModal('ELIMUVEX Learning link', s.linked
          ? `<div class="modal-body"><p class="muted">Connected to learning account <b>${esc(s.ll_email || s.ll_user_id)}</b> since ${esc(s.linked_at || '')}.</p><div class="form-actions"><button class="btn" data-action="unlink-learning">Unlink</button><button class="btn primary" data-close-modal>Done</button></div></div>`
          : `<div class="modal-body"><p class="muted">Not connected yet. In ELIMUVEX Learning open <b>Profile → ELIMUVEX Campus link → Get pairing code</b>, then enter the 8-character code here within 5 minutes. Both accounts must be signed in — linking never happens from an email alone.</p><div class="field"><label>Pairing code</label><input id="pair-code" maxlength="8" placeholder="e.g. K7QM2XPD" autocomplete="off" style="text-transform:uppercase;letter-spacing:0.2em;font-weight:700"></div><div class="form-actions"><button class="btn primary" data-action="pair-learning">Link accounts</button><button class="btn" data-close-modal>Cancel</button></div></div>`);
    } catch (e) { toast(e.message, 'error'); }
    return;
  }
  if (action === 'pair-learning') {
    const input = document.getElementById('pair-code');
    const code = String(input?.value || '').trim().toUpperCase();
    if (!/^[A-Z2-9]{8}$/.test(code)) { toast('Enter the 8-character code shown in ELIMUVEX Learning', 'error'); return; }
    const r = await api('/identity/pair-with-learning', { method: 'POST', body: { code } });
    if (r.linked) { toast(`Accounts linked — ${r.ll_email || 'Learning account'} connected`); closeModal(); }
    return;
  }
  if (action === 'unlink-learning') {
    if (confirm('Disconnect this school account from ELIMUVEX Learning?')) {
      await api('/identity/unlink', { method: 'POST', body: {} });
      toast('ELIMUVEX Learning account unlinked');
      closeModal();
    }
    return;
  }
  if (action === 'edit-aurascan') return openAurascanForm();
  if (action === 'link-parent') return openParentLinkForm();
  if (action === 'unlink-parent') { if (confirm('Remove this parent link? Existing records will no longer be visible to that parent.')) { await api(`/parents/${data.parent}/links/${data.student}`, {method:'DELETE'}); await load(); } return; }
  if (action === 'edit-settings') return openSettingsForm();
  if (action === 'new-term') return openTermForm();
  if (action === 'new-subject') return openSubjectForm();
  if (action === 'new-exam') return openExamForm();
  if (action === 'enter-marks') { const exam = d.exams.find(x => x.id === Number(data.id)); if (exam) openMarkForm(exam); return; }
  if (action === 'publish-exam') { await api(`/exams/${data.id}/publish`, {method:'POST',body:{}}); await load(); return; }
  if (action === 'approve-result') { await api(`/exams/${data.exam}/results/${data.student}/approve`, {method:'POST',body:{}}); await load(); return; }
  if (action === 'new-report-card') return openReportCardForm();
  if (action === 'view-report-card') return viewReportCard(Number(data.id));
  if (action === 'publish-report-card') { await api(`/report-cards/${data.id}/publish`, {method:'POST',body:{}}); await load(); return; }
  if (action === 'mpesa-settings') return openMpesaForm();
  if (action === 'new-invoice') return openInvoiceForm();
  if (action === 'new-fee') return openFeeForm();
  if (action === 'new-adjustment') return openAdjustmentForm();
  if (action === 'pay-invoice') { const invoice = d.finance.invoices.find(x => x.id === Number(data.id)); if (invoice) openPayForm(invoice); return; }
  if (action === 'unpublish-timetable') { if (confirm('Unpublish this timetable? It will remain in history.')) { await api(`/timetables/${data.id}/unpublish`, {method:'POST',body:{}}); await load(); } return; }
  if (action === 'substitute-teacher') { const t = d.timetables.find(x => x.id === Number(data.timetable)) || d.timetable; const entry = t?.entries.find(x => x.id === Number(data.entry)); if (t && entry) openSubstitutionForm(t, entry); return; }
  if (action === 'new-user') return openUserForm();
  if (action === 'new-admission') return openAdmissionForm();
  if (action === 'admission-status') {
    const next = data.status;
    if (!confirm(`Move this applicant to “${next}”?`)) return;
    await api(`/admissions/${Number(data.id)}`, { method: 'PATCH', body: { status: next } });
    toast(`Applicant moved to ${next}`);
    await load();
    return;
  }
  if (action === 'new-lesson') return openLessonForm();
  if (action === 'lesson-status') {
    await api(`/lesson-plans/${Number(data.id)}`, { method: 'PATCH', body: { status: data.status } });
    toast(`Lesson plan → ${data.status}`);
    await load();
    return;
  }
  if (action === 'edit-user') { const u = [...d.staff,...d.students].find(x => x.id === Number(data.id)); if (u) openUserForm(u); return; }
  if (action === 'new-student') return openUserForm(null,{role:'student'});
  if (action === 'new-class') return openClassForm();
  if (action === 'edit-class') { const c = d.classes.find(x => x.id === Number(data.id)); if (c) openClassForm(c); return; }
  if (action === 'assign-teacher') return openAssignTeacherForm(Number(data.id));
  if (action === 'enroll-student') return openEnrollForm(Number(data.id));
  if (action === 'new-timetable') return openTimetableForm();
  if (action === 'edit-timetable') { const t = d.timetables.find(x => x.id === Number(data.id)); if (t) openTimetableForm(t); return; }
  if (action === 'publish-timetable') { if (confirm('Publish this timetable and update teacher allocations?')) { await api(`/timetables/${data.id}/publish`,{method:'POST',body:{}}); toast('Timetable published','success'); await load(); } return; }
  if (action === 'delete-timetable') { if (confirm('Delete this draft timetable?')) { await api(`/timetables/${data.id}`,{method:'DELETE'}); await load(); } return; }
  if (action === 'new-assignment') return openAssignmentForm();
  if (action === 'open-assignment') { state.selectedAssignment = Number(data.id); state.page = 'assignment-detail'; renderPage(); return; }
  if (action === 'back-assignments') { state.page = 'assignments'; renderPage(); return; }
  if (action === 'submit-work') { const a = d.assignments.find(x => x.id === Number(data.id)); if (a) openSubmissionForm(a); return; }
  if (action === 'grade-submission') { const s = d.submissions.find(x => x.id === Number(data.id)); if (s) openGradeForm(s); return; }
  if (action === 'download-file') return downloadFile(Number(data.id));
  if (action === 'approve-attachment') {
    await api(`/submissions/${Number(data.id)}/attachment/review`, {method:'POST', body:{decision:'approve'}});
    toast('File approved. The student and teachers have been notified.', 'success'); await load(); return;
  }
  if (action === 'reject-attachment') {
    openForm('Reject attached file', [
      {name:'reason', label:'Reason for rejecting this file (the student sees it)', type:'textarea', required:true},
    ], async values => {
      await api(`/submissions/${Number(data.id)}/attachment/review`, {method:'POST', body:{decision:'reject', reason:values.reason}});
      return {message:'File rejected. The student has been notified.'};
    });
    return;
  }
  if (action === 'new-announcement') return openAnnouncementForm();
  if (action === 'delete-announcement') { if (confirm('Delete this announcement?')) { await api(`/announcements/${data.id}`,{method:'DELETE'}); await load(); } return; }
  if (action === 'new-assembly') return openAssemblyForm();
  if (action === 'join-assembly') { await api(`/assemblies/${data.id}/join`,{method:'POST',body:{}}); toast('You joined the assembly','success'); await load(); return; }
  if (action === 'assembly-attendance') return openAssemblyAttendanceForm(Number(data.id));
  if (action === 'new-group') return openGroupForm();
  if (action === 'open-group') { state.selectedGroup = Number(data.id); state.page = 'group-detail'; renderPage(); return; }
  if (action === 'back-groups') { state.page = 'groups'; renderPage(); return; }
  if (action === 'send-group-message') { const box = $('#group-message'); if (!box?.value.trim()) return toast('Write a message first.','error'); await api(`/groups/${data.id}/messages`,{method:'POST',body:{body:box.value}}); await load(); return; }
  if (action === 'new-request') return openRequestForm();
  if (action === 'respond-request') { await api(`/requests/${data.id}/respond`,{method:'POST',body:{status:data.status}}); toast(`Request ${data.status}`,'success'); await load(); return; }
  if (action === 'mark-attendance') {
    const body = {class_id:Number(data.class),student_id:Number(data.student),day:data.day,status:data.status};
    const existing = (state.data.attendance || []).find(a => Number(a.class_id) === body.class_id && Number(a.student_id) === body.student_id && a.day === body.day);
    if (existing && existing.updated_at) body.expected_updated_at = existing.updated_at;
    const offline = { key: `att:${body.class_id}:${body.student_id}:${body.day}`, meta: { label: `Attendance · ${body.day}` } };
    const r = await api('/attendance', { method: 'POST', body, offline });
    if (r.__queued) {
      // Optimistic local view until the queue flushes.
      if (existing) existing.status = body.status;
      else state.data.attendance.push({ ...body, status: body.status, updated_at: '', student_name: '' });
      renderPage();
    } else { await load(); }
    return;
  }
  if (action === 'queue-status') return openQueueModal();
  if (action === 'queue-flush') { closeModal(); await syncOfflineQueue(); return; }
  if (action === 'queue-retry') { offlineQ.retryFailed(data.key); updateQueueChip(); closeModal(); await syncOfflineQueue(); return; }
  if (action === 'queue-discard') { offlineQ.discard(data.key); offlineQ.discardFailed(data.key); updateQueueChip(); closeModal(); openQueueModal(); return; }
  if (action === 'read-notification') { await api('/notifications/read',{method:'POST',body:{ids:[Number(data.id)]}}); await load(); return; }
  if (action === 'read-all-notifications') { await api('/notifications/read',{method:'POST',body:{ids:d.notifications.filter(n => !n.read_at).map(n => n.id)}}); await load(); return; }
}

document.addEventListener('click', async e => {
  if (e.target.closest('[data-close-modal]')) { closeModal(); return; }
  const nav = e.target.closest('[data-page]');
  if (nav) { navigate(nav.dataset.page); return; }
  const button = e.target.closest('[data-action]');
  if (!button) return;
  e.preventDefault();
  try { await handleAction(button.dataset.action,button.dataset); } catch (err) { toast(err.message,'error'); }
});
document.addEventListener('change', e => {
  if (e.target.matches('[data-attendance-filter="class"]')) { state.attendanceClass = e.target.value; renderPage(); }
  if (e.target.matches('[data-attendance-filter="day"]')) { state.attendanceDay = e.target.value || today(); renderPage(); }
});
window.addEventListener('hashchange', () => { if (state.data) { state.page = location.hash.slice(1) || 'dashboard'; renderPage(); } });

/* Online rooms use authenticated WebRTC signaling between the two accepted participants.
   Camera frames go directly browser-to-browser; the server only relays connection hints. */
const meetingRuntime = {pc:null,socket:null,stream:null,pendingIce:[],room:'',meeting:null,iceServers:[]};
function meetingStatus(text) { const el = $('#meeting-status'); if (el) el.textContent = text; }
function sendSignal(type, data) {
  const socket = meetingRuntime.socket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({type,data}));
}
function ensurePeer() {
  if (meetingRuntime.pc) return meetingRuntime.pc;
  if (!window.RTCPeerConnection) throw new Error('This browser does not support WebRTC.');
  const pc = new RTCPeerConnection({iceServers:meetingRuntime.iceServers || []});
  meetingRuntime.pc = pc;
  if (meetingRuntime.stream) meetingRuntime.stream.getTracks().forEach(track => pc.addTrack(track,meetingRuntime.stream));
  pc.ontrack = event => { const video = $('#meeting-remote-video'); if (video) video.srcObject = event.streams[0] || new MediaStream([event.track]); };
  pc.onicecandidate = event => { if (event.candidate) sendSignal('ice',event.candidate.toJSON()); };
  return pc;
}
async function flushIce() {
  const pc = meetingRuntime.pc;
  if (!pc?.remoteDescription) return;
  const pending = meetingRuntime.pendingIce.splice(0);
  for (const candidate of pending) { try { await pc.addIceCandidate(candidate); } catch {} }
}
async function makeOffer() {
  const pc = ensurePeer();
  if (pc.signalingState !== 'stable') return;
  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  sendSignal('offer',pc.localDescription);
}
async function maybeOffer(userId) {
  // Exactly one side initiates, avoiding offer glare when both cameras open together.
  if (Number(state.data?.me?.id) < Number(userId)) await makeOffer();
}
async function connectMeeting(meeting, room, stream) {
  meetingRuntime.room = room; meetingRuntime.meeting = meeting; meetingRuntime.stream = stream; meetingRuntime.iceServers = meeting.ice_servers || [];
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/api/school-hub/ws/meeting/${encodeURIComponent(room)}?token=${encodeURIComponent(state.token)}`);
  meetingRuntime.socket = socket;
  socket.onopen = () => { meetingStatus('Connected to the secure meeting signaling service. Waiting for the other participant…'); sendSignal('ready',true); };
  socket.onerror = () => meetingStatus('The meeting connection could not be opened.');
  socket.onclose = () => meetingStatus('Meeting connection closed. You can reopen this link to reconnect.');
  socket.onmessage = async event => {
    try {
      const msg = JSON.parse(event.data), pc = meetingRuntime.pc;
      if (msg.type === 'joined') { for (const peer of msg.peers || []) await maybeOffer(peer.id); return; }
      if (msg.type === 'peer-joined' || msg.type === 'peer-ready') { await maybeOffer(msg.user_id); meetingStatus(`${msg.name || 'The other participant'} is ready.`); return; }
      if (msg.type === 'peer-left') { const video = $('#meeting-remote-video'); if (video) video.srcObject = null; meetingStatus('The other participant left the room.'); return; }
      if (msg.type === 'offer') {
        const peer = ensurePeer(); await peer.setRemoteDescription(msg.data); await flushIce();
        const answer = await peer.createAnswer(); await peer.setLocalDescription(answer); sendSignal('answer',peer.localDescription); return;
      }
      if (msg.type === 'answer' && pc) { await pc.setRemoteDescription(msg.data); await flushIce(); meetingStatus('Secure peer connection established.'); return; }
      if (msg.type === 'ice') {
        if (pc && pc.remoteDescription) { try { await pc.addIceCandidate(msg.data); } catch {} }
        else meetingRuntime.pendingIce.push(msg.data);
      }
    } catch (err) { meetingStatus(err.message || 'A meeting connection message could not be processed.'); }
  };
}
function toggleMeetingTrack(kind) {
  const stream = meetingRuntime.stream; if (!stream) return meetingStatus('Enable your camera and microphone first.');
  const track = kind === 'audio' ? stream.getAudioTracks()[0] : stream.getVideoTracks()[0];
  if (!track) return meetingStatus(`No ${kind === 'audio' ? 'microphone' : 'camera'} track is available.`);
  track.enabled = !track.enabled; meetingStatus(`${kind === 'audio' ? 'Microphone' : 'Camera'} ${track.enabled ? 'on' : 'off'}.`);
}
function closeMeeting() {
  try { meetingRuntime.socket?.close(); } catch {}
  try { meetingRuntime.pc?.close(); } catch {}
  meetingRuntime.stream?.getTracks().forEach(track => track.stop());
  meetingRuntime.socket = null; meetingRuntime.pc = null; meetingRuntime.stream = null; meetingRuntime.pendingIce = [];
}
async function reconnectMeeting() {
  const meeting = meetingRuntime.meeting, room = meetingRuntime.room; if (!meeting || !room) return;
  closeMeeting(); meetingStatus('Reconnecting…');
  try { const stream = await navigator.mediaDevices.getUserMedia({video:true,audio:true}); await connectMeeting(meeting,room,stream); }
  catch (err) { meetingStatus(err.message || 'Reconnection failed. Check camera permission and your network.'); }
}

async function renderOnline() {
  const room = new URLSearchParams(location.search).get('room') || '';
  if (!state.token) return renderAuth('Sign in to join this online meeting.');
  if (!room) { app.innerHTML = `<div class="meeting-room"><div class="notice error">This meeting link is incomplete.</div><a href="/school-hub">Back to School Hub</a></div>`; return; }
  try {
    const [meeting, meResult] = await Promise.all([api(`/meeting/${encodeURIComponent(room)}`),api('/me')]);
    state.data = {...(state.data || {}),me:meResult.user};
    app.innerHTML = `<div class="meeting-room">${pageHead('Online meeting room',`${meeting.sender_name} ↔ ${meeting.recipient_name}`)}<div class="notice ${meeting.status === 'accepted' ? 'success' : 'error'}">${esc(meeting.status === 'accepted' ? 'The meeting was accepted. Enable your camera to join.' : 'This meeting is not active.')}</div><div class="meeting-grid"><div class="meeting-card"><h2>Your camera</h2><video id="meeting-local-video" class="meeting-video" autoplay muted playsinline></video><button class="btn primary" id="start-meeting-camera" style="margin-top:12px">Enable camera & microphone</button><div class="form-actions"><button class="btn small" id="toggle-meeting-mic">Mute / unmute</button><button class="btn small" id="toggle-meeting-camera">Camera on / off</button><button class="btn small" id="reconnect-meeting">Reconnect</button><button class="btn small danger" id="end-meeting">End meeting</button></div></div><div class="meeting-card"><h2>Other participant</h2><video id="meeting-remote-video" class="meeting-video" autoplay playsinline></video><div id="meeting-status" class="muted small" style="margin-top:12px">Camera and microphone are off until you enable them.</div></div></div><section class="meeting-card" style="margin-top:16px"><h2>Meeting details</h2><p><b>Reason:</b> ${esc(meeting.reason || 'No reason provided')}</p><p><b>Mode:</b> ${esc(meeting.mode)} · <b>Status:</b> ${esc(meeting.status)}</p><p class="muted small">For calls across the public internet, the deployment also needs a TURN server. No phone call is placed by this feature.</p><a class="btn" href="/school-hub">Back to School Hub</a></section></div>`;
    $('#start-meeting-camera').onclick = async () => {
      const button = $('#start-meeting-camera'); button.disabled = true;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({video:true,audio:true});
        meetingRuntime.stream = stream; $('#meeting-local-video').srcObject = stream;
        await connectMeeting(meeting,room,stream);
      } catch (err) { button.disabled = false; meetingStatus(err.message || 'Camera or microphone permission was not granted.'); }
    };
    $('#toggle-meeting-mic').onclick = () => toggleMeetingTrack('audio');
    $('#toggle-meeting-camera').onclick = () => toggleMeetingTrack('video');
    $('#reconnect-meeting').onclick = reconnectMeeting;
    $('#end-meeting').onclick = () => { closeMeeting(); meetingStatus('Meeting ended. Camera and microphone are off.'); };
    const hasTurn = (meeting.ice_servers || []).some(server => JSON.stringify(server.urls).includes('turn'));
    if (!hasTurn) meetingStatus('No TURN server is configured. Calls may fail across restrictive networks; contact the school administrator.');
    window.addEventListener('beforeunload',() => closeMeeting(),{once:true});
  } catch (err) { app.innerHTML = `<div class="meeting-room"><div class="notice error">${esc(err.message)}</div><a href="/school-hub">Back to School Hub</a></div>`; }
}

async function init() {
  if (location.pathname.includes('/online')) return renderOnline();
  if (state.token) await load(); else renderAuth();
}
init();
