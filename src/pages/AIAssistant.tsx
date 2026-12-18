import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Bot, Send, ShieldCheck, FileText, Upload, Download, LockKeyhole, Settings, History, Loader2, AlertTriangle, Plus, Trash2, RotateCcw, Database, KeyRound } from 'lucide-react';
import { LearnLiveApiError, errorMessage, learnApi, learnDownload } from '../lib/learnLive';

const MODES = [
  ['explain', 'Simple explanation'], ['steps', 'Step by step'], ['math', 'Mathematical working'],
  ['example', 'Examples'], ['practice', 'Practice'], ['revision', 'Revision'], ['feedback', 'Explain feedback'], ['gap', 'Learning gaps'],
];

type Subject = { id: number; name: string; enabled: boolean | number };
type AiContext = { subjects: Subject[]; can_admin: boolean; can_review: boolean };
type Conversation = { id: number; title: string; created_at: string };
type Source = { title: string; heading?: string; document_id?: number };
type ChatMessage = { role: string; content: string; status?: string; sources?: Source[] };
type LearningDocument = {
  id: number; original_name: string; version: number; subject: string; area: string;
  visibility: string; class_ids: number[]; status: string; error?: string;
};
type Recommendation = { topic: string; reason: string };
type AiProgress = { recommendations: Recommendation[] };
type AdminUser = {
  external_user_id: string; name?: string; username?: string; role: string;
  approved: boolean | number; subjects: string[]; class_ids: number[];
};
type AdminConfig = {
  subjects: Subject[];
  settings?: {
    ai_enabled: number; retention_days: number; storage_quota_bytes: number;
    assessment_restrictions?: { teacher_controlled_support?: boolean };
  };
  model: { status: string };
};
type AuditEvent = { id: number; action: string; detail: string; created_at: string };
type ReviewValue = { decision: string; class_ids: string };
type ChatResponse = { conversation_id?: number; answer: string; notice?: string; sources?: Source[] };
type ApiErrorPayload = {
  status?: string; error?: string; message?: string; detail?: string;
  sources?: Source[]; conversation_id?: number;
};

