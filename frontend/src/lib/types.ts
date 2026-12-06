// Wire types for the /spa API. Kept hand-written and small; `npm run gen:types`
// can regenerate a full api-types.ts from FastAPI's OpenAPI when needed.

export interface AgentInfo {
  name: string
  description: string
  model: string | null
  tools: string[]
  subagents: string[]
  file?: string | null // agents/<name>.md this agent is defined in
}

export interface CatalogItem {
  name: string
  description: string
}

export interface Catalog {
  agents: CatalogItem[]
  commands: CatalogItem[]
}

export interface RunRecord {
  id: string
  agent: string
  task: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
  session_id: string | null
  parent_run_id: string | null
  result: string | null
  error: string | null
  total_cost_usd: number | null
  num_turns: number | null
  duration_ms: number | null
  started_at: string
  ended_at: string | null
  metadata: Record<string, unknown>
  project_id: string | null // null = standalone (not attached to a project)
  // how the run was triggered
  source: 'chat' | 'runner' | 'spawn' | 'manual' | 'synthesis' | 'subagent' | 'handoff' | 'diary' | 'filing'
  // One-sentence human version of a failure (null unless failed/cancelled).
  error_summary?: FailureSummary | null
  schedule_id: string | null // the runner this run belongs to, if any
  actor?: string | null // named API token that triggered the run, if any
  artifacts?: string[] // file paths the run produced (list endpoints only)
  starred?: boolean // you starred this output (list endpoints only)
  read_at?: string | null // when you last read it; null/absent = unread
}

// Evaluator verdict stored in run.metadata.verification for verify-mode runners.
export interface Verification {
  status: 'done' | 'skipped'
  pass?: boolean
  issues?: string[]
  feedback?: string
  reason?: string
  retried_run_id?: string
  retry_of?: string
}

// One sentence → a runner form (POST /spa/schedules/draft).
export interface RunnerDraft {
  name: string
  agent: string
  kind: 'cron' | 'once'
  schedule: string // what the model said, in words
  cron: string // '' when the schedule could not be parsed
  human: string
  schedule_error: string
  run_at: string
  task: string
  project_id: string
  verify: boolean
  delta: boolean
  alert: string
}

export interface ScheduleRecord {
  id: string
  name: string
  agent: string
  task: string
  cron: string
  enabled: boolean
  created_at: string
  project_id: string | null // null = standalone Runner
  run_at?: string | null // one-shot fire time; null/absent = recurring (cron)
  next_run?: string | null // computed next fire time (null when paused/invalid)
  missed_at?: string | null // last time it was due and did not run; clears when it next runs
  verify?: boolean // evaluator reviews each output; failed verdicts re-run once
  delta?: boolean // each run sees the previous report and reports only changes
  alert?: string // natural-language significance bar; '' / absent = off
  teammate_id?: string | null // the teammate this automation works for
  watches?: number // how many watches can wake it between scheduled runs
}

// Saving reports to OneDrive: whether it is available, whether every
// delivered report is saved unasked, and the folder they go in.
export interface FilingState {
  enabled: boolean
  auto: boolean
  root: string
}

// Where a report was saved in the user's OneDrive (run.metadata.filed).
export interface Filed {
  status: 'saving' | 'saved' | 'failed'
  name: string
  folder: string
  url: string
  at: string
  error: string
}

// Today's calendar and what is waiting in the mail (bran.diary).
export interface DiaryEvent {
  start: string // "09:30"; '' when all_day
  end: string
  all_day: boolean
  title: string
  where: string
}
export interface DiaryReminder {
  kind: 'reply' | 'deadline' | 'other'
  title: string
  detail: string
  who: string
}
export interface Diary {
  enabled: boolean // false = no inbox agent, or switched off: show nothing
  running: boolean // a refresh is under way
  stale: boolean // not today's (or none yet)
  date: string | null
  events: DiaryEvent[]
  reminders: DiaryReminder[]
  fetched_at: string | null
  error: string
  agent: string // the agent to ask about any of it
}

// News that wakes an automation: a feed, and words a new item must mention.
export interface Watch {
  id: string
  schedule_id: string
  url: string
  feed: string // the feed's name, or its site
  words: string[]
  enabled: boolean
  checked_at: string | null // null = not read yet
  fired_at: string | null
  last_match: string // the headline that last woke the automation
  error: string // why the last read failed, '' if it did not
  created_at: string
}

// An agent with a name, a standing brief, one chat and its own automations.
export interface Teammate {
  id: string
  name: string
  agent: string
  brief: string
  chat_id: string | null // its one chat; null until the first message
  project_id: string | null
  created_at: string
  notes: string // what it wrote down to remember between runs (markdown)
  notes_at: string | null // when the notes last changed
  automations: ScheduleRecord[]
  state: 'working' | 'failed' | 'paused' | 'ready'
  next_run: string | null // soonest fire among its automations
  waiting: number // how many of its questions are waiting for an answer
}

// Something a teammate asked before acting. Approving makes the change it
// describes (`summary` says what, '' for a plain question).
export interface TeammateRequest {
  id: string
  teammate_id: string
  run_id: string | null
  title: string
  detail: string
  action: { kind: string; cron?: string; task?: string; brief?: string; automation?: string }
  status: 'pending' | 'approved' | 'declined'
  note: string // what the user said with the answer
  outcome: string // what bran did on approval
  summary: string
  created_at: string
  decided_at: string | null
}

export interface TeammateDetail extends Teammate {
  // What its automations finished, newest first.
  deliveries: {
    id: string
    schedule_id: string | null
    started_at: string
    ended_at: string | null
    excerpt: string
  }[]
  // What it asked before acting, newest first.
  requests: TeammateRequest[]
}

