import supabase, { supabaseConfigured } from './supabase';
import { apiUrl } from './api';

export class LearnLiveApiError extends Error {
  status: number;
  data: unknown;
  constructor(message: string, status: number, data: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

/** Return a same-origin session token without putting credentials in a URL. */
export async function learningToken(): Promise<string> {
  // School Hub and LearnLive can coexist in the combined application. Prefer
  // the explicitly stored School Hub session, then the Supabase session.
  const schoolToken = localStorage.getItem('school_hub_token') || localStorage.getItem('learnlive_token') || '';
  if (schoolToken) return schoolToken;
  if (supabaseConfigured) {
    try {
      const { data } = await supabase.auth.getSession();
      return data.session?.access_token || '';
    } catch { return ''; }
  }
  return localStorage.getItem('aurascan_token') || '';
}

async function headers(options: RequestInit = {}): Promise<Headers> {
  const result = new Headers(options.headers || {});
  const token = await learningToken();
  if (token) result.set('Authorization', `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !result.has('Content-Type')) {
    result.set('Content-Type', 'application/json');
  }
  result.set('Accept', 'application/json');
  return result;
}

function errorMessageFromData(data: unknown, fallback: string): string {
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    for (const key of ['message', 'detail', 'error']) {
      if (typeof record[key] === 'string') return record[key];
    }
  }
  return fallback;
}

export async function learnApi<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(apiUrl(path), { ...options, headers: await headers(options) });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new LearnLiveApiError(errorMessageFromData(data, `Request failed (${response.status})`), response.status, data);
  }
  return data as T;
}

export async function learnDownload(path: string): Promise<Blob> {
  const response = await fetch(apiUrl(path), { headers: await headers() });
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    throw new LearnLiveApiError(errorMessageFromData(data, `Download failed (${response.status})`), response.status, data);
  }
  return response.blob();
}

export function publicAsset(path: string): string {
  const base = import.meta.env.BASE_URL;
  // Capacitor serves the built index at the web origin root; relative ./ assets
  // are for bundled JS/CSS, not for a route-relative anatomical model URL.
  if (base === './') return `/${path.replace(/^\//, '')}`;
  return `${base}${path.replace(/^\//, '')}`;
}

export function errorMessage(error: unknown): string {
  if (error instanceof LearnLiveApiError) return error.message;
  return error instanceof Error ? error.message : 'Something went wrong';
}
