<script lang="ts">
  // "Your day" on Today: today's calendar and what is waiting in the mail,
  // each with something to kick off. The data is the diary (GET /spa/diary):
  // the inbox agent's answer to a fixed question, refreshed a few times a day
  // and on request. Every action opens a chat with the inbox agent and sends
  // the request, so its answer (or the draft it wrote) is one tap away.
  import { api } from '../lib/api'
  import { errorText } from '../lib/errors'
  import { navigate } from '../lib/router.svelte'
  import { onReturn } from '../lib/refresh'
  import { localClock } from '../lib/time'
  import { toast } from '../lib/toast.svelte'
  import Icon from './Icon.svelte'
  import type { Diary, DiaryEvent, DiaryReminder } from '../lib/types'

  let diary = $state<Diary | null>(null)
  let now = $state(new Date())

  let seq = 0
  async function load() {
    const mine = ++seq
    try {
      const d = await api.diary()
      if (mine === seq) diary = d
    } catch {
      /* Today is complete without it */
    }
  }
  $effect(() => {
    void load()
  })
  $effect(() => onReturn(() => void load()))
  // While a refresh runs, look again every few seconds; otherwise just keep
  // the clock honest so "now" and "earlier" stay right.
  $effect(() => {
    const t = setInterval(
      () => {
        now = new Date()
        if (diary?.running) void load()
      },
      diary?.running ? 4000 : 60_000,
    )
    return () => clearInterval(t)
  })

  async function refresh() {
    if (!diary || diary.running) return
    try {
      diary = await api.refreshDiary()
    } catch (e) {
      toast(errorText(e), 'err')
    }
  }

  // Ask the inbox agent, in a new chat, and send it straight away.
  function ask(prompt: string) {
    if (!diary) return
    navigate('/chat?agent=' + encodeURIComponent(diary.agent) + '&prompt=' + encodeURIComponent(prompt))
  }
  const prepare = (e: DiaryEvent) =>
    ask(
      `What do I need to know for "${e.title}"${e.all_day ? ' today' : ` at ${e.start} today`}? ` +
        'Check my mail for anything related, and tell me who is involved and what I need to bring or decide.',
    )
  const act = (r: DiaryReminder) =>
    ask(
      r.kind === 'reply'
        ? `Draft a reply for this: ${r.title}${r.who ? ` (${r.who})` : ''}. ` +
            'Read the thread first. Then tell me who the draft is to and how it opens.'
        : `Tell me more about this, and what I need to do: ${r.title}${r.who ? ` (${r.who})` : ''}.`,
    )

  const clock = $derived(
    `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`,
  )
  // Where an event stands against the clock: over, on now, or still to come.
  const when = (e: DiaryEvent): 'past' | 'now' | 'next' => {
    if (e.all_day) return 'next'
    if (e.end && e.end <= clock) return 'past'
    if (!e.end && e.start < clock) return 'past'
    return e.start <= clock ? 'now' : 'next'
  }
  const empty = $derived(!!diary && !diary.stale && !diary.events.length && !diary.reminders.length)
</script>

