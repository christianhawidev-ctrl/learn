import { createClient } from '@supabase/supabase-js';

const supabaseUrl = (import.meta as any).env.VITE_SUPABASE_URL || '';
const supabaseAnonKey = (import.meta as any).env.VITE_SUPABASE_ANON_KEY || '';

// The landing page and AuraScan console remain useful before account storage is
// configured. Use an inert, non-local placeholder and guard auth calls below.
export const supabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey);
const supabase = createClient(
  supabaseUrl || 'https://placeholder.supabase.co',
  supabaseAnonKey || 'placeholder-anon-key',
);

export default supabase;
