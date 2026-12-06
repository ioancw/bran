<script lang="ts">
  // Today: the assistant's home surface — what happened and what's coming.
  // Stitches the fleet together at a glance: failures needing attention,
  // today's deliveries (with unread markers), upcoming runner fires with live
  // countdowns, and a one-line activity tally. Composes the existing
  // /spa/runs + /spa/schedules data; no dedicated backend endpoint.
  import { onReturn } from '../lib/refresh'
  import { api } from '../lib/api'
  import { href, link, navigate } from '../lib/router.svelte'
  import { excerpt, splitHeadline } from '../lib/reading'
  import { outline } from '../lib/briefing'
  import { relativeTime, localDateTime, localClock, countdown, fmtCost } from '../lib/time'
  import { isAlertResult, isSuperseded, verifyBadge } from '../lib/verification'
  import { sourceLabel, sourceHint } from '../lib/labels'
  import { confirmDialog } from '../lib/confirm.svelte'
  import { toast } from '../lib/toast.svelte'
  import { errorText } from '../lib/errors'
  import Page from '../components/Page.svelte'
  import Icon from '../components/Icon.svelte'
  import ErrorBanner from '../components/ErrorBanner.svelte'
  import Skeleton from '../components/Skeleton.svelte'
  import EmptyState from '../components/EmptyState.svelte'
  import HealthStrip from '../components/HealthStrip.svelte'
  import DayCard from '../components/DayCard.svelte'
  import type { HealthSnapshot, RunRecord, ScheduleRecord } from '../lib/types'

  let runs = $state<RunRecord[]>([])
  let health = $state<HealthSnapshot | null>(null)
  let schedules = $state<ScheduleRecord[]>([])
  let loaded = $state(false)
  let error = $state<string | null>(null)

  // A slow tick keeps the countdowns honest while the page sits open.
  let now = $state(Date.now())
  $effect(() => {
    const t = setInterval(() => (now = Date.now()), 30_000)
    return () => clearInterval(t)
  })

  const isToday = (iso: string) => {
    const d = new Date(iso)
    const n = new Date(now)
    return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate()
  }

  const runnerFor = (r: RunRecord): ScheduleRecord | null =>
    r.schedule_id ? (schedules.find((s) => s.id === r.schedule_id) ?? null) : null
  const titleFor = (r: RunRecord): string => runnerFor(r)?.name ?? r.agent

  // --- Sections -------------------------------------------------------------
  // Superseded = a failed-review run whose corrected attempt is also in the
  // list; show only the version worth reading.
  const outputs = $derived(
    runs.filter(
      (r) =>
        r.status === 'completed' && (r.result ?? '').trim() && !isSuperseded(r) && r.source !== 'subagent',
    ),
  )
  // Deliveries: today's outputs; quiet mornings fall back to the latest few so
  // the page never opens onto a void.
  const todays = $derived(outputs.filter((r) => isToday(r.started_at)))
  const deliveries = $derived(todays.length ? todays : outputs.slice(0, 3))
  // The newest one is the page's lead: its headline, its top line and the
  // bold opening of each bullet, so opening the app is reading the briefing.
  // A short note written when a watch woke an automation is news, but it is
  // not the day's report: it is listed, and the report keeps the lead.
  const woken = (r: RunRecord) => (r.task ?? '').includes('## What woke you')
  const lead = $derived(deliveries.find((r) => !woken(r)) ?? deliveries[0] ?? null)
  const leadOutline = $derived(lead ? outline(lead.result ?? '') : null)
  const leadHeadline = $derived(lead ? splitHeadline(lead.result ?? '').headline : null)
  const rest = $derived(deliveries.filter((r) => r.id !== lead?.id))
  const restLabel = $derived(todays.length ? 'Also today' : 'Before that')

  // Failures from the last 48h are "needs attention" — older ones are history.
  const attention = $derived(
    runs
      .filter((r) => r.status === 'failed' && now - new Date(r.started_at).getTime() < 48 * 3600_000)
      .slice(0, 5),
  )

  const upcoming = $derived(
    schedules
      .filter((s) => s.enabled && s.next_run)
      .sort((a, b) => (a.next_run! < b.next_run! ? -1 : 1))
      .slice(0, 5),
  )

  const stats = $derived.by(() => {
    const t = runs.filter((r) => isToday(r.started_at))
    return {
      completed: t.filter((r) => r.status === 'completed').length,
      failed: t.filter((r) => r.status === 'failed').length,
      running: t.filter((r) => r.status === 'running' || r.status === 'pending').length,
      cost: t.reduce((sum, r) => sum + (r.total_cost_usd ?? 0), 0),
    }
  })

  // Automations that were due and did not run: the computer was off or
  // asleep. Each stays here until it next runs.
  const missed = $derived(schedules.filter((s) => s.enabled && s.missed_at))

  // "I don't want that one run": it leaves the list; the next miss returns.
  async function dismissMissed(s: ScheduleRecord) {
    const before = schedules
    schedules = schedules.map((x) => (x.id === s.id ? { ...x, missed_at: null } : x))
    try {
      await api.dismissMissed(s.name)
    } catch (e) {
      schedules = before
      toast(errorText(e), 'err')
    }
  }

  let starting = $state<string | null>(null)
  async function runMissed(s: ScheduleRecord) {
    if (starting) return
    starting = s.id
    try {
      const r = await api.newRun(s.agent, s.task || `Run ${s.agent}`, { schedule_id: s.id })
      navigate('/runs/' + r.id)
    } catch (e) {
      toast(errorText(e), 'err')
    } finally {
      starting = null
    }
  }

  const dateLabel = $derived(
    new Date(now).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }),
  )

  async function load() {
    error = null // clear a stale banner so a recovered refresh shows clean
    try {
      ;[runs, schedules] = await Promise.all([
        // Sub-agent steps belong to the run that started them; counted on
        // their own they turn two briefs into "56 done".
        api.runs({ limit: 200, exclude_chats: true, exclude_subagents: true }),
        api.schedules(),
      ])
    } catch (e) {
      error = String(e)
    } finally {
      loaded = true
    }
    // The health strip is best-effort: the page is complete without it.
    try {
      health = await api.health()
    } catch {
      /* keep whatever we had */
    }
  }
  $effect(() => {
    void load()
  })
  $effect(() => onReturn(() => void load()))

  let clearing = $state(false)
  async function clearFailures() {
    const ids = attention.map((r) => r.id)
    if (!ids.length || clearing) return
    const ok = await confirmDialog(
      `Delete ${ids.length} failed ${ids.length === 1 ? 'run' : 'runs'}? They disappear from Runs. Nothing else is affected.`,
      'Delete runs',
    )
    if (!ok) return
    clearing = true
    try {
      const res = await api.deleteRuns(ids)
      toast(`Deleted ${res.deleted} ${res.deleted === 1 ? 'run' : 'runs'}`, 'ok')
      await load()
    } catch (e) {
      toast(errorText(e), 'err')
    } finally {
      clearing = false
    }
  }
