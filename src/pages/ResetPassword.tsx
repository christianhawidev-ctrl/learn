import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { GraduationCap, KeyRound } from 'lucide-react';
import supabase, { supabaseConfigured } from '../lib/supabase';
import { useAuth } from '../contexts/AuthContext';
import { playSignInSound, playErrorSound } from '../lib/sound';

// Reached from the password-reset email link (Supabase recovery redirect).
// The session is established from the link's code/hash before this renders.
export default function ResetPassword() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [pw, setPw] = useState('');
  const [pw2, setPw2] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');
  const inp = 'w-full border border-slate-300 rounded-xl px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 bg-white';

  if (!supabaseConfigured) {
    return (
      <div className="min-h-screen grid place-items-center bg-[#fbfbfe] p-5">
        <div className="max-w-md text-center">
          <h1 className="text-2xl font-extrabold">LearnLive accounts are not configured</h1>
          <p className="text-slate-500 text-sm mt-2">Ask the site operator to connect Supabase first.</p>
          <Link to="/" className="inline-block mt-5 font-bold text-indigo-700">Back home</Link>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="min-h-screen grid place-items-center bg-[#fbfbfe] p-5">
        <div className="max-w-md text-center">
          <span className="w-14 h-14 rounded-2xl bg-amber-100 grid place-items-center mx-auto"><KeyRound size={26} className="text-amber-600" /></span>
          <h1 className="text-2xl font-extrabold mt-4">Reset link invalid or expired</h1>
          <p className="text-slate-500 text-sm mt-2">Password reset links expire and must be opened in the same browser where you requested them. Request a fresh link and try again.</p>
          <Link to="/login" className="inline-block mt-5 bg-indigo-600 text-white font-bold px-5 py-3 rounded-xl text-sm">Back to sign in</Link>
        </div>
      </div>
    );
  }

  const submit = async (e: { preventDefault(): void }) => {
    e.preventDefault(); setErr(''); setMsg('');
    if (pw.length < 6) return setErr('Password must be at least 6 characters.');
    if (pw !== pw2) return setErr('Both passwords must match.');
    setBusy(true);
    const { error } = await supabase.auth.updateUser({ password: pw });
    setBusy(false);
    if (error) { playErrorSound(); return setErr(error.message); }
    playSignInSound();
    setMsg('Password updated! Taking you to your dashboard…');
    setTimeout(() => nav('/dashboard', { replace: true }), 900);
  };

  return (
    <div className="min-h-screen grid place-items-center bg-[#fbfbfe] p-5">
      <div className="w-full max-w-md">
        <Link to="/" className="flex items-center gap-2 mb-6 justify-center">
          <span className="w-9 h-9 rounded-xl bg-indigo-600 text-white grid place-items-center"><GraduationCap size={20} /></span>
          <span className="font-extrabold text-lg">LearnLive</span>
        </Link>
        <div className="bg-white border border-slate-200 rounded-3xl p-6 shadow-sm">
          <h1 className="text-2xl font-extrabold">Choose a new password</h1>
          <p className="text-slate-500 text-sm mt-1.5">Signed in as {user.email}</p>
          {err && <p className="mt-4 text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-xl px-3.5 py-2.5">{err}</p>}
          {msg && <p className="mt-4 text-sm text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-xl px-3.5 py-2.5">{msg}</p>}
          <form onSubmit={submit} className="mt-5 space-y-3.5">
            <input className={inp} type="password" required placeholder="New password (6+ characters)" value={pw} onChange={e => setPw(e.target.value)} />
            <input className={inp} type="password" required placeholder="Repeat new password" value={pw2} onChange={e => setPw2(e.target.value)} />
            <button disabled={busy} className="w-full bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white font-bold py-3.5 rounded-xl shadow-lg shadow-indigo-200">{busy ? 'Please wait…' : 'Update password'}</button>
          </form>
        </div>
      </div>
    </div>
  );
}
