import { Suspense, lazy, useEffect, useRef } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import supabase from './lib/supabase';
import { api } from './lib/api';
import { ThemeProvider } from './contexts/ThemeContext';
import ProtectedRoute from './components/ProtectedRoute';
import Layout from './components/Layout';
import ErrorBoundary from './components/ErrorBoundary';
import ScrollToTop from './components/ScrollToTop';
import PageFade from './components/PageFade';
import Toaster from './components/Toaster';
import Connectivity from './components/Connectivity';
import { GraduationCap } from 'lucide-react';

// Code-split every route so the first load only ships what the landing
// page needs; everything else streams in on demand as people navigate.
const Landing = lazy(() => import('./pages/Landing'));
const Auth = lazy(() => import('./pages/Auth'));
const ResetPassword = lazy(() => import('./pages/ResetPassword'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Classes = lazy(() => import('./pages/Classes'));
const ClassDetail = lazy(() => import('./pages/ClassDetail'));
const Room = lazy(() => import('./pages/Room'));
const FaceSetup = lazy(() => import('./pages/FaceSetup'));
const FaceCheck = lazy(() => import('./pages/FaceCheck'));
const Profile = lazy(() => import('./pages/Profile'));
const Schedule = lazy(() => import('./pages/Schedule'));
const Achievements = lazy(() => import('./pages/Achievements'));
const BrainLab = lazy(() => import('./pages/BrainLab'));
const AIAssistant = lazy(() => import('./pages/AIAssistant'));

function LearningProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <RouteLoader />;
  // School Hub sessions use the same origin but not Supabase. Allow only the
  // new learning routes for that existing authenticated session; older
  // LearnLive pages retain their original protected-route behavior.
  if (!user && !localStorage.getItem('school_hub_token')) return <Navigate to="/login" replace />;
  return children;
}

// ELIMUVEX Campus -> Learning single sign-on: the School Hub redirects here
// with a single-use 2-minute grant (?bridge=…). Redeem it for a normal
// Supabase session (magic-link token exchanged client-side, never a password).
function BridgeSignIn() {
  const nav = useNavigate();
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    const params = new URLSearchParams(window.location.search);
    const grant = params.get('bridge');
    if (!grant) return;
    started.current = true;
    params.delete('bridge');
    const qs = params.toString();
    window.history.replaceState({}, '', `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`);
    (async () => {
      try {
        const d = await api('/api/auth', { method: 'POST', body: JSON.stringify({ action: 'bridge', grant }) });
        if (d?.token_hash) {
          const { error } = await supabase.auth.verifyOtp({ token_hash: d.token_hash, type: 'magiclink' } as any);
          if (error) throw error;
          nav('/dashboard', { replace: true });
        } else if (d?.needs_link) {
          sessionStorage.setItem('elimuvex_bridge_msg',
            `Signed in to ${d?.identity?.school_name || 'your school'} as ${d?.identity?.role_label || 'staff'}. To finish, sign in here and link your accounts once: Profile → ELIMUVEX Campus link → Get pairing code.`);
          nav('/login', { replace: true });
        } else {
          throw new Error('Sign-in link failed');
        }
      } catch (e: any) {
        sessionStorage.setItem('elimuvex_bridge_error', e?.message || 'Sign-in link failed');
        nav('/login', { replace: true });
      }
    })();
  }, [nav]);
  return null;
}

function RouteLoader() {
  return (
    <div className="min-h-screen grid place-items-center bg-[#f6f7fb]">
      <div className="text-center">
        <span className="w-12 h-12 rounded-2xl bg-gradient-to-br from-indigo-600 to-violet-600 grid place-items-center text-white mx-auto animate-pulse"><GraduationCap size={22} /></span>
        <p className="text-slate-400 text-sm mt-3">Loading ELIMUVEX…</p>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <ThemeProvider>
      <AuthProvider>
        <BrowserRouter basename={import.meta.env.VITE_ROUTER_BASENAME || '/'}>
          <BridgeSignIn />
          <Connectivity />
          <ScrollToTop />
          <Toaster />
          <Suspense fallback={<RouteLoader />}>
            <PageFade>
              <Routes>
                <Route path="/" element={<Landing />} />
                <Route path="/login" element={<Auth />} />
                <Route path="/signup" element={<Auth />} />
                <Route path="/reset-password" element={<ResetPassword />} />
                <Route path="/room/:sessionId" element={<ProtectedRoute><Room /></ProtectedRoute>} />
                <Route path="/face-check" element={<ProtectedRoute><FaceCheck /></ProtectedRoute>} />
                <Route element={<LearningProtectedRoute><Layout /></LearningProtectedRoute>}>
                  <Route path="/brain-lab" element={<BrainLab />} />
                  <Route path="/ai-assistant" element={<AIAssistant />} />
                </Route>
                <Route element={<ProtectedRoute><Layout /></ProtectedRoute>}>
                  <Route path="/dashboard" element={<Dashboard />} />
                  <Route path="/classes" element={<Classes />} />
                  <Route path="/classes/:id" element={<ClassDetail />} />
                  <Route path="/schedule" element={<Schedule />} />
                  <Route path="/face-setup" element={<FaceSetup />} />
                  <Route path="/achievements" element={<Achievements />} />
                  <Route path="/profile" element={<Profile />} />
                </Route>
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </PageFade>
          </Suspense>
        </BrowserRouter>
      </AuthProvider>
      </ThemeProvider>
    </ErrorBoundary>
  );
}
