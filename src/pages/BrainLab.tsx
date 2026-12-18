import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Brain, Check, ChevronRight, Eye, EyeOff, RotateCcw, Play, Pause, Save, Trophy, BookOpen, ClipboardCheck, Users, Loader2, Layers3 } from 'lucide-react';
import BrainViewer, { type BrainStructure } from '../components/BrainViewer';
import BrainSchematic from '../components/BrainSchematic';
import { errorMessage, learnApi, publicAsset } from '../lib/learnLive';

const LEVELS = ['beginner', 'intermediate', 'advanced'] as const;
const VIEWS = ['iso', 'front', 'back', 'left', 'right', 'top', 'bottom'];

type ProgressRow = { external_user_id: string; structure_id: string; activity_type: string; score: number; max_score: number };
type HistoryRow = { topic: string; observation: string; created_at: string };
type Achievement = { id: string; name: string; unlocked: boolean };
type Assignment = { id: number; title: string; structure_id: string; due_date: string };
type QuizResult = { correct: boolean; explanation: string };
type StructuresResponse = { structures: BrainStructure[] };
type ProgressResponse = { progress: ProgressRow[]; history: HistoryRow[] };
type AchievementsResponse = { achievements: Achievement[] };
type AssignmentsResponse = { assignments: Assignment[]; can_monitor: boolean };
type QuizResponse = { correct: boolean };

