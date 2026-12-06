// Typed client for the /spa JSON API. The single place that talks to the backend.

import type {
  AgentInfo,
  ArtifactEntry,
  Attachment,
  Catalog,
  ChatEvent,
  ChatSummary,
  Diary,
  FilingState,
  ProjectDetail,
  LibraryItem,
  ProjectFile,
  ProjectMemory,
  ProjectSummary,
  RunRecord,
  Watch,
  RunnerDraft,
  ScheduleRecord,
  Teammate,
  TeammateDetail,
  TeammateRequest,
  HealthSnapshot,
  NotifyRules,
  NotifyState,
  SourceRef,
} from './types'

import { flagAuthError } from './auth.svelte'

/** A failed API call, carrying the status and the server's actual message so
 * the UI can tell the user what went wrong instead of a canned phrase. */
export class ApiError extends Error {
  status: number
  detail: string
  constructor(status: number, statusText: string, url: string, detail: string) {
    // The message IS the human text — pages that stringify the error still
    // show something useful.
    super(detail || `${status} ${statusText} for ${url}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

/** Read the response body and throw an ApiError carrying the server's
 * `detail` (FastAPI's error shape) or raw text. Flags 401/403 globally so
 * App.svelte can show one recovery banner instead of per-page dead ends. */
async function raiseFor(r: Response, url: string): Promise<never> {
  let detail = ''
  try {
    const text = await r.text()
    try {
      const parsed = JSON.parse(text) as { detail?: unknown }
      detail = typeof parsed.detail === 'string' ? parsed.detail : ''
    } catch {
      detail = text.slice(0, 300)
    }
  } catch {
    /* body unreadable — status alone will have to do */
  }
  if (r.status === 401 || r.status === 403) flagAuthError(detail)
  throw new ApiError(r.status, r.statusText, url, detail)
}

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { headers: { Accept: 'application/json' } })
  if (!r.ok) await raiseFor(r, url)
  return r.json() as Promise<T>
}

async function form<T>(url: string, fields: Record<string, string>, method = 'POST'): Promise<T> {
  const body = new URLSearchParams(fields)
  const r = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  })
  if (!r.ok) await raiseFor(r, url)
  return r.json() as Promise<T>
}

export const api = {
  catalog: () => getJSON<Catalog>('/spa/catalog'),
  agents: () => getJSON<AgentInfo[]>('/spa/agents'),

  runs: (
    q: {
      agent?: string
      status?: string
      project_id?: string
      schedule_id?: string
      session_id?: string
      parent_run_id?: string
      exclude_chats?: boolean
      exclude_subagents?: boolean
      limit?: number
      q?: string
    } = {},
  ) => {
    const p = new URLSearchParams()
    if (q.parent_run_id) p.set('parent_run_id', q.parent_run_id)
    if (q.agent) p.set('agent', q.agent)
    if (q.status) p.set('status', q.status)
    if (q.project_id) p.set('project_id', q.project_id)
    if (q.schedule_id) p.set('schedule_id', q.schedule_id)
    if (q.session_id) p.set('session_id', q.session_id)
    if (q.exclude_chats) p.set('exclude_chats', 'true')
    if (q.exclude_subagents) p.set('exclude_subagents', 'true')
    if (q.limit) p.set('limit', String(q.limit))
    if (q.q && q.q.trim()) p.set('q', q.q.trim())
    const qs = p.toString()
    return getJSON<RunRecord[]>(`/spa/runs${qs ? `?${qs}` : ''}`)
  },
  // True totals behind the capped list: runs, and the sub-agent steps in them.
  runCounts: () =>
    getJSON<{ runs: number; subagent: number; by_source: Record<string, number> }>('/spa/runs/counts'),
  starOutput: (id: string, starred: boolean) =>
    form<{ run_id: string; starred: boolean }>(`/spa/outputs/${encodeURIComponent(id)}/star`, {
      starred: starred ? 'true' : 'false',
    }),
  health: () => getJSON<HealthSnapshot>('/spa/health'),
  markOutputsRead: (ids: string[]) => form<{ read: number }>('/spa/outputs/read', { ids: ids.join(',') }),
  run: (id: string) => getJSON<RunRecord>(`/spa/runs/${encodeURIComponent(id)}`),
  runTranscript: (id: string) =>
    getJSON<{ run: RunRecord; events: ChatEvent[] }>(`/spa/runs/${encodeURIComponent(id)}/transcript`),
  newRun: (agent: string, task: string, opts: { project_id?: string; schedule_id?: string } = {}) => {
    const body: Record<string, string> = { agent, task }
    if (opts.project_id) body.project_id = opts.project_id
    if (opts.schedule_id) body.schedule_id = opts.schedule_id
    return form<RunRecord>('/spa/runs', body)
  },
  cancelRun: (id: string) =>
    form<{ run_id: string; cancelled: number }>(`/spa/runs/${encodeURIComponent(id)}/cancel`, {}),
  runArtifacts: (id: string) => getJSON<ArtifactEntry[]>(`/spa/runs/${encodeURIComponent(id)}/artifacts`),

  schedules: () => getJSON<ScheduleRecord[]>('/spa/schedules'),

  teammates: () => getJSON<Teammate[]>('/spa/teammates'),
  teammate: (id: string) => getJSON<TeammateDetail>(`/spa/teammates/${encodeURIComponent(id)}`),
  newTeammate: (fields: { name: string; agent: string; brief: string; schedule: string; adopt: string }) =>
    form<Teammate>('/spa/teammates', fields),
  updateTeammate: (id: string, fields: { name: string; agent: string; brief: string }) =>
    form<Teammate>(`/spa/teammates/${encodeURIComponent(id)}`, fields),
  // Correct what the teammate remembers (the whole text).
  teammateNotes: (id: string, notes: string) =>
    form<Teammate>(`/spa/teammates/${encodeURIComponent(id)}/notes`, { notes }),
  // A shorter version of the notes to look over; nothing is saved.
  shortenNotes: (id: string, notes: string) =>
    form<{ notes: string; before: number; after: number }>(
      `/spa/teammates/${encodeURIComponent(id)}/notes/shorten`,
      { notes },
    ),
  // What belongs in its chat besides the conversation: reports and questions.
  teammateFeed: (id: string) =>
    getJSON<{ events: ChatEvent[] }>(`/spa/teammates/${encodeURIComponent(id)}/feed`),
  answerRequest: (id: string, requestId: string, decision: 'approve' | 'decline', note: string) =>
    form<TeammateRequest>(
      `/spa/teammates/${encodeURIComponent(id)}/requests/${encodeURIComponent(requestId)}`,
      {
        decision,
        note,
      },
    ),
  teammateAutomation: (id: string, name: string, attach: boolean) =>
    form<Teammate>(`/spa/teammates/${encodeURIComponent(id)}/automations`, {
      name,
      attach: attach ? 'true' : 'false',
    }),
  deleteTeammate: async (id: string): Promise<void> => {
    const url = `/spa/teammates/${encodeURIComponent(id)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  parseSchedule: (expr: string) =>
    getJSON<{ ok: boolean; cron: string; human: string; error: string }>(
      `/spa/schedules/parse?expr=${encodeURIComponent(expr)}`,
    ),

  projects: () => getJSON<ProjectSummary[]>('/spa/projects'),
  projectDetail: (id: string) => getJSON<ProjectDetail>(`/spa/projects/${encodeURIComponent(id)}`),
  newProject: (name: string, description = '', dailySummary = false) =>
    form<ProjectSummary>('/spa/projects', { name, description, daily_summary: dailySummary ? 'true' : '' }),
  summariseProject: (id: string) => form<RunRecord>(`/spa/projects/${encodeURIComponent(id)}/summarise`, {}),
  setDailySummary: (id: string, enabled: boolean) =>
    form<{ daily_summary: string | null }>(`/spa/projects/${encodeURIComponent(id)}/daily-summary`, {
      enabled: enabled ? 'true' : 'false',
    }),
  saveProject: (
    id: string,
    fields: { name: string; description?: string; instructions?: string; work_dir?: string },
  ) =>
    form<ProjectSummary>(`/spa/projects/${encodeURIComponent(id)}`, {
      name: fields.name,
      description: fields.description ?? '',
      instructions: fields.instructions ?? '',
      work_dir: fields.work_dir ?? '',
    }),
  deleteProject: async (id: string): Promise<void> => {
    const url = `/spa/projects/${encodeURIComponent(id)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  addMemory: (projectId: string, text: string) =>
    form<ProjectMemory>(`/spa/projects/${encodeURIComponent(projectId)}/memory`, { text }),
  deleteMemory: async (projectId: string, entryId: string): Promise<void> => {
    const url = `/spa/projects/${encodeURIComponent(projectId)}/memory/${encodeURIComponent(entryId)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },

  library: () => getJSON<LibraryItem[]>('/spa/library'),
  uploadFiles: async (projectId: string, files: FileList | File[]): Promise<ProjectFile[]> => {
    const body = new FormData()
    for (const f of Array.from(files)) body.append('files', f)
    const url = `/spa/projects/${encodeURIComponent(projectId)}/files`
    const r = await fetch(url, {
      method: 'POST',
      body, // browser sets multipart Content-Type + boundary
    })
    if (!r.ok) await raiseFor(r, url)
    return r.json() as Promise<ProjectFile[]>
  },
  deleteFile: async (projectId: string, name: string): Promise<void> => {
    const url = `/spa/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(name)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },

  newSchedule: (fields: {
    name: string
    agent: string
    cron?: string
    task?: string
    project_id?: string
    run_at?: string
    verify?: boolean
    delta?: boolean
    alert?: string
  }) => {
    const body: Record<string, string> = {
      name: fields.name,
      agent: fields.agent,
      cron: fields.cron ?? '',
      task: fields.task ?? '',
      verify: fields.verify ? 'true' : '',
      delta: fields.delta ? 'true' : '',
      alert: fields.alert ?? '',
    }
    if (fields.project_id) body.project_id = fields.project_id // omit → standalone
    if (fields.run_at) body.run_at = fields.run_at // present → one-shot
    return form<ScheduleRecord>('/spa/schedules', body)
  },
  updateSchedule: (
    name: string,
    fields: {
      agent: string
      task?: string
      cron?: string
      run_at?: string
      verify?: boolean
      delta?: boolean
      alert?: string
    },
  ) => {
    const body: Record<string, string> = {
      agent: fields.agent,
      task: fields.task ?? '',
      cron: fields.cron ?? '',
    }
    if (fields.run_at) body.run_at = fields.run_at // present → one-shot
    // Only send the flags when the caller set them (absent = leave unchanged).
    if (fields.verify !== undefined) body.verify = fields.verify ? 'true' : 'false'
    if (fields.delta !== undefined) body.delta = fields.delta ? 'true' : 'false'
    if (fields.alert !== undefined) body.alert = fields.alert // '' clears the bar
    return form<ScheduleRecord>(`/spa/schedules/${encodeURIComponent(name)}`, body)
  },
  // Saving reports to OneDrive: is it available, and is every delivered
  // report saved without being asked.
  filing: () => getJSON<FilingState>('/spa/filing'),
  setFilingAuto: (auto: boolean) => form<FilingState>('/spa/filing', { auto: auto ? 'true' : 'false' }),
  // The OneDrive folder reports are saved in, e.g. "Documents/bran".
  setFilingRoot: (root: string) => form<FilingState>('/spa/filing', { root }),
  // Save a project's files to OneDrive: those named, or all of them.
  saveProjectFiles: (projectId: string, names: string[] = []) =>
    form<{ folder: string; files: string[] }>(
      `/spa/projects/${encodeURIComponent(projectId)}/files/save-to-onedrive`,
      { names: names.join('\n') },
    ),
  fileRun: (id: string) => form<{ status: string }>(`/spa/runs/${encodeURIComponent(id)}/file`, {}),
  // Today's calendar and what is waiting in the mail.
  diary: () => getJSON<Diary>('/spa/diary'),
  refreshDiary: () => form<Diary>('/spa/diary/refresh', {}),
  // What wakes an automation between its scheduled runs.
  watches: (name: string) =>
    getJSON<{ watches: Watch[]; feeds: string[]; every_minutes: number }>(
      `/spa/schedules/${encodeURIComponent(name)}/watches`,
    ),
  newWatch: (name: string, feed: string, words: string) =>
    form<Watch>(`/spa/schedules/${encodeURIComponent(name)}/watches`, { feed, words }),
  deleteWatch: async (id: string): Promise<void> => {
    const url = `/spa/watches/${encodeURIComponent(id)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  deleteSchedule: async (name: string): Promise<void> => {
    const url = `/spa/schedules/${encodeURIComponent(name)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  // The run an automation missed is not wanted: stop listing it.
  dismissMissed: (name: string) =>
    form<ScheduleRecord>(`/spa/schedules/${encodeURIComponent(name)}/dismiss-missed`, {}),
  setScheduleEnabled: (name: string, enabled: boolean) =>
    form<ScheduleRecord>(`/spa/schedules/${encodeURIComponent(name)}/enabled`, {
      enabled: enabled ? 'true' : 'false',
    }),
  uploadAttachments: async (files: File[]): Promise<Attachment[]> => {
    const body = new FormData()
    for (const f of files) body.append('files', f)
    const r = await fetch('/spa/uploads', { method: 'POST', body })
    if (!r.ok) await raiseFor(r, '/spa/uploads')
    return r.json() as Promise<Attachment[]>
  },

  notifications: () => getJSON<NotifyState>('/spa/notifications'),
  saveNotifications: (changes: Partial<NotifyRules>) =>
    form<NotifyState>('/spa/notifications', { rules: JSON.stringify(changes) }),
  testNotification: () => form<{ sent: boolean }>('/spa/notifications/test', {}),
  settings: () => getJSON<{ user_instructions: string }>('/spa/settings'),
  saveSettings: (fields: { user_instructions: string }) =>
    form<{ user_instructions: string }>('/spa/settings', fields),

  chats: (projectId?: string | null, archived = false) => {
    const p = new URLSearchParams()
    if (projectId) p.set('project_id', projectId)
    if (archived) p.set('archived', 'true')
    const qs = p.toString()
    return getJSON<ChatSummary[]>(`/spa/chats${qs ? '?' + qs : ''}`)
  },
  archiveChat: (id: string, archived: boolean) =>
    form<ChatSummary>(`/spa/chats/${encodeURIComponent(id)}/archive`, {
      archived: archived ? 'true' : 'false',
    }),
  draftSchedule: (text: string) => form<RunnerDraft>('/spa/schedules/draft', { text }),
  deleteRun: async (id: string): Promise<void> => {
    const url = `/spa/runs/${encodeURIComponent(id)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  deleteRuns: (ids: string[]) =>
    form<{ deleted: number; skipped: number }>('/spa/runs/delete', { ids: ids.join(',') }),
  chat: (id: string) => getJSON<ChatSummary>(`/spa/chats/${encodeURIComponent(id)}`),
  renameChat: (id: string, title: string) =>
    form<{ chat_id: string; title: string }>(`/spa/chats/${encodeURIComponent(id)}/rename`, { title }),
  moveChat: (id: string, projectId: string | null) =>
    form<{ chat_id: string; project_id: string | null }>(`/spa/chats/${encodeURIComponent(id)}/move`, {
      project_id: projectId ?? '',
    }),
  // The turn still being answered in a chat (the page was left mid-reply).
  chatLive: (id: string) =>
    getJSON<{ run_id: string | null; task: string }>(`/spa/chats/${encodeURIComponent(id)}/live`),
  chatSources: (id: string) => getJSON<SourceRef[]>(`/spa/chats/${encodeURIComponent(id)}/sources`),
  runSources: (id: string) => getJSON<SourceRef[]>(`/spa/runs/${encodeURIComponent(id)}/sources`),
  deleteChat: async (id: string): Promise<void> => {
    const url = `/spa/chats/${encodeURIComponent(id)}`
    const r = await fetch(url, { method: 'DELETE' })
    if (!r.ok) await raiseFor(r, url)
  },
  // What to offer under the answer just given: replies to the question it
  // ends on, else suggested next questions ([] when off).
  followups: (prompt: string, answer: string) =>
    form<{ kind?: 'replies' | 'questions'; suggestions: string[] }>('/spa/followups', { prompt, answer }),
  chatFeedback: (id: string) =>
    getJSON<Record<string, number>>(`/spa/chats/${encodeURIComponent(id)}/feedback`),
  rateAnswer: (
    id: string,
    fields: { key: string; rating: number; prompt: string; answer: string; agent: string },
  ) =>
    form<{ key: string; rating: number }>(`/spa/chats/${encodeURIComponent(id)}/feedback`, {
      key: fields.key,
      rating: String(fields.rating),
      prompt: fields.prompt,
      answer: fields.answer,
      agent: fields.agent,
    }),
  history: (id: string) =>
    getJSON<{ session_id: string; events: ChatEvent[] }>(`/spa/chats/${encodeURIComponent(id)}/history`),
}

/**
 * POST a prompt and yield unified ChatEvents as they stream in over SSE.
 * Parses the `data: {...}\n\n` frames; the terminal `{type:'done'}` ends it.
 * The first event names the run. Aborting the signal only stops the reading:
 * the turn carries on at the server (stopping it is `api.cancelRun`).
 */
export async function* streamChat(
  fields: Record<string, string>,
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const body = new URLSearchParams()
  for (const [k, v] of Object.entries(fields)) if (v) body.set(k, v)

  const resp = await fetch('/spa/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
    signal,
  })
  if (!resp.ok) await raiseFor(resp, '/spa/chat/stream')
  if (!resp.body) throw new Error('Streaming unavailable (no response body)')
  yield* readSSE(resp)
}

/**
 * Watch a background run execute: GET its live SSE stream (full replay first,
 * then live). Ends with {type:'done'} — immediately if the run already
 * finished, in which case the caller falls back to the stored transcript.
 */
export async function* streamRunEvents(runId: string, signal?: AbortSignal): AsyncGenerator<ChatEvent> {
  const url = `/spa/runs/${encodeURIComponent(runId)}/stream`
  const resp = await fetch(url, { signal })
  if (!resp.ok) await raiseFor(resp, url)
  if (!resp.body) throw new Error('Streaming unavailable (no response body)')
  yield* readSSE(resp)
}

/** Parse `data: {...}\n\n` SSE frames off a streaming response body. */
async function* readSSE(resp: Response): AsyncGenerator<ChatEvent> {
  const reader = resp.body!.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  // finally: consumers `break` out of this generator on {type:'done'}, which
  // ends execution at the suspended yield — without an explicit cancel the
  // response body (and the server's connection) stays open until GC.
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let sep: number
      while ((sep = buffer.indexOf('\n\n')) !== -1) {
        const rawEvent = buffer.slice(0, sep)
        buffer = buffer.slice(sep + 2)
        for (const line of rawEvent.split('\n')) {
          if (!line.startsWith('data:')) continue
          const payload = line.slice(5).trim()
          if (!payload) continue
          try {
            yield JSON.parse(payload) as ChatEvent
          } catch {
            // ignore malformed frames
          }
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
