-- ============================================================================
-- ELIMUVEX / LearnLive — Supabase database setup
-- ============================================================================
-- WHERE TO RUN THIS:
--   Supabase Dashboard (https://supabase.com) -> your project
--   -> SQL Editor -> New query -> paste this entire file -> Run.
--
-- WHAT IT DOES:
--   Creates the 16 LearnLive tables the backend (api/*.js) expects, with the
--   exact column names those handlers read and write, plus lookup indexes,
--   uniqueness guards the code relies on, and Row Level Security enabled.
--
-- SAFETY:
--   * CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS everywhere:
--     running it twice changes nothing; existing tables and rows are NEVER
--     dropped, altered destructively, or recreated.
--   * No DELETE, DROP, TRUNCATE, or UPDATE statements exist in this file.
--   * Auth users live in Supabase-managed auth.users — signUp creates them;
--     this file does not touch auth.
--   * To undo: only drop objects you know this script created on a fresh
--     project (see "manual reversal" note at the very bottom).
--
-- RLS:
--   Row Level Security is ENABLED on every table with NO policies for the
--   `anon`/`authenticated` roles, so browser clients can never read or write
--   these tables directly. All access flows through the LearnLive backend
--   server using the server-side secret key (which Supabase exempts from RLS
--   by design — the same way any server with database credentials works),
--   where role and school authorization is enforced in code and covered by
--   the 79-check security test suite.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. profiles — one row per LearnLive account (id = auth.users.id)
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
  id             uuid primary key references auth.users(id) on delete cascade,
  email          text,
  full_name      text not null default 'Learner',
  role           text not null default 'student',
  avatar_url     text not null default '',
  face_registered boolean not null default false,
  face_images    jsonb not null default '[]',
  bio            text not null default '',
  created_at     timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 2. classes — teacher-created classes with join codes
-- ---------------------------------------------------------------------------
create table if not exists public.classes (
  id          uuid primary key default gen_random_uuid(),
  teacher_id  uuid not null,
  teacher_name text not null default '',
  title       text not null,
  subject     text not null default 'General',
  description text not null default '',
  join_code   text,
  cover_color text not null default 'indigo',
  schedule    text not null default '',
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 3. enrollments — who belongs to which class (teacher + students)
-- ---------------------------------------------------------------------------
create table if not exists public.enrollments (
  id         uuid primary key default gen_random_uuid(),
  class_id   uuid not null,
  user_id    uuid not null,
  user_name  text not null default '',
  role       text not null default 'student',
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 4. sessions — live / scheduled class sessions
-- ---------------------------------------------------------------------------
create table if not exists public.sessions (
  id           uuid primary key default gen_random_uuid(),
  class_id     uuid not null,
  title        text not null,
  status       text not null default 'scheduled',
  scheduled_at timestamptz,
  started_at   timestamptz,
  ended_at     timestamptz,
  teacher_id   uuid,
  teacher_name text not null default '',
  class_title  text not null default '',
  created_at   timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 5. assignments — graded work
-- ---------------------------------------------------------------------------
create table if not exists public.assignments (
  id          uuid primary key default gen_random_uuid(),
  class_id    uuid not null,
  class_title text not null default '',
  title       text not null,
  description text not null default '',
  due_date    text,
  max_points  numeric not null default 100,
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 6. submissions — one row per student per assignment (grade is numeric)
-- ---------------------------------------------------------------------------
create table if not exists public.submissions (
  id           uuid primary key default gen_random_uuid(),
  assignment_id uuid not null,
  class_id     uuid,
  student_id   uuid,
  student_name text not null default '',
  content      text not null default '',
  file_url     text not null default '',
  status       text not null default 'draft',
  submitted_at timestamptz,
  grade        numeric,
  feedback     text,
  created_at   timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 7. attendance — per session presence + face verification
-- ---------------------------------------------------------------------------
create table if not exists public.attendance (
  id              uuid primary key default gen_random_uuid(),
  session_id      uuid,
  class_id        uuid,
  user_id         uuid,
  user_name       text not null default '',
  role            text not null default 'student',
  face_verified   boolean not null default false,
  face_image_url  text not null default '',
  avatar_url      text not null default '',
  status          text not null default 'present',
  hand_raised     boolean not null default false,
  mic_on          boolean not null default true,
  cam_on          boolean not null default true,
  last_seen       timestamptz,
  created_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 8. materials — teacher-shared files/links
-- ---------------------------------------------------------------------------
create table if not exists public.materials (
  id          uuid primary key default gen_random_uuid(),
  class_id    uuid not null,
  teacher_id  uuid,
  teacher_name text not null default '',
  title       text not null,
  file_url    text not null default '',
  file_type   text not null default '',
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 9. messages — session chat / class messages
-- ---------------------------------------------------------------------------
create table if not exists public.messages (
  id         uuid primary key default gen_random_uuid(),
  session_id uuid,
  class_id   uuid,
  user_id    uuid,
  user_name  text not null default '',
  content    text not null,
  msg_type   text not null default 'chat',
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 10. notifications — per-user inbox
-- ---------------------------------------------------------------------------
create table if not exists public.notifications (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null,
  type       text not null default 'info',
  title      text not null,
  body       text not null default '',
  link       text not null default '',
  read       boolean not null default false,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 11. announcements — teacher posts per class
-- ---------------------------------------------------------------------------
create table if not exists public.announcements (
  id           uuid primary key default gen_random_uuid(),
  class_id     uuid not null,
  teacher_id   uuid,
  teacher_name text not null default '',
  title        text not null,
  content      text not null default '',
  created_at   timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 12. polls — live session polls (options is a JSON array)
-- ---------------------------------------------------------------------------
create table if not exists public.polls (
  id         uuid primary key default gen_random_uuid(),
  session_id uuid,
  class_id   uuid,
  question   text not null,
  options    jsonb not null default '[]',
  status     text not null default 'open',
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 13. poll_votes — one vote per user per poll (enforced below)
-- ---------------------------------------------------------------------------
create table if not exists public.poll_votes (
  id           uuid primary key default gen_random_uuid(),
  poll_id      uuid not null,
  user_id      uuid not null,
  user_name    text not null default '',
  option_index integer not null,
  created_at   timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 14. face_verifications — face check-in audit log
-- ---------------------------------------------------------------------------
create table if not exists public.face_verifications (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid,
  user_name   text not null default '',
  photo_url   text not null default '',
  matched     boolean,
  match_score numeric,
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 15. user_stats — XP / streak gamification (one row per user)
-- ---------------------------------------------------------------------------
create table if not exists public.user_stats (
  id                 uuid primary key default gen_random_uuid(),
  user_id            uuid not null,
  full_name          text not null default '',
  avatar_url         text not null default '',
  role               text not null default 'student',
  xp                 integer not null default 0,
  level              integer not null default 1,
  streak             integer not null default 0,
  longest_streak     integer not null default 0,
  last_active_date   text,
  classes_attended   integer not null default 0,
  face_verified_count integer not null default 0,
  submissions_count  integer not null default 0,
  had_perfect_score  boolean not null default false,
  updated_at         timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- 16. user_badges — unlocked achievements
-- ---------------------------------------------------------------------------
create table if not exists public.user_badges (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null,
  badge_key  text not null,
  earned_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Uniqueness guards the backend depends on.
-- (The handlers use .maybeSingle() on these column sets; duplicates would
--  make those queries error. IF NOT EXISTS keeps this safe to re-run and on
--  pre-existing tables without duplicate rows.)
-- ---------------------------------------------------------------------------
create unique index if not exists enrollments_class_user_uq
  on public.enrollments (class_id, user_id);
create unique index if not exists submissions_assignment_student_uq
  on public.submissions (assignment_id, student_id);
create unique index if not exists attendance_session_user_uq
  on public.attendance (session_id, user_id);
create unique index if not exists poll_votes_poll_user_uq
  on public.poll_votes (poll_id, user_id);
create unique index if not exists user_stats_user_uq
  on public.user_stats (user_id);
create unique index if not exists user_badges_user_badge_uq
  on public.user_badges (user_id, badge_key);
create unique index if not exists classes_join_code_uq
  on public.classes (join_code);

-- ---------------------------------------------------------------------------
-- Lookup indexes for the queries the API runs constantly
-- ---------------------------------------------------------------------------
create index if not exists classes_teacher_idx      on public.classes (teacher_id);
create index if not exists enrollments_class_idx    on public.enrollments (class_id);
create index if not exists enrollments_user_idx     on public.enrollments (user_id);
create index if not exists sessions_class_idx       on public.sessions (class_id);
create index if not exists assignments_class_idx    on public.assignments (class_id);
create index if not exists submissions_class_idx    on public.submissions (class_id);
create index if not exists submissions_student_idx  on public.submissions (student_id);
create index if not exists attendance_class_idx     on public.attendance (class_id);
create index if not exists attendance_user_idx      on public.attendance (user_id);
create index if not exists messages_session_idx     on public.messages (session_id);
create index if not exists messages_class_idx       on public.messages (class_id);
create index if not exists notifications_user_idx   on public.notifications (user_id);
create index if not exists notifications_user_read_idx on public.notifications (user_id, read);
create index if not exists announcements_class_idx  on public.announcements (class_id);
create index if not exists polls_session_idx        on public.polls (session_id);
create index if not exists poll_votes_poll_idx      on public.poll_votes (poll_id);
create index if not exists materials_class_idx      on public.materials (class_id);
create index if not exists face_verifications_user_idx on public.face_verifications (user_id);
create index if not exists user_badges_user_idx     on public.user_badges (user_id);

-- ---------------------------------------------------------------------------
-- Row Level Security: enabled everywhere, ZERO client policies.
-- Browser (anon/authenticated) direct access = denied by default.
-- ---------------------------------------------------------------------------
alter table public.profiles          enable row level security;
alter table public.classes           enable row level security;
alter table public.enrollments       enable row level security;
alter table public.sessions          enable row level security;
alter table public.assignments       enable row level security;
alter table public.submissions       enable row level security;
alter table public.attendance        enable row level security;
alter table public.materials         enable row level security;
alter table public.messages          enable row level security;
alter table public.notifications     enable row level security;
alter table public.announcements     enable row level security;
alter table public.polls             enable row level security;
alter table public.poll_votes        enable row level security;
alter table public.face_verifications enable row level security;
alter table public.user_stats        enable row level security;
alter table public.user_badges       enable row level security;

-- ---------------------------------------------------------------------------
-- VERIFY (run after the above): expect exactly these 16 rows, all "true"
-- ---------------------------------------------------------------------------
-- select relname as table_name,
--        coalesce((relrowsecurity::text), 'false') as rls_enabled
-- from pg_class c join pg_namespace n on n.oid = relnamespace
-- where n.nspname = 'public' and relkind = 'r'
--   and relname in ('profiles','classes','enrollments','sessions','assignments',
--     'submissions','attendance','materials','messages','notifications',
--     'announcements','polls','poll_votes','face_verifications','user_stats','user_badges')
-- order by 1;

-- MANUAL REVERSAL (only on a fresh project where this script was the only
-- thing that created them): drop the 16 tables above with
-- `drop table if exists public.<name>;` — never run this against a project
-- that has data you want to keep.
