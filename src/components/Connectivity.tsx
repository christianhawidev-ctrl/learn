import { useEffect, useState } from 'react';

export default function Connectivity() {
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const changed = () => setOnline(navigator.onLine);
    window.addEventListener('online', changed);
    window.addEventListener('offline', changed);
    return () => { window.removeEventListener('online', changed); window.removeEventListener('offline', changed); };
  }, []);
  if (online) return null;
  return <div role="status" className="fixed inset-x-3 bottom-3 z-[100] rounded-xl bg-rose-700 px-4 py-3 text-center text-sm font-semibold text-white shadow-lg">
    Offline · private records are not cached. Changes are not saved until you reconnect.
  </div>;
}