export default function BrainLab() {
  const [params] = useSearchParams();
  const [structures, setStructures] = useState<BrainStructure[]>([]);
  const [selectedId, setSelectedId] = useState(params.get('structure') || 'frontal-lobe');
  const [hiddenIds, setHiddenIds] = useState<Set<string>>(new Set());
  const [reducedDetail, setReducedDetail] = useState(false);
  const [view, setView] = useState('iso');
  const [resetToken, setResetToken] = useState(0);
  const [focusId, setFocusId] = useState('');
  const [viewerStatus, setViewerStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [viewerMessage, setViewerMessage] = useState('');
  const [level, setLevel] = useState<(typeof LEVELS)[number]>('beginner');
  const [tab, setTab] = useState<'explore' | 'lesson' | 'quiz' | 'progress' | 'teacher'>('explore');
  const [tourActive, setTourActive] = useState(false);
  const tourIndexRef = useRef(0);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [achievements, setAchievements] = useState<Achievement[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [monitoring, setMonitoring] = useState<ProgressRow[]>([]);
  const [canMonitor, setCanMonitor] = useState(false);
  const [answer, setAnswer] = useState<number | null>(null);
  const [quizResult, setQuizResult] = useState<QuizResult | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [assignmentForm, setAssignmentForm] = useState({ title: '', structure_id: 'frontal-lobe', class_ids: '' });

  const selected = useMemo(() => structures.find((item) => item.id === selectedId) || structures[0], [structures, selectedId]);
  const visibleMonitoring = canMonitor ? monitoring : [];

  const loadLearning = useCallback(async () => {
    try {
      const [p, a, assigns] = await Promise.all([
        learnApi<ProgressResponse>('/api/learn-live/brain/progress'), learnApi<AchievementsResponse>('/api/learn-live/brain/achievements'), learnApi<AssignmentsResponse>('/api/learn-live/brain/assignments'),
      ]);
      setHistory(p.history || []); setAchievements(a.achievements || []); setAssignments(assigns.assignments || []); setCanMonitor(Boolean(assigns.can_monitor));
    } catch (caught) { setError(errorMessage(caught)); }
  }, []);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const [content, progressData, achievementData, assignmentData] = await Promise.all([
          learnApi<StructuresResponse>('/api/learn-live/brain/structures'),
          learnApi<ProgressResponse>('/api/learn-live/brain/progress'),
          learnApi<AchievementsResponse>('/api/learn-live/brain/achievements'),
          learnApi<AssignmentsResponse>('/api/learn-live/brain/assignments'),
        ]);
        if (!active) return;
        setStructures(content.structures || []);
        setHistory(progressData.history || []);
        setAchievements(achievementData.achievements || []);
        setAssignments(assignmentData.assignments || []);
        setCanMonitor(Boolean(assignmentData.can_monitor));
        setError('');
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      }
    };
    void load();
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (!canMonitor) return;
    let active = true;
    learnApi<{ progress: ProgressRow[] }>('/api/learn-live/teacher/brain-progress')
      .then((data) => { if (active) setMonitoring(data.progress || []); })
      .catch(() => { if (active) setMonitoring([]); });
    return () => { active = false; };
  }, [tab, canMonitor]);

  const choose = useCallback((id: string, focus = false) => {
    setSelectedId(id); setAnswer(null); setQuizResult(null); setNotice('');
    if (focus) { setFocusId(id); setResetToken((value) => value + 1); }
  }, []);

  useEffect(() => {
    if (!tourActive || structures.length === 0) return;
    const timer = window.setInterval(() => {
      const next = (tourIndexRef.current + 1) % structures.length;
      tourIndexRef.current = next;
      choose(structures[next].id, true);
    }, 10000);
    return () => window.clearInterval(timer);
  }, [tourActive, structures, choose]);

  const startTour = () => {
    if (!structures.length) return;
    tourIndexRef.current = 0; setTourActive(true); choose(structures[0].id, true); setTab('explore');
  };
  const saveActivity = async (activityType: string) => {
    if (!selected) return;
    setError(''); setNotice('');
    try {
      await learnApi('/api/learn-live/brain/progress', { method: 'POST', body: JSON.stringify({ structure_id: selected.id, activity_type: activityType }) });
      setNotice(`${activityType === 'quiz' ? 'Quiz' : 'Learning activity'} saved to your private progress history.`);
      await loadLearning();
    } catch (caught) { setError(errorMessage(caught)); }
  };
  const submitQuiz = async () => {
    if (!selected || answer === null) return;
    setError(''); setNotice('');
    try {
      const data = await learnApi<QuizResponse>('/api/learn-live/brain/progress', { method: 'POST', body: JSON.stringify({ structure_id: selected.id, activity_type: 'quiz', answer_index: answer }) });
      setQuizResult({ correct: data.correct, explanation: selected.quiz[0].explanation });
      setNotice(data.correct ? 'Correct answer saved to your private progress history.' : 'Answer saved. Review the explanation and try a revision.');
      await loadLearning();
    } catch (caught) { setError(errorMessage(caught)); }
  };
  const toggleHidden = (id: string) => setHiddenIds((current) => {
    const next = new Set(current); if (next.has(id)) next.delete(id); else next.add(id); return next;
  });
  const createAssignment = async (event: React.FormEvent) => {
    event.preventDefault(); setError(''); setNotice('');
    try {
      await learnApi('/api/learn-live/teacher/brain-assignments', { method: 'POST', body: JSON.stringify({ ...assignmentForm, class_ids: assignmentForm.class_ids.split(',').map((value) => Number(value.trim())).filter(Boolean) }) });
      setAssignmentForm({ title: '', structure_id: 'frontal-lobe', class_ids: '' }); setNotice('Brain Lab assignment created.'); await loadLearning();
    } catch (caught) { setError(errorMessage(caught)); }
  };

  const viewer = structures.length === 0 ? <div className="grid h-full min-h-[340px] place-items-center text-sm text-slate-400"><Loader2 className="mr-2 animate-spin" /> Loading structures…</div> : viewerStatus === 'error' ? <div className="h-full min-h-[340px] rounded-2xl border border-amber-200 bg-amber-50 p-4"><BrainSchematic structures={structures} selectedId={selectedId} onSelect={(id) => choose(id)} /><p className="mt-2 text-xs text-amber-800">WebGL could not start: {viewerMessage}. The 2D lesson diagram remains available.</p></div> : <BrainViewer structures={structures} selectedId={selectedId} hiddenIds={hiddenIds} reducedDetail={reducedDetail} view={view} resetToken={resetToken} focusId={focusId} onSelect={(id) => choose(id)} onStatus={(status, message) => { setViewerStatus(status); setViewerMessage(message || ''); }} />;

  return <div className="space-y-5">
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div><div className="flex items-center gap-2 text-indigo-700"><Brain size={28} /><h1 className="text-2xl sm:text-3xl font-extrabold dark:text-white">3D Brain Learning Lab</h1></div><p className="mt-1 text-sm text-slate-500">Explore real segmented anatomy, then learn at your own pace.</p></div>
      <div className="flex flex-wrap gap-2"><button onClick={tourActive ? () => setTourActive(false) : startTour} className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-bold text-white hover:bg-indigo-700">{tourActive ? <Pause size={16} /> : <Play size={16} />}{tourActive ? 'Pause tour' : 'Guided tour'}</button><button onClick={() => setTab('lesson')} className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-bold text-slate-700 dark:text-slate-200"><BookOpen size={16} /> Lessons</button></div>
    </div>
    <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"><strong>Scientific review status:</strong> draft educational content pending review by a qualified anatomist or clinician. This is a learning aid, not a diagnostic tool.</div>
    {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
    {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

    <div className="flex gap-1 overflow-x-auto rounded-2xl bg-slate-100 p-1 dark:bg-slate-800">{([['explore', 'Explore'], ['lesson', 'Lessons'], ['quiz', 'Quiz'], ['progress', 'My progress'], ['teacher', 'Teacher tools']] as const).map(([id, label]) => <button key={id} onClick={() => setTab(id)} className={`whitespace-nowrap rounded-xl px-4 py-2 text-sm font-bold ${tab === id ? 'bg-white text-indigo-700 shadow-sm dark:bg-slate-900' : 'text-slate-500'}`}>{label}</button>)}</div>

    {tab === 'explore' && <div className="grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(300px,1fr)]">
      <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white dark:border-slate-700">
        <div className="relative h-[390px] sm:h-[480px]">{viewer}{viewerStatus === 'loading' && <div className="absolute inset-0 grid place-items-center bg-white/70"><Loader2 className="animate-spin text-indigo-600" /><span className="ml-2 text-sm text-slate-500">Loading 3D anatomy…</span></div>}</div>
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 p-3 dark:border-slate-700">
          {VIEWS.map((item) => <button key={item} onClick={() => setView(item)} className={`rounded-lg px-3 py-1.5 text-xs font-bold capitalize ${view === item ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>{item === 'iso' ? 'Isometric' : item}</button>)}
          <button onClick={() => { setView('iso'); setResetToken((value) => value + 1); }} className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300"><RotateCcw size={13} /> Reset</button>
          <button onClick={() => setReducedDetail((value) => !value)} className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300"><Layers3 size={13} /> {reducedDetail ? 'Full detail' : 'Reduced detail'}</button>
        </div>
        <p className="px-4 pb-3 text-xs text-slate-400">Drag to rotate · scroll/pinch to zoom · right-drag or two-finger drag to pan · tap a mesh to select</p>
      </section>
      <aside className="space-y-4">
        <div className="rounded-3xl border border-slate-200 bg-white p-4 dark:border-slate-700"><div className="flex items-center justify-between"><h2 className="font-extrabold dark:text-white">Structures</h2><button onClick={() => setHiddenIds(new Set())} className="text-xs font-bold text-indigo-600">Show all</button></div><div className="mt-3 grid max-h-[310px] gap-1 overflow-y-auto pr-1">{structures.map((structure) => <div key={structure.id} className={`flex items-center rounded-xl ${selectedId === structure.id ? 'bg-indigo-50 dark:bg-indigo-950' : ''}`}><button onClick={() => choose(structure.id, true)} className="min-w-0 flex-1 px-3 py-2 text-left text-sm font-semibold dark:text-slate-200">{structure.name}<span className="ml-2 text-[10px] font-normal text-slate-400">{structure.node_names?.length || 0} meshes</span></button><button title={hiddenIds.has(structure.id) ? 'Reveal structure' : 'Hide structure'} onClick={() => toggleHidden(structure.id)} className="p-2 text-slate-400 hover:text-indigo-600">{hiddenIds.has(structure.id) ? <EyeOff size={15} /> : <Eye size={15} />}</button></div>)}</div></div>
        <div className="rounded-3xl border border-slate-200 bg-white p-4 dark:border-slate-700"><h2 className="font-extrabold dark:text-white">2D lesson diagram</h2><p className="mt-1 text-xs text-slate-400">Use this accessible fallback on low-powered devices.</p><div className="mt-2"><BrainSchematic structures={structures} selectedId={selectedId} onSelect={(id) => choose(id)} /></div></div>
      </aside>
    </div>}

    {selected && <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-xs font-bold uppercase tracking-wider text-indigo-600">Selected structure</p><h2 className="mt-1 text-2xl font-extrabold dark:text-white">{selected.name}</h2><p className="mt-2 max-w-3xl text-sm text-slate-600 dark:text-slate-300">{selected.location}</p></div><div className="flex gap-2"><button onClick={() => toggleHidden(selected.id)} className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-bold dark:border-slate-600 dark:text-slate-200">{hiddenIds.has(selected.id) ? 'Reveal' : 'Hide'} in 3D</button><Link to={`/ai-assistant?subject=Biology&structure=${selected.id}`} className="rounded-xl bg-indigo-600 px-3 py-2 text-xs font-bold text-white">Ask about this</Link></div></div>
      <div className="mt-4 flex flex-wrap gap-2">{LEVELS.map((item) => <button key={item} onClick={() => setLevel(item)} className={`rounded-full px-3 py-1.5 text-xs font-bold capitalize ${level === item ? 'bg-indigo-100 text-indigo-700' : 'bg-slate-100 text-slate-500 dark:bg-slate-800'}`}>{item}</button>)}</div>
      <div className="mt-4 grid gap-4 md:grid-cols-2"><div className="rounded-2xl bg-slate-50 p-4 dark:bg-slate-800"><h3 className="font-bold text-sm dark:text-white">Functions</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-300">{selected.functions.map((item: string) => <li key={item}>{item}</li>)}</ul></div><div className="rounded-2xl bg-slate-50 p-4 dark:bg-slate-800"><h3 className="font-bold text-sm dark:text-white">Everyday example</h3><p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{selected.everyday_examples}</p></div></div>
      <div className="mt-4 rounded-2xl border border-indigo-100 bg-indigo-50 p-4 dark:border-indigo-900 dark:bg-indigo-950"><h3 className="font-bold text-sm capitalize text-indigo-900 dark:text-indigo-200">{level} explanation</h3><p className="mt-2 text-sm leading-6 text-indigo-900 dark:text-indigo-100">{selected[level]}</p></div>
      <div className="mt-4 flex flex-wrap gap-2"><button onClick={() => { setTab('lesson'); saveActivity('lesson'); }} className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white"><Save size={15} /> Save lesson progress</button><button onClick={() => saveActivity('revision')} className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-bold dark:border-slate-600 dark:text-slate-200">Mark revised</button><button onClick={() => { setTab('quiz'); setAnswer(null); setQuizResult(null); }} className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-sm font-bold text-white"><ClipboardCheck size={15} /> Take quiz</button></div>
    </section>}

    {tab === 'lesson' && selected && <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><div className="flex items-center gap-2"><BookOpen className="text-indigo-600" /><h2 className="text-xl font-extrabold dark:text-white">{selected.name} lesson</h2></div><div className="mt-4 grid gap-4 lg:grid-cols-2"><div><BrainSchematic structures={structures} selectedId={selected.id} onSelect={(id) => choose(id)} /></div><div className="space-y-3 text-sm leading-6 text-slate-600 dark:text-slate-300"><p><strong>Location:</strong> {selected.location}</p><p><strong>Beginner:</strong> {selected.beginner}</p><p><strong>Intermediate:</strong> {selected.intermediate}</p><p><strong>Advanced:</strong> {selected.advanced}</p><p><strong>Example:</strong> {selected.everyday_examples}</p><Link className="inline-flex items-center gap-1 font-bold text-indigo-600" to={`/ai-assistant?subject=Biology&structure=${selected.id}`}>Continue with the private learning assistant <ChevronRight size={15} /></Link></div></div></section>}

    {tab === 'quiz' && selected && <section className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="text-xl font-extrabold dark:text-white">Check your understanding: {selected.name}</h2><p className="mt-2 text-sm text-slate-500">{selected.quiz[0].question}</p><div className="mt-4 space-y-2">{selected.quiz[0].options.map((option: string, index: number) => <button key={option} onClick={() => { setAnswer(index); setQuizResult(null); }} className={`flex w-full items-center gap-3 rounded-xl border p-3 text-left text-sm ${answer === index ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950' : 'border-slate-200 dark:border-slate-700'}`}><span className="grid h-6 w-6 place-items-center rounded-full bg-slate-100 text-xs font-bold dark:bg-slate-700">{String.fromCharCode(65 + index)}</span>{option}</button>)}</div><button disabled={answer === null} onClick={submitQuiz} className="mt-4 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white disabled:opacity-40">Submit answer</button>{quizResult && <div className={`mt-4 rounded-2xl p-4 text-sm ${quizResult.correct ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'}`}><strong>{quizResult.correct ? 'Correct' : 'Not yet'}</strong><p className="mt-1">{quizResult.explanation}</p></div>}</section>}

    {tab === 'progress' && <section className="grid gap-5 lg:grid-cols-2"><div className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><Trophy className="text-amber-500" /> Achievements</h2><div className="mt-4 grid gap-2 sm:grid-cols-2">{achievements.map((item) => <div key={item.id} className={`rounded-2xl p-3 text-sm ${item.unlocked ? 'bg-amber-50 text-amber-900' : 'bg-slate-50 text-slate-400 dark:bg-slate-800'}`}><Check size={15} className="mb-1" />{item.name}</div>)}</div></div><div className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="text-xl font-extrabold dark:text-white">Progress history</h2><div className="mt-3 max-h-96 space-y-2 overflow-y-auto">{history.length === 0 ? <p className="text-sm text-slate-400">Complete a lesson or quiz to start your history.</p> : history.map((item, index) => <div key={index} className="rounded-xl bg-slate-50 p-3 text-xs dark:bg-slate-800"><p className="font-bold dark:text-slate-200">{item.topic}</p><p className="mt-1 text-slate-500">{item.observation}</p><p className="mt-1 text-slate-400">{item.created_at}</p></div>)}</div></div></section>}

    {tab === 'teacher' && <section className="space-y-5"><div className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h2 className="flex items-center gap-2 text-xl font-extrabold dark:text-white"><Users className="text-indigo-600" /> Teacher assignments and monitoring</h2>{canMonitor ? <><form onSubmit={createAssignment} className="mt-4 grid gap-3 md:grid-cols-4"><input required placeholder="Assignment title" value={assignmentForm.title} onChange={(event) => setAssignmentForm({ ...assignmentForm, title: event.target.value })} className="rounded-xl border border-slate-200 p-2.5 text-sm dark:border-slate-600" /><select value={assignmentForm.structure_id} onChange={(event) => setAssignmentForm({ ...assignmentForm, structure_id: event.target.value })} className="rounded-xl border border-slate-200 p-2.5 text-sm dark:border-slate-600">{structures.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><input placeholder="Class IDs, comma separated" value={assignmentForm.class_ids} onChange={(event) => setAssignmentForm({ ...assignmentForm, class_ids: event.target.value })} className="rounded-xl border border-slate-200 p-2.5 text-sm dark:border-slate-600" /><button className="rounded-xl bg-indigo-600 p-2.5 text-sm font-bold text-white">Create assignment</button></form><p className="mt-2 text-xs text-slate-400">Class IDs are visible in School Hub class management. Teachers can only assign their own classes.</p></> : <p className="mt-3 text-sm text-slate-500">Teacher monitoring is available to authorized teachers and school administrators.</p>}<div className="mt-5 max-h-80 overflow-auto"><table className="w-full text-left text-xs"><thead><tr className="text-slate-400"><th className="p-2">Learner</th><th className="p-2">Structure</th><th className="p-2">Activity</th><th className="p-2">Result</th></tr></thead><tbody>{visibleMonitoring.map((item, index) => <tr key={index} className="border-t border-slate-100 dark:border-slate-700"><td className="p-2">{item.external_user_id}</td><td className="p-2">{item.structure_id}</td><td className="p-2">{item.activity_type}</td><td className="p-2">{item.score}/{item.max_score}</td></tr>)}</tbody></table></div></div><div className="rounded-3xl border border-slate-200 bg-white p-5 dark:border-slate-700"><h3 className="font-extrabold dark:text-white">Assigned learning activities</h3><div className="mt-3 space-y-2">{assignments.length === 0 ? <p className="text-sm text-slate-400">No assignments yet.</p> : assignments.map((item) => <div key={item.id} className="rounded-xl bg-slate-50 p-3 text-sm dark:bg-slate-800"><strong>{item.title}</strong><span className="ml-2 text-xs text-slate-400">{item.structure_id} · due {item.due_date || 'no date'}</span></div>)}</div></div></section>}

    <footer className="rounded-2xl border border-slate-200 bg-white p-4 text-xs text-slate-500 dark:border-slate-700 dark:text-slate-300"><p><strong>Model and license:</strong> BodyParts3D-derived NeuroSphere geometry. Read the <a className="font-bold text-indigo-600" href={publicAsset('models/ATTRIBUTION.md')} target="_blank" rel="noreferrer">attribution and share-alike terms</a>. The model is educational geometry; scientific text remains draft pending qualified review.</p><p className="mt-2">Rotate, zoom, pan, preset views, reset, guided/free exploration, selection, highlighting, hide/reveal and reduced-detail controls are provided. WebGL and Android device behavior must be verified on the target device.</p></footer>
  </div>;
}