{#if diary?.enabled}
  <section class="day card" aria-label="Your day">
    <header class="day-head">
      <h2 class="day-title">Your day</h2>
      {#if diary.running}
        <span class="day-meta">Reading your calendar and mail…</span>
      {:else if diary.fetched_at && !diary.stale}
        <span class="day-meta">As of {localClock(diary.fetched_at)}</span>
      {/if}
      <button
        class="btn-icon ml-auto"
        title="Read my calendar and mail again"
        aria-label="Refresh your day"
        disabled={diary.running}
        onclick={refresh}><Icon name="refresh" size={14} /></button
      >
    </header>

    {#if diary.stale}
      {#if !diary.running}
        <p class="day-note">
          {diary.fetched_at
            ? 'This is from an earlier day.'
            : 'See today’s calendar and what is waiting in your mail, here.'}
        </p>
        <button class="btn-outline btn-sm" onclick={refresh}>
          <Icon name="calendar" size={13} />{diary.fetched_at ? 'Get today’s' : 'Set up my day'}
        </button>
      {/if}
    {:else}
      {#if diary.events.length}
        <ul class="events">
          {#each diary.events as e, i (i)}
            <li>
              <button class="event {when(e)}" onclick={() => prepare(e)} title="Prepare me for this">
                <span class="e-time">{e.all_day ? 'All day' : e.start}</span>
                <span class="e-body">
                  <span class="e-title">{e.title}</span>
                  {#if e.where || when(e) === 'now'}
                    <span class="e-where">
                      {#if when(e) === 'now'}<span class="e-now">Now</span>{/if}{e.where}
                    </span>
                  {/if}
                </span>
                <Icon name="chevron-right" size={14} />
              </button>
            </li>
          {/each}
        </ul>
      {:else if !empty}
        <p class="day-note">Nothing in your calendar today.</p>
      {/if}

      {#if diary.reminders.length}
        <div class="label-cap rem-label">Needs you</div>
        <ul class="reminders">
          {#each diary.reminders as r, i (i)}
            <li class="reminder">
              <div class="r-body">
                <span class="r-title">{r.title}</span>
                {#if r.detail || r.who}
                  <span class="r-detail">{[r.who, r.detail].filter(Boolean).join(' · ')}</span>
                {/if}
              </div>
              <button class="btn-outline btn-sm r-act" onclick={() => act(r)}>
                {r.kind === 'reply' ? 'Draft a reply' : 'Look into it'}
              </button>
            </li>
          {/each}
        </ul>
      {/if}

      {#if empty}
        <p class="day-note">A clear day: nothing in your calendar and nothing waiting on you.</p>
      {/if}
    {/if}

    {#if diary.error && !diary.running}
      <p class="day-note day-err">{diary.error}</p>
    {/if}

    <footer class="day-foot">
      <button class="btn-ghost btn-sm" onclick={() => ask('What does the rest of my week look like?')}>
        The week ahead
      </button>
      <button
        class="btn-ghost btn-sm"
        onclick={() => ask('What is new in my inbox since yesterday that I should read?')}
      >
        What’s new in my mail
      </button>
      <button
        class="btn-ghost btn-sm"
        onclick={() => navigate('/chat?agent=' + encodeURIComponent(diary!.agent))}
      >
        Ask something else
      </button>
    </footer>
  </section>
{/if}

<style>
  .day {
    padding: 14px 16px 10px;
  }
  .day-head {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 6px;
  }
  .day-title {
    margin: 0;
    font-size: 15px;
    font-weight: 600;
    color: var(--fg-bright);
  }
  .day-meta {
    font-size: 12px;
    color: var(--muted);
  }
  .day-note {
    margin: 4px 0 10px;
    font-size: 13px;
    line-height: 1.5;
    color: var(--fg-dim);
  }
  .day-err {
    color: var(--red);
  }
  .events,
  .reminders {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .event {
    display: flex;
    align-items: center;
    gap: 12px;
    width: 100%;
    min-height: 44px;
    padding: 7px 0;
    border: 0;
    background: none;
    color: var(--muted);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .events li + li .event {
    border-top: 1px solid var(--border);
  }
  .e-time {
    flex: none;
    width: 52px;
    font-size: 14px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--fg-bright);
  }
  .e-body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .e-title {
    font-size: 15px;
    line-height: 1.35;
    color: var(--fg-bright);
  }
  .e-where {
    font-size: 12px;
    color: var(--muted);
  }
  .e-now {
    margin-right: 6px;
    font-weight: 600;
    color: var(--accent-soft);
  }
  .event.past .e-time,
  .event.past .e-title {
    color: var(--muted);
    font-weight: 400;
  }
  .event:hover .e-title {
    color: var(--accent-soft);
  }
  .rem-label {
    margin: 12px 0 2px;
  }
  .reminder {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 0;
  }
  .reminder + .reminder {
    border-top: 1px solid var(--border);
  }
  .r-body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .r-title {
    font-size: 14px;
    line-height: 1.4;
    font-weight: 500;
    color: var(--fg-bright);
  }
  .r-detail {
    font-size: 12px;
    line-height: 1.45;
    color: var(--muted);
  }
  .r-act {
    flex: none;
  }
  .day-foot {
    display: flex;
    flex-wrap: wrap;
    gap: 2px;
    margin: 10px -8px 0;
    padding-top: 8px;
    border-top: 1px solid var(--border);
  }
</style>