</script>

<Page title="Today">
  {#snippet subtitle()}<span class="today-date">{dateLabel}</span>{/snippet}

  {#if error}<ErrorBanner {error} onretry={load} />{/if}
  {#if !loaded}
    <Skeleton rows={5} />
  {:else if !runs.length && !schedules.length}
    <EmptyState
      title="Nothing here yet"
      hint="Once your agents start working, this page becomes their morning report: deliveries, failures, and what's coming up."
      icon="calendar"
    >
      <a href={href('/runners')} use:link class="btn-primary"
        ><Icon name="plus" size={14} />Create an automation</a
      >
      <a href={href('/chat')} use:link class="btn-outline">Start a chat</a>
    </EmptyState>
  {:else}
    <HealthStrip {health} />
    <div class="grid grid-cols-3 gap-6">
      <!-- Main column: attention + deliveries -->
      <div class="col-span-2 space-y-6">
        {#if attention.length || missed.length}
          <section>
            <div class="sec-head">
              <span class="label-cap sec-alert"><Icon name="alert-circle" size={13} />Needs attention</span>
              {#if attention.length}
                <button class="btn-ghost btn-sm ml-auto" disabled={clearing} onclick={clearFailures}>
                  <Icon name="trash" size={13} />{clearing ? 'Clearing…' : 'Clear'}
                </button>
              {/if}
            </div>
            <div class="space-y-2">
              {#each missed as s (s.id)}
                <div class="att missed card">
                  <a href={href('/runners/' + encodeURIComponent(s.name))} use:link class="att-title"
                    >{s.name}</a
                  >
                  <span class="pill warn">Did not run</span>
                  <span class="att-actions ml-auto">
                    <button
                      class="btn-ghost btn-sm"
                      disabled={!!starting}
                      title="Don't run it; remove this notice"
                      onclick={() => dismissMissed(s)}>Dismiss</button
                    >
                    <button class="btn-outline btn-sm" disabled={!!starting} onclick={() => runMissed(s)}>
                      <Icon name="play" size={12} />{starting === s.id ? 'Starting…' : 'Run now'}
                    </button>
                  </span>
                  <span class="att-note"
                    >It was due {localDateTime(s.missed_at!)}, when bran was not running. Nothing has run
                    since.</span
                  >
                </div>
              {/each}
              {#each attention as r (r.id)}
                <a href={href('/runs/' + r.id)} use:link class="att card">
                  <span class="att-title">{titleFor(r)}</span>
                  <span class="src src-{r.source}" title={sourceHint(r.source)}>{sourceLabel(r.source)}</span>
                  <span class="ml-auto meta">{relativeTime(r.started_at)}</span>
                  <span class="att-err" title={r.error ?? ''}
                    >{r.error_summary?.title ?? r.error ?? 'Failed with no error message'}</span
                  >
                </a>
              {/each}
            </div>
          </section>
        {/if}

        <DayCard />

        {#if lead}
          {@const badge = verifyBadge(lead)}
          <a href={href('/read/' + lead.id)} use:link class="lead card">
            <div class="lead-kicker">
              {#if !lead.read_at}<span class="dot accent" title="Unread"></span>{/if}
              <span class="lead-name">{titleFor(lead)}</span>
              <span title={localDateTime(lead.started_at)}>{relativeTime(lead.started_at)}</span>
              {#if isAlertResult(lead)}<span class="pill err" title="This run crossed its alert bar"
                  ><Icon name="alert-triangle" size={12} />Alert</span
                >{/if}
              {#if badge?.tone === 'warn'}<span class="pill warn" title={badge.hint}>{badge.label}</span>{/if}
            </div>
            {#if leadHeadline}<h2 class="lead-headline">{leadHeadline}</h2>{/if}
            {#if leadOutline}
              {#if leadOutline.lede}<p class="lead-lede">{leadOutline.lede}</p>{/if}
              <div class="lead-secs">
                {#each leadOutline.sections as sec (sec.title)}
                  <div class="lead-sec">
                    <div class="lead-sec-name">{sec.title}</div>
                    <ul>
                      {#each sec.points as p, i (i)}<li>{p}</li>{/each}
                    </ul>
                  </div>
                {/each}
              </div>
            {:else}
              <p class="lead-lede">{excerpt(lead.result ?? '', 420)}</p>
            {/if}
            <span class="lead-more">Read it in full<Icon name="arrow-right" size={13} /></span>
          </a>
        {:else}
          <p class="quiet">
            Nothing delivered yet. <a href={href('/runners')} use:link>Create an automation</a> to change that.
          </p>
        {/if}

        {#if rest.length}
          <section>
            <div class="sec-head">
              <span class="label-cap">{restLabel}</span>
              <a href={href('/outputs')} use:link class="ml-auto sec-more tap"
                >All outputs<Icon name="arrow-right" size={13} /></a
              >
            </div>
            <div class="rest-list card">
              {#each rest as r (r.id)}
                <a href={href('/read/' + r.id)} use:link class="rest-row">
                  {#if !r.read_at}<span class="dot accent" title="Unread"></span>{/if}
                  <span class="rest-title">{splitHeadline(r.result ?? '').headline ?? titleFor(r)}</span>
                  {#if isAlertResult(r)}<span class="pill err" title="This run crossed its alert bar"
                      ><Icon name="alert-triangle" size={12} />Alert</span
                    >{/if}
                  {#if woken(r)}<span
                      class="pill accent"
                      title="Written when news it was watching for appeared">News</span
                    >{/if}
                  <span class="meta" title={localDateTime(r.started_at)}
                    >{titleFor(r)} · {relativeTime(r.started_at)}</span
                  >
                </a>
              {/each}
            </div>
          </section>
        {:else if lead}
          <a href={href('/outputs')} use:link class="sec-more tap"
            >All outputs<Icon name="arrow-right" size={13} /></a
          >
        {/if}
      </div>

      <!-- Right rail: coming up + today's tally -->
      <aside class="col-span-1 space-y-4">
        <div class="card">
          <div class="label-cap" style="margin-bottom: 8px;">Coming up</div>
          {#if upcoming.length}
            <div class="up-list">
              {#each upcoming as s (s.id)}
                <a href={href('/runners/' + encodeURIComponent(s.name))} use:link class="up-row">
                  <span class="up-name">{s.name}</span>
                  <span class="up-when">{countdown(s.next_run!, now)}</span>
                  <span class="up-meta">{s.agent} · {localClock(s.next_run!)}</span>
                </a>
              {/each}
            </div>
          {:else}
            <p class="quiet">Nothing scheduled.</p>
          {/if}
        </div>

        <div class="card-quiet">
          <div class="label-cap" style="margin-bottom: 10px;">Today's activity</div>
          <p class="tally-line">
            <span>{stats.completed} done</span>
            <span class:bad={stats.failed > 0}>{stats.failed} failed</span>
            <span>{stats.running} running</span>
          </p>
          <!-- The spend figures come from the server and include chats, so they
               agree with the strip at the top of the page. -->
          <p class="tally-line spend">
            <span>{fmtCost(health ? health.spend.today.cost : stats.cost)} today</span>
            {#if health}
              <span>${health.spend.week.cost.toFixed(2)} in 7 days</span>
              <span>${health.spend.month.cost.toFixed(2)} in 30 days</span>
            {/if}
          </p>
          <a href={href('/runs')} use:link class="sec-more tap" style="margin-top: 10px;"
            >Activity log<Icon name="arrow-right" size={13} /></a
          >
        </div>
      </aside>
    </div>
  {/if}
</Page>

<style>
  .sec-head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 10px;
  }
  .sec-alert {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--red);
  }
  .sec-more {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    text-decoration: none;
  }
  .sec-more:hover {
    color: var(--accent-soft);
    text-decoration: none;
  }
  .meta {
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
  }
  .quiet {
    font-size: 13px;
    color: var(--muted);
  }

  .att {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    padding: 10px 14px;
    text-decoration: none;
    border-color: color-mix(in srgb, var(--red) 30%, var(--border));
  }
  .att:hover {
    text-decoration: none;
  }
  .att-title {
    font-size: 13px;
    font-weight: 500;
    color: var(--fg-bright);
  }
  .att.missed {
    border-color: color-mix(in srgb, var(--amber) 35%, var(--border));
  }
  /* The day itself, set like a dateline. */
  .today-date {
    font-family: var(--font-prose);
    font-size: 19px;
    color: var(--fg);
  }
  .att-actions {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  @media (max-width: 560px) {
    /* The explanation first, then what to do about it. */
    .att-note {
      order: 2;
    }
    .att-actions {
      order: 3;
    }
  }
  .att-note {
    flex-basis: 100%;
    color: var(--fg-dim);
    font-size: 12px;
  }
  .att-err {
    flex-basis: 100%;
    color: var(--red);
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* The lead: the newest briefing, readable where it stands. */
  .lead {
    display: block;
    padding: 18px 20px 16px;
    text-decoration: none;
    color: inherit;
  }
  .lead:hover {
    text-decoration: none;
  }
  .lead-kicker {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    font-size: 12px;
    color: var(--muted);
  }
  .lead-name {
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--accent-soft);
  }
  .lead-headline {
    margin: 8px 0 0;
    font-family: var(--font-prose);
    font-size: 24px;
    line-height: 1.22;
    font-weight: 600;
    letter-spacing: -0.01em;
    color: var(--fg-bright);
    text-wrap: balance;
  }
  .lead-lede {
    margin: 10px 0 0;
    font-family: var(--font-prose);
    font-size: 17px;
    line-height: 1.6;
    color: var(--fg);
  }
  .lead-secs {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px 28px;
    margin-top: 18px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
  }
  .lead-sec-name {
    margin-bottom: 5px;
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
  }
  .lead-sec ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .lead-sec li {
    padding: 3px 0;
    font-size: 15px;
    line-height: 1.4;
    font-weight: 500;
    color: var(--fg-bright);
  }
  .lead-more {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    margin-top: 16px;
    font-size: 13px;
    font-weight: 500;
    color: var(--accent-soft);
  }
  .lead:hover .lead-more {
    color: var(--accent);
  }
  @media (max-width: 768px) {
    .lead {
      padding: 16px 16px 14px;
    }
    .lead-headline {
      font-size: 22px;
    }
    .lead-secs {
      grid-template-columns: 1fr;
      gap: 14px;
    }
  }

  .rest-list {
    padding: 2px 14px;
  }
  .rest-row {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 44px;
    padding: 9px 0;
    text-decoration: none;
  }
  .rest-row + .rest-row {
    border-top: 1px solid var(--border);
  }
  .rest-row:hover {
    text-decoration: none;
  }
  .rest-title {
    flex: 1;
    min-width: 0;
    font-size: 14px;
    font-weight: 500;
    color: var(--fg-bright);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rest-row:hover .rest-title {
    color: var(--accent-soft);
  }

  .up-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .up-row {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 2px 8px;
    text-decoration: none;
    padding: 6px 8px;
    margin: 0 -8px;
    border-radius: var(--radius);
    transition: background var(--dur-1) var(--transition);
  }
  .up-row:hover {
    background: var(--surface2);
    text-decoration: none;
  }
  .up-name {
    font-size: 13px;
    font-weight: 500;
    color: var(--fg-bright);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .up-when {
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .up-meta {
    grid-column: 1 / -1;
    font-size: 12px;
    color: var(--muted);
  }

  /* Counts and spend are housekeeping: one quiet line each. */
  .tally-line {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 14px;
    margin: 0;
    font-size: 13px;
    line-height: 1.7;
    color: var(--fg-dim);
    font-family: var(--font-ui);
    font-variant-numeric: tabular-nums;
  }
  .tally-line.spend {
    color: var(--muted);
  }
  .tally-line .bad {
    color: var(--red);
    font-weight: 600;
  }
</style>