export interface ChatSummary {
  id: string
  title: string
  agent: string
  project_id: string | null // null = loose chat (no project)
  archived_at?: string | null // set = archived: out of Recents, kept whole
  teammate?: { id: string; name: string } | null // set = this is that teammate's chat
  updated_at: string
  created_at: string
}

export interface ProjectSummary {
  id: string
  name: string
  description: string
  instructions: string
  work_dir: string // optional real folder agents may read AND write ('' = none)
  summary: string // the auto-written brief ('' = none yet)
  summary_at: string | null
  n_chats: number
  updated_at: string
}

// A chat-composer attachment, saved server-side under bran_home/uploads and
// referenced by absolute path in the prompt.
export interface Attachment {
  name: string
  path: string
  size_human: string
}

// A file a run produced (captured from its Write/Edit tool calls).
export interface ArtifactEntry {
  index: number
  name: string
  path: string
  exists: boolean
  size: number | null
}

export interface ProjectMemory {
  id: string
  project_id: string
  text: string
  created_at: string
}

// A working file uploaded into a project's folder.
export interface ProjectFile {
  name: string
  size: number
  size_human: string
  modified: number
  path: string
  filed?: Filed | null // where it was saved in OneDrive, if it has been
}

// One entry on the Artifacts page: a project file, or a document saved
// outside any project (project_id null). `title` is a saved document's own
// title ('' for other files); `url` serves the file.
export interface LibraryItem {
  name: string
  title: string
  size: number
  size_human: string
  modified: number
  project_id: string | null
  project_name: string | null
  url: string
}

// The project "workspace hub": a project plus everything that flows through it.
export interface ProjectDetail {
  project: ProjectSummary
  n_archived: number
  daily_summary: string | null // name of the daily summary runner, if on
  chats: ChatSummary[]
  memories: ProjectMemory[]
  files: ProjectFile[]
  schedules: ScheduleRecord[]
  runs: RunRecord[]
}

// What reaches the phone (Settings → Notifications).
export interface NotifyRules {
  reports: boolean // an automation delivered
  background: boolean // a run you started finished
  failures: boolean // something did not finish
  questions: boolean // a teammate is waiting on you
  signin: boolean // the Claude sign-in ran out
  quiet_from: string // "HH:MM", or "" for no quiet hours
  quiet_to: string
}
export interface NotifyState {
  rules: NotifyRules
  configured: boolean // there is somewhere to send to
  target: string // its host
  opens_app: boolean // tapping a notification opens bran
  quiet_now: boolean
}

// --- The unified chat event (mirror of bran.web.events). One shape for both
// the live stream and replayed history. ---
export type ChatEvent =
  | { type: 'session'; session_id: string }
  // The run answering this message: what Stop cancels.
  | { type: 'run'; run_id: string }
  | { type: 'routed'; agent: string }
  | { type: 'user'; text: string; ts?: string } // ts: ISO-8601, present when known
  | { type: 'text'; text: string; ts?: string }
  | { type: 'thinking'; text: string; ts?: string }
  | {
      type: 'tool_use'
      name: string
      input: Record<string, unknown>
      tool_id: string | null
      run_id?: string // the child run bran recorded for an Agent-tool delegation
      ts?: string
    }
  | { type: 'tool_result'; tool_id: string | null; text: string; is_error: boolean; ts?: string }
  | {
      type: 'result'
      num_turns: number | null
      total_cost_usd: number | null
      session_id: string | null
      ts?: string // set by the live chat when the turn ends
    }
  | { type: 'error'; message: string }
  | { type: 'done' }
  // A teammate's chat only: a report one of its automations delivered, and
  // something it asked from a scheduled run.
  | { type: 'delivery'; run_id: string; title: string; excerpt: string; schedule: string | null; ts: string }
  | { type: 'request'; request_id: string; ts: string }

// --- Sources (bran.sources): where an answer came from ---
export interface SourceRef {
  url: string | null // null when only a domain was cited
  domain: string
  title: string | null
  via: 'cited' | 'fetched'
  run_id?: string // chat sources: the turn that produced it
}

// --- Failure summary (bran.errors) ---
export interface FailureSummary {
  title: string
  hint: string
  kind:
    | 'auth'
    | 'budget'
    | 'timeout'
    | 'pruned'
    | 'api'
    | 'restart'
    | 'cancelled'
    | 'process'
    | 'permission'
    | 'other'
}

// --- Health strip (GET /spa/health, bran.health) ---
export interface HealthSnapshot {
  ok: boolean
  login: {
    method: 'claude.ai' | 'api_key' | 'none'
    ok: boolean
    expires_at: string | null
    subscription: string | null
    detail: string
    failed_run_id?: string
  }
  integrations: { tavily: boolean; webhook: boolean }
  limits: {
    run_budget_usd: number
    run_timeout_s: number
    max_concurrent_runs: number
    max_spawn_depth: number
    subagent_depth: number
    subagent_concurrency: number
    runner_retries: number
    default_model: string
  }
  slots: { in_use: number; max: number }
  // Absent on a server older than the catch-up feature.
  scheduler?: {
    running: boolean
    alive_at: string | null
    catchup_hours: number
    // Recurring runners whose fire was missed while the server was down:
    // run now at startup (caught_up) or too old to be worth it (skipped).
    caught_up: { name: string; due: string }[]
    skipped: { name: string; due: string }[]
  }
  spend: {
    today: { cost: number; runs: number }
    week: { cost: number; runs: number }
    month: { cost: number; runs: number }
    runners_30d: Record<string, { cost: number; runs: number }>
  }
  paths: { bran_home: string; agents_dir: string }
}