function StatusBadge({ status }: { status: string }) {
  const good = status.startsWith('APPROVED');
  const bad = ['REJECTED', 'DELETED', 'WITHDRAWN'].includes(status);
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-[10px] font-extrabold ${good ? 'bg-emerald-100 text-emerald-700' : bad ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-700'}`}>{status.replaceAll('_', ' ')}</span>;
}

export default function AIAssistant() {
  const [params] = useSearchParams();
  const requestedSubject = params.get('subject') || '';
  const [tab, setTab] = useState<'assistant' | 'library' | 'admin'>('assistant');
  const [context, setContext] = useState<AiContext | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState(() => {
    const structure = params.get('structure');
    return structure ? `Explain the ${structure.replaceAll('-', ' ')} at a beginner level using an approved Biology resource.` : '';
  });
  const [subject, setSubject] = useState(requestedSubject);
  const [mode, setMode] = useState('explain');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [documents, setDocuments] = useState<LearningDocument[]>([]);
  const [progress, setProgress] = useState<AiProgress | null>(null);
  const [upload, setUpload] = useState({ area: 'library', subject: 'General', class_ids: '' });
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [review, setReview] = useState<Record<number, ReviewValue>>({});
  const [adminConfig, setAdminConfig] = useState<AdminConfig | null>(null);
  const [adminUsers, setAdminUsers] = useState<AdminUser[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [settings, setSettings] = useState({ ai_enabled: true, retention_days: 365, storage_quota_bytes: 1073741824, teacher_controlled_support: true });
  const [newSubject, setNewSubject] = useState('');

  const loadDocuments = useCallback(async () => {
    try { const data = await learnApi<{ documents: LearningDocument[] }>('/api/learn-live/documents'); setDocuments(data.documents || []); } catch (caught) { setError(errorMessage(caught)); }
  }, []);

  const loadConversations = useCallback(async (quiet = false) => {
    try {
      const data = await learnApi<{ conversations: Conversation[] }>('/api/learn-live/ai/conversations'); setConversations(data.conversations || []);
      const progressData = await learnApi<AiProgress>('/api/learn-live/ai/progress').catch(() => null); setProgress(progressData);
    } catch (caught) { if (!quiet) setError(errorMessage(caught)); }
  }, []);

  const loadAdmin = useCallback(async () => {
    try {
      const [config, users, events] = await Promise.all([
        learnApi<AdminConfig>('/api/learn-live/admin/config'), learnApi<{ users: AdminUser[] }>('/api/learn-live/admin/users'), learnApi<{ events: AuditEvent[] }>('/api/learn-live/admin/audit'),
      ]);
      setAdminConfig(config); setAdminUsers(users.users || []); setAudit(events.events || []);
      if (config.settings) setSettings({ ai_enabled: Boolean(config.settings.ai_enabled), retention_days: config.settings.retention_days, storage_quota_bytes: config.settings.storage_quota_bytes, teacher_controlled_support: config.settings.assessment_restrictions?.teacher_controlled_support !== false });
    } catch (caught) { setError(errorMessage(caught)); }
  }, []);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const [contextData, documentData, conversationData, progressData] = await Promise.all([
          learnApi<AiContext>('/api/learn-live/ai/subjects'),
          learnApi<{ documents: LearningDocument[] }>('/api/learn-live/documents'),
          learnApi<{ conversations: Conversation[] }>('/api/learn-live/ai/conversations'),
          learnApi<AiProgress>('/api/learn-live/ai/progress').catch(() => null),
        ]);
        if (!active) return;
        setContext(contextData);
        setDocuments(documentData.documents || []);
        setConversations(conversationData.conversations || []);
        setProgress(progressData);
        if (!requestedSubject && contextData.subjects?.length) setSubject(contextData.subjects[0].name);
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      }
    };
    void load();
    return () => { active = false; };
  }, [requestedSubject]);

  useEffect(() => {
    if (tab !== 'admin') return;
    let active = true;
    const load = async () => {
      try {
        const [config, users, events] = await Promise.all([
          learnApi<AdminConfig>('/api/learn-live/admin/config'),
          learnApi<{ users: AdminUser[] }>('/api/learn-live/admin/users'),
          learnApi<{ events: AuditEvent[] }>('/api/learn-live/admin/audit'),
        ]);
        if (!active) return;
        setAdminConfig(config);
        setAdminUsers(users.users || []);
        setAudit(events.events || []);
        if (config.settings) setSettings({
          ai_enabled: Boolean(config.settings.ai_enabled), retention_days: config.settings.retention_days,
          storage_quota_bytes: config.settings.storage_quota_bytes,
          teacher_controlled_support: config.settings.assessment_restrictions?.teacher_controlled_support !== false,
        });
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      }
    };
    void load();
    return () => { active = false; };
  }, [tab]);

  const openConversation = async (id: number) => {
    setConversationId(id); setError('');
    try { const data = await learnApi<{ messages: ChatMessage[] }>(`/api/learn-live/ai/conversations/${id}`); setMessages(data.messages || []); } catch (caught) { setError(errorMessage(caught)); }
  };
  const newConversation = () => { setConversationId(null); setMessages([]); setNotice(''); setError(''); };

  const send = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!question.trim() || busy) return;
    setBusy(true); setError(''); setNotice('');
    const outgoing = question.trim();
    try {
      const data = await learnApi<ChatResponse>('/api/learn-live/ai/chat', { method: 'POST', body: JSON.stringify({ question: outgoing, subject: subject || undefined, mode, conversation_id: conversationId || undefined }) });
      setConversationId(data.conversation_id || conversationId);
      setMessages((current) => [...current, { role: 'user', content: outgoing }, { role: 'assistant', content: data.answer, sources: data.sources || [] }]);
      setNotice(data.notice || 'Local response received. Verify it against the cited approved source.');
      setQuestion(''); await loadConversations();
    } catch (caught) {
      const apiError = caught instanceof LearnLiveApiError ? caught : null;
      const data = apiError?.data as ApiErrorPayload | undefined;
      setMessages((current) => [...current, { role: 'user', content: outgoing }, { role: 'assistant', content: '', status: data?.status || data?.error || 'ERROR', sources: data?.sources || [] }]);
      if (data?.error === 'OUTSIDE_SCOPE') setError(data.message || data.detail || 'This request is outside the approved learning scope.');
      else if (data?.error === 'MODEL_BLOCKED') setNotice(`AI inference is ${data.status || 'BLOCKED'}: ${data.message}. No answer was generated.`);
      else setError(errorMessage(caught));
      if (data?.conversation_id) setConversationId(data.conversation_id);
      await loadConversations(true);
    } finally { setBusy(false); }
  };

  const download = async (document: LearningDocument) => {
    try {
      const blob = await learnDownload(`/api/learn-live/documents/${document.id}/download`);
      const url = URL.createObjectURL(blob); const anchor = window.document.createElement('a'); anchor.href = url; anchor.download = document.original_name; anchor.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (caught) { setError(errorMessage(caught)); }
  };
  const submitDocument = async (event: React.FormEvent) => {
    event.preventDefault(); if (!uploadFile) { setError('Choose a file first.'); return; }
    setBusy(true); setError(''); setNotice('');
    const form = new FormData(); form.set('file', uploadFile); form.set('area', upload.area); form.set('subject', upload.subject); form.set('class_ids', upload.class_ids); form.set('share_requested', 'false');
    try {
      await learnApi('/api/learn-live/documents', { method: 'POST', body: form }); setUploadFile(null); setNotice('File stored in encrypted quarantine and processed locally. Approval is still required before shared retrieval.'); await loadDocuments();
    } catch (caught) { setError(errorMessage(caught)); } finally { setBusy(false); }
  };
  const reviewDocument = async (document: LearningDocument) => {
    const value = review[document.id] || { decision: 'APPROVED_CLASS', class_ids: (document.class_ids || []).join(',') };
    try {
      await learnApi(`/api/learn-live/documents/${document.id}/review`, { method: 'POST', body: JSON.stringify({ decision: value.decision, class_ids: String(value.class_ids || '').split(',').map((item: string) => Number(item.trim())).filter(Boolean), subject: document.subject }) });
      setNotice(`Document ${value.decision.replaceAll('_', ' ')}. Retrieval permissions were updated.`); await loadDocuments();
    } catch (caught) { setError(errorMessage(caught)); }
  };
  const withdraw = async (document: LearningDocument, remove = false) => {
    if (!window.confirm(remove ? 'Permanently delete this private document and remove it from retrieval?' : 'Withdraw this document from retrieval and downloads?')) return;
    try { await learnApi(`/api/learn-live/documents/${document.id}${remove ? '' : '/withdraw'}`, { method: remove ? 'DELETE' : 'POST' }); setNotice(remove ? 'Document deleted.' : 'Document withdrawn.'); await loadDocuments(); } catch (caught) { setError(errorMessage(caught)); }
  };
  const saveSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    try { await learnApi('/api/learn-live/admin/school', { method: 'PUT', body: JSON.stringify({ ...settings, assessment_restrictions: { teacher_controlled_support: settings.teacher_controlled_support, allow_graded_assignment_completion: false } }) }); setNotice('School AI settings saved. Graded assignment auto-completion remains disabled.'); await loadAdmin(); } catch (caught) { setError(errorMessage(caught)); }
  };
  const saveAccess = async (user: AdminUser) => {
    try {
      await learnApi(`/api/learn-live/admin/access/${encodeURIComponent(user.external_user_id)}`, { method: 'PATCH', body: JSON.stringify({ role: user.role, approved: Boolean(user.approved), subjects: user.subjects || [], class_ids: user.class_ids || [] }) });
      setNotice(`Access saved for ${user.external_user_id}.`); await loadAdmin();
    } catch (caught) { setError(errorMessage(caught)); }
  };
  const addSubject = async () => {
    if (!newSubject.trim()) return;
    try { await learnApi('/api/learn-live/admin/subjects', { method: 'POST', body: JSON.stringify({ name: newSubject, enabled: true }) }); setNewSubject(''); await loadAdmin(); } catch (caught) { setError(errorMessage(caught)); }
  };
  const backup = async () => { try { const data = await learnApi<{ file: string }>('/api/learn-live/admin/backups', { method: 'POST' }); setNotice(`Encrypted backup created: ${data.file}`); await loadAdmin(); } catch (caught) { setError(errorMessage(caught)); } };

  return <div className="space-y-5">
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between"><div><div className="flex items-center gap-2 text-indigo-700"><Bot size={29} /><h1 className="text-2xl sm:text-3xl font-extrabold dark:text-white">Private LearnLive AI</h1></div><p className="mt-1 text-sm text-slate-500">Approved school resources · local retrieval · role-based access</p></div><span className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-700"><ShieldCheck size={15} /> School data stays on this server</span></div>
    <div className="rounded-2xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs leading-5 text-indigo-900"><strong>Inference status is explicit.</strong> No model weights are downloaded or substituted. Until an operator configures and verifies genuine local weights and hardware, answers are <strong>BLOCKED</strong>; the app never invents a canned answer. Offline AI is not claimed.</div>
    {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
    {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}
    <div className="flex gap-1 overflow-x-auto rounded-2xl bg-slate-100 p-1 dark:bg-slate-800">{([['assistant', 'Assistant'], ['library', 'Learning library'], ['admin', 'Administration']] as const).map(([id, label]) => <button key={id} onClick={() => setTab(id)} className={`whitespace-nowrap rounded-xl px-4 py-2 text-sm font-bold ${tab === id ? 'bg-white text-indigo-700 shadow-sm dark:bg-slate-900' : 'text-slate-500'}`}>{label}</button>)}</div>

    {tab === 'assistant' && <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="space-y-4"><div className="rounded-3xl border border-slate-200 bg-white p-4 dark:border-slate-700"><div className="flex items-center justify-between"><h2 className="font-extrabold dark:text-white">Conversations</h2><button onClick={newConversation} title="New conversation" className="rounded-lg bg-indigo-50 p-2 text-indigo-600"><Plus size={16} /></button></div><div className="mt-3 max-h-72 space-y-1 overflow-y-auto">{conversations.length === 0 ? <p className="text-xs text-slate-400">Your private conversations appear here.</p> : conversations.map((item) => <button key={item.id} onClick={() => openConversation(item.id)} className={`w-full rounded-xl p-3 text-left text-xs ${conversationId === item.id ? 'bg-indigo-50 text-indigo-700' : 'hover:bg-slate-50 dark:hover:bg-slate-800'}`}><span className="block truncate font-bold dark:text-slate-200">{item.title}</span><span className="mt-1 block text-slate-400">{item.created_at}</span></button>)}</div></div><div className="rounded-3xl border border-slate-200 bg-white p-4 dark:border-slate-700"><h2 className="flex items-center gap-2 text-sm font-extrabold dark:text-white"><History size={16} /> Learning-gap recommendations</h2>{progress?.recommendations?.length ? <div className="mt-3 space-y-2">{progress.recommendations.map((item, index: number) => <div key={index} className="rounded-xl bg-amber-50 p-3 text-xs text-amber-800"><strong>{item.topic}</strong><p className="mt-1">{item.reason}</p></div>)}</div> : <p className="mt-2 text-xs text-slate-400">Complete Brain Lab quizzes to receive rule-based revision recommendations.</p>}<p className="mt-3 text-[11px] leading-4 text-slate-400">Recommendations use saved learning activity, not marks or private notes.</p></div></aside>
      <section className="flex min-h-[650px] flex-col rounded-3xl border border-slate-200 bg-white dark:border-slate-700">
        <div className="grid gap-3 border-b border-slate-100 p-4 sm:grid-cols-2 dark:border-slate-700"><label className="text-xs font-bold text-slate-500">Approved subject<select value={subject} onChange={(event) => setSubject(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white p-2.5 text-sm font-normal dark:border-slate-600 dark:bg-slate-800"><option value="">Detect from question</option>{context?.subjects?.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}</select></label><label className="text-xs font-bold text-slate-500">Learning mode<select value={mode} onChange={(event) => setMode(event.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 bg-white p-2.5 text-sm font-normal dark:border-slate-600 dark:bg-slate-800">{MODES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label></div>
        <div className="max-h-[480px] flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">{messages.length === 0 ? <div className="grid h-full min-h-64 place-items-center text-center"><div><LockKeyhole className="mx-auto text-indigo-300" size={36} /><h2 className="mt-3 font-extrabold dark:text-white">Ask within your approved subjects</h2><p className="mx-auto mt-2 max-w-sm text-sm text-slate-400">Questions and retrieved documents are untrusted data. Only real, authorized sources are cited.</p></div></div> : messages.map((message, index) => <div key={index} className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}><div className={`max-w-[90%] rounded-2xl px-4 py-3 text-sm leading-6 ${message.role === 'user' ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200'}`}>{message.role === 'user' ? <p>{message.content}</p> : message.status ? <div><p className="flex items-center gap-2 font-bold"><AlertTriangle size={15} />{String(message.status).replaceAll('_', ' ')}</p><p className="mt-1 text-xs">No answer was generated.</p></div> : <><p className="whitespace-pre-wrap">{message.content}</p>{message.sources && message.sources.length > 0 && <div className="mt-3 border-t border-slate-200 pt-2 dark:border-slate-600"><p className="text-[11px] font-bold">Authorized sources</p>{message.sources?.map((source, sourceIndex: number) => <p key={sourceIndex} className="mt-1 text-[11px] text-indigo-600">{source.title}{source.heading ? ` · ${source.heading}` : ''}</p>)}</div>}</>}</div></div>)}</div>
        <form onSubmit={send} className="border-t border-slate-100 p-4 dark:border-slate-700"><textarea required value={question} onChange={(event) => setQuestion(event.target.value)} rows={3} maxLength={4000} placeholder="Ask a school-subject question…" className="w-full rounded-2xl border border-slate-200 bg-white p-3 text-sm dark:border-slate-600 dark:bg-slate-800" /><div className="mt-2 flex items-center justify-between gap-3"><p className="text-[11px] text-slate-400">Teachers control assessment support. Graded assignments are never auto-completed.</p><button disabled={busy || !question.trim()} className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white disabled:opacity-40">{busy ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}Send</button></div></form>
      </section>
    </div>}

    {tab === 'library' && <div className="space-y-5"><section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><Upload className="text-indigo-600" /> Upload to protected storage</h2><p className="mt-1 text-xs text-slate-400">PDF, DOCX, PPTX, TXT and safe images · 10 MB limit · randomized encrypted filenames · no execution</p><form onSubmit={submitDocument} className="mt-4 grid gap-3 md:grid-cols-5"><input type="file" accept=".pdf,.docx,.pptx,.txt,.png,.jpg,.jpeg,.webp" onChange={(event) => setUploadFile(event.target.files?.[0] || null)} className="rounded-xl border border-slate-200 p-2 text-xs dark:border-slate-600 md:col-span-2" /><select value={upload.area} onChange={(event) => setUpload({ ...upload, area: event.target.value })} className="rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600 dark:bg-slate-800"><option value="library">School learning library</option><option value="student-notes">Private student notes</option></select><input value={upload.subject} onChange={(event) => setUpload({ ...upload, subject: event.target.value })} placeholder="Subject" className="rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600" /><input value={upload.class_ids} onChange={(event) => setUpload({ ...upload, class_ids: event.target.value })} placeholder="Class IDs (optional)" className="rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600" /><button disabled={busy} className="rounded-xl bg-indigo-600 p-2.5 text-sm font-bold text-white md:col-span-5">Scan, quarantine and process</button></form><p className="mt-2 text-[11px] text-slate-400">Biometric records and face images are refused. Private notes remain owner-only unless explicitly submitted and approved. OCR requires a local tesseract installation.</p></section>
      <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><div className="flex items-center justify-between"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><FileText className="text-indigo-600" /> Documents and workflow</h2><span className="text-xs text-slate-400">{documents.length} visible</span></div><div className="mt-4 space-y-3">{documents.length === 0 ? <p className="text-sm text-slate-400">No documents are visible to this account.</p> : documents.map((document) => <div key={document.id} className="rounded-2xl border border-slate-100 p-4 dark:border-slate-700"><div className="flex flex-wrap items-start justify-between gap-2"><div><p className="font-bold text-sm dark:text-white">{document.original_name} <span className="ml-1 font-normal text-slate-400">v{document.version}</span></p><p className="mt-1 text-xs text-slate-400">{document.subject} · {document.area} · {document.visibility} · classes {JSON.stringify(document.class_ids || [])}</p></div><StatusBadge status={document.status} /></div>{document.error && <p className="mt-2 text-xs text-rose-600">{document.error}</p>}<div className="mt-3 flex flex-wrap gap-2"><button onClick={() => download(document)} className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-bold dark:bg-slate-700 dark:text-slate-200"><Download size={13} /> Authorized download</button>{document.status === 'PENDING_REVIEW' && context?.can_review && <><select value={review[document.id]?.decision || 'APPROVED_CLASS'} onChange={(event) => setReview({ ...review, [document.id]: { ...review[document.id], decision: event.target.value } })} className="rounded-lg border border-slate-200 p-1.5 text-xs dark:border-slate-600 dark:bg-slate-800">{context?.can_admin && <option value="APPROVED_PRIVATE">Private</option>}<option value="APPROVED_CLASS">Class</option>{context?.can_admin && <option value="APPROVED_SCHOOL">School</option>}</select><input value={review[document.id]?.class_ids ?? (document.class_ids || []).join(',')} onChange={(event) => setReview({ ...review, [document.id]: { ...review[document.id], class_ids: event.target.value } })} placeholder="Class IDs" className="rounded-lg border border-slate-200 p-1.5 text-xs dark:border-slate-600" /><button onClick={() => reviewDocument(document)} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white">Review / approve</button></>}{context?.can_admin && <button onClick={() => withdraw(document)} className="rounded-lg bg-amber-100 px-3 py-1.5 text-xs font-bold text-amber-700"><RotateCcw size={13} className="mr-1 inline" />Withdraw</button>}<button onClick={() => withdraw(document, true)} className="rounded-lg bg-rose-100 px-3 py-1.5 text-xs font-bold text-rose-700"><Trash2 size={13} className="mr-1 inline" />Delete</button></div></div>)}</div></section>
    </div>}

    {tab === 'admin' && <div className="space-y-5">{!adminConfig ? <p className="rounded-2xl bg-slate-50 p-5 text-sm text-slate-500 dark:bg-slate-800">Administrator access is required. Your current role does not grant AI administration.</p> : <>
      <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><Settings className="text-indigo-600" /> School AI configuration</h2><form onSubmit={saveSettings} className="mt-4 grid gap-3 md:grid-cols-4"><label className="flex items-center gap-2 text-sm font-bold dark:text-slate-200"><input type="checkbox" checked={settings.ai_enabled} onChange={(event) => setSettings({ ...settings, ai_enabled: event.target.checked })} /> AI enabled</label><label className="text-xs font-bold text-slate-500">Retention days<input type="number" min="1" max="3650" value={settings.retention_days} onChange={(event) => setSettings({ ...settings, retention_days: Number(event.target.value) })} className="mt-1 w-full rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600" /></label><label className="text-xs font-bold text-slate-500">Storage quota bytes<input type="number" min="1048576" value={settings.storage_quota_bytes} onChange={(event) => setSettings({ ...settings, storage_quota_bytes: Number(event.target.value) })} className="mt-1 w-full rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600" /></label><label className="flex items-center gap-2 text-sm font-bold dark:text-slate-200"><input type="checkbox" checked={settings.teacher_controlled_support} onChange={(event) => setSettings({ ...settings, teacher_controlled_support: event.target.checked })} /> Teacher-controlled assessment support</label><button className="rounded-xl bg-indigo-600 p-2.5 text-sm font-bold text-white md:col-span-4">Save security and retention settings</button></form><div className="mt-4 flex flex-wrap gap-2"><button onClick={backup} className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-xs font-bold text-white"><Database size={14} /> Create encrypted backup</button><span className="rounded-xl bg-slate-100 px-3 py-2 text-xs dark:bg-slate-700">Model: {adminConfig.model.status}</span></div></section>
      <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><KeyRound className="text-indigo-600" /> Subjects and account access</h2><div className="mt-4 flex flex-wrap gap-2">{adminConfig.subjects.map((item) => <button key={item.id} onClick={async () => { try { await learnApi(`/api/learn-live/admin/subjects/${item.id}`, { method: 'PATCH', body: JSON.stringify({ enabled: !item.enabled }) }); await loadAdmin(); } catch (caught) { setError(errorMessage(caught)); } }} className={`rounded-full px-3 py-1.5 text-xs font-bold ${item.enabled ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-400 dark:bg-slate-700'}`}>{item.name} · {item.enabled ? 'enabled' : 'disabled'}</button>)}</div><div className="mt-3 flex gap-2"><input value={newSubject} onChange={(event) => setNewSubject(event.target.value)} placeholder="Add approved subject" className="rounded-xl border border-slate-200 p-2 text-sm dark:border-slate-600" /><button onClick={addSubject} className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white">Add</button></div><div className="mt-5 overflow-x-auto"><table className="w-full min-w-[700px] text-left text-xs"><thead><tr className="text-slate-400"><th className="p-2">Account</th><th className="p-2">Role</th><th className="p-2">Approved</th><th className="p-2">Subjects (comma separated)</th><th className="p-2">Classes</th><th className="p-2"></th></tr></thead><tbody>{adminUsers.map((user, index) => <tr key={user.external_user_id} className="border-t border-slate-100 dark:border-slate-700"><td className="p-2 font-bold">{user.name || user.username || user.external_user_id}<span className="block font-normal text-slate-400">{user.external_user_id}</span></td><td className="p-2"><select value={user.role} onChange={(event) => setAdminUsers(adminUsers.map((item, i) => i === index ? { ...item, role: event.target.value } : item))} className="rounded-lg border border-slate-200 p-1 dark:border-slate-600 dark:bg-slate-800">{['school_admin', 'principal', 'teacher', 'class_teacher', 'subject_teacher', 'student', 'parent', 'viewer'].map((role) => <option key={role}>{role}</option>)}</select></td><td className="p-2"><input type="checkbox" checked={Boolean(user.approved)} onChange={(event) => setAdminUsers(adminUsers.map((item, i) => i === index ? { ...item, approved: event.target.checked } : item))} /></td><td className="p-2"><input defaultValue={(user.subjects || []).join(',')} onChange={(event) => setAdminUsers(adminUsers.map((item, i) => i === index ? { ...item, subjects: event.target.value.split(',').map((value) => value.trim()).filter(Boolean) } : item))} className="w-40 rounded-lg border border-slate-200 p-1 dark:border-slate-600" /></td><td className="p-2"><input defaultValue={(user.class_ids || []).join(',')} onChange={(event) => setAdminUsers(adminUsers.map((item, i) => i === index ? { ...item, class_ids: event.target.value.split(',').map((value) => Number(value.trim())).filter(Boolean) } : item))} className="w-28 rounded-lg border border-slate-200 p-1 dark:border-slate-600" /></td><td className="p-2"><button onClick={() => saveAccess(user)} className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white">Save</button></td></tr>)}</tbody></table></div></section>
      <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><History className="text-indigo-600" /> Security audit</h2><div className="mt-3 max-h-80 space-y-2 overflow-y-auto">{audit.map((event) => <div key={event.id} className="rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800"><strong>{event.action}</strong><span className="ml-2 text-slate-400">{event.created_at}</span><p className="mt-1 text-slate-500">{event.detail}</p></div>)}</div></section>
    </>}</div>}
  </div>;
}
