<script lang="ts">
  import { onReturn } from './lib/refresh'
  import { router } from './lib/router.svelte'
  import { installCodeCopyHandler } from './lib/copy-code'
  import { installTableSort } from './lib/sort-tables'
  import { api } from './lib/api'
  import { authState, clearAuthError } from './lib/auth.svelte'
  import { setScope, workspace } from './lib/workspace.svelte'
  import { isSuperseded } from './lib/verification'
  import type { HealthSnapshot, RunRecord, Teammate } from './lib/types'
  import Sidebar from './components/Sidebar.svelte'
  import TabBar from './components/TabBar.svelte'
  import ConfirmHost from './components/ConfirmHost.svelte'
  import CommandPalette from './components/CommandPalette.svelte'
  import CitePopover from './components/CitePopover.svelte'
  import EmptyState from './components/EmptyState.svelte'
  import Toasts from './components/Toasts.svelte'
  import Today from './pages/Today.svelte'
  import Chat from './pages/Chat.svelte'
  import Recents from './pages/Recents.svelte'
  import Runs from './pages/Runs.svelte'
  import Outputs from './pages/Outputs.svelte'
  import Artifacts from './pages/Artifacts.svelte'
  import Teammates from './pages/Teammates.svelte'
  import RunDetail from './pages/RunDetail.svelte'
  import Reader from './pages/Reader.svelte'
  import Agents from './pages/Agents.svelte'
  import AgentDetail from './pages/AgentDetail.svelte'
  import Runners from './pages/Runners.svelte'
  import RunnerDetail from './pages/RunnerDetail.svelte'
  import Projects from './pages/Projects.svelte'
  import ProjectDetail from './pages/ProjectDetail.svelte'
  import Settings from './pages/Settings.svelte'
  import Help from './pages/Help.svelte'

  installCodeCopyHandler()
  installTableSort()

  // Nav counts (best-effort; nav still renders if these fail).
  let counts = $state<Record<string, number | null>>({
    projects: null,
    runs: null,
    outputs: null,
    agents: null,
    runners: null,
  })
  let fleetRuns = $state<RunRecord[]>([])
  // The teammates, as the sidebar lists them (state and next due come with them).
  let team = $state<Teammate[]>([])
  async function loadCounts() {
    try {
      const [agents, projects, runners, runs, totals] = await Promise.all([
        api.agents(),
        api.projects(),
        api.schedules(),
        // Sub-agent steps are part of the run that started them, not outputs
        // or runs of their own, so they stay out of the badge and the count.
        api.runs({ limit: 200, exclude_chats: true, exclude_subagents: true }),
        api.runCounts().catch(() => null),
      ])
      counts.agents = agents.length
      counts.projects = projects.length
      counts.runners = runners.length
      counts.runs = totals ? totals.runs : runs.length
      fleetRuns = runs
    } catch {
      /* leave counts null */
    }
    try {
      team = await api.teammates()
    } catch {
      /* the list simply keeps what it had */
    }
  }
  $effect(() => {
    void workspace.activityTick // re-count when a turn finishes / Outputs marks read
    void loadCounts()
  })
  // Keep the badge honest when a runner fires while the tab is backgrounded.
  $effect(() => onReturn(() => void loadCounts()))

  // The Outputs badge is an inbox count — *new deliveries since you last read
  // them* — not a total-ever. Hidden when there's nothing new; visiting
  // /outputs advances the seen marker and clears it reactively.
  const navCounts = $derived.by(() => {
    // Unread = a completed output you haven't opened yet (server read state).
    // The same test the Outputs page lists by, so the badge can reach zero.
    const fresh = fleetRuns.filter(
      (r) =>
        r.status === 'completed' &&
        (r.result ?? '').trim() &&
        !r.read_at &&
        !isSuperseded(r) &&
        r.source !== 'subagent',
    ).length
    return { ...counts, outputs: fresh > 0 ? fresh : null }
  })

  const seg = $derived(router.route.segments)

  // The sidebar's chat list follows a project only while you are in it (its
  // page, or one of its chats — those pages set the scope themselves). Any
  // other page shows every recent chat again, not the last project's.
  $effect(() => {
    const inProject = seg[0] === 'chat' || (seg[0] === 'projects' && !!seg[1])
    if (!inProject) setScope(null)
  })

  // Off-canvas sidebar on small screens; navigation closes the drawer.
  let sidebarOpen = $state(false)
  // Desktop: the rail can collapse to an icon strip (toggle button / Ctrl+B)
  // for a focused reading-writing surface. Persisted across reloads.
  let sidebarCollapsed = $state(
    typeof localStorage !== 'undefined' && localStorage.getItem('bran.sidebarCollapsed') === '1',
  )
  function toggleSidebar() {
    sidebarCollapsed = !sidebarCollapsed
    try {
      localStorage.setItem('bran.sidebarCollapsed', sidebarCollapsed ? '1' : '0')
    } catch {
      /* ignore */
    }
  }
  function onShellKeydown(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b') {
      e.preventDefault()
      toggleSidebar()
    }
    if (e.key === 'Escape' && sidebarOpen) closeDrawer()
  }
  // Drawer focus management: opening moves focus to the sidebar's primary
  // action; closing returns it to the burger — keyboard users never land in a void.
  let burgerEl = $state<HTMLButtonElement | undefined>()
  function openDrawer() {
    sidebarOpen = true
    requestAnimationFrame(() => {
      document.querySelector<HTMLElement>('.sidebar .new-chat')?.focus()
    })
  }
  function closeDrawer() {
    sidebarOpen = false
    burgerEl?.focus()
  }
  // <main> is the scroll container now (the body is fixed-height), so reset its
  // scroll to the top on navigation — what window.scrollTo used to do for us.
  let mainEl = $state<HTMLElement | undefined>()
  $effect(() => {
    void router.route.path
    sidebarOpen = false
    mainEl?.scrollTo(0, 0)
  })

  // Phones: while something is being typed the keyboard is up, and the tab
  // bar gives its room back (see TabBar and --tabbar-h).
  function onFocusChange() {
    const el = document.activeElement
    const typing =
      el instanceof HTMLTextAreaElement ||
      (el instanceof HTMLInputElement && !['checkbox', 'radio', 'button', 'file'].includes(el.type))
    document.documentElement.classList.toggle('typing', typing)
  }
  $effect(() => {
    document.addEventListener('focusin', onFocusChange)
    document.addEventListener('focusout', onFocusChange)
    return () => {
      document.removeEventListener('focusin', onFocusChange)
      document.removeEventListener('focusout', onFocusChange)
    }
  })

  function retryAuth() {
    clearAuthError()
    void loadCounts()
  }

  // Health: the Claude login bran's agents run on can expire silently (the
  // first sign used to be a failed run). Poll it and say so up front.
  let health = $state<HealthSnapshot | null>(null)
  async function loadHealth() {
    try {
      health = await api.health()
    } catch {
      /* leave the last snapshot */
    }
  }
  $effect(() => {
    void loadHealth()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') void loadHealth()
    }, 60_000)
    const stop = onReturn(() => void loadHealth())
    return () => {
      clearInterval(timer)
      stop()
    }
  })
</script>

<svelte:window onkeydown={onShellKeydown} />

<button
  class="nav-burger"
  aria-label="open navigation"
  aria-expanded={sidebarOpen}
  bind:this={burgerEl}
  onclick={openDrawer}
>
  <svg
    width="18"
    height="18"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    aria-hidden="true"
  >
    <path d="M4 7h16M4 12h16M4 17h16" />
  </svg>
</button>
{#if sidebarOpen}
  <button class="nav-overlay" aria-label="close navigation" onclick={closeDrawer}></button>
{/if}

{#if health && !health.login.ok}
  <div class="auth-banner" role="alert">
    <span>{health.login.detail || 'Claude login expired.'}</span>
    <span class="auth-hint"
      >On the machine bran runs on, run <code>claude auth login</code> as the user it runs as, then check again.</span
    >
    <button class="btn-outline btn-sm" onclick={loadHealth}>Check again</button>
  </div>
{/if}

{#if authState.blocked}
  <div class="auth-banner" role="alert">
    <span
      >Not authorized — the server rejected a request{authState.message
        ? `: ${authState.message}`
        : '.'}</span
    >
    <span class="auth-hint">If you put bran behind a proxy or changed its token, refresh your session.</span>
    <button class="btn-outline" onclick={retryAuth}>retry</button>
    <button class="btn-primary" onclick={() => location.reload()}>reload app</button>
  </div>
{/if}

<div class="app-shell flex" class:sidebar-collapsed={sidebarCollapsed}>
  <Sidebar
    counts={navCounts}
    teammates={team}
    version="v0.1.0"
    open={sidebarOpen}
    collapsed={sidebarCollapsed}
    oncollapse={toggleSidebar}
  />
  <main class="flex-1 min-w-0 app-main" bind:this={mainEl}>
    {#if seg[0] === undefined}
      <Today />
    {:else if seg[0] === 'chat'}
      <Chat sessionId={seg[1] ?? null} />
    {:else if seg[0] === 'recents'}
      <Recents />
    {:else if seg[0] === 'outputs'}
      <Outputs />
    {:else if seg[0] === 'artifacts'}
      <Artifacts />
    {:else if seg[0] === 'runs' && seg[1]}
      <RunDetail runId={seg[1]} />
    {:else if seg[0] === 'read' && seg[1]}
      <Reader runId={seg[1]} />
    {:else if seg[0] === 'runs'}
      <Runs />
    {:else if seg[0] === 'agents' && seg[1]}
      <AgentDetail agentName={decodeURIComponent(seg[1])} />
    {:else if seg[0] === 'agents'}
      <Agents />
    {:else if seg[0] === 'runners' && seg[1]}
      <RunnerDetail runnerName={decodeURIComponent(seg[1])} />
    {:else if seg[0] === 'runners'}
      <Runners />
    {:else if seg[0] === 'teammates'}
      <Teammates />
    {:else if seg[0] === 'projects' && seg[1]}
      <ProjectDetail projectId={seg[1]} />
    {:else if seg[0] === 'projects'}
      <Projects />
    {:else if seg[0] === 'settings'}
      <Settings />
    {:else if seg[0] === 'help'}
      <Help section={seg[1] ?? null} />
    {:else}
      <div class="px-8 py-6">
        <EmptyState title="not found" hint="that page doesn't exist — try Ctrl+K" />
      </div>
    {/if}
  </main>
</div>
<TabBar
  unread={navCounts.outputs}
  moreOpen={sidebarOpen}
  onmore={() => (sidebarOpen ? closeDrawer() : openDrawer())}
/>
<ConfirmHost />
<CommandPalette />
<CitePopover />
<Toasts />

<style>
  .auth-banner {
    position: sticky;
    top: 0;
    z-index: 250;
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 10px 16px;
    background: color-mix(in srgb, var(--red) 12%, var(--surface));
    border-bottom: 1px solid color-mix(in srgb, var(--red) 40%, transparent);
    color: var(--fg-bright);
    font-size: 13px;
  }
  .auth-banner .auth-hint {
    color: var(--fg-dim);
    font-size: 12px;
  }
  .auth-banner button {
    margin-left: 0;
  }
  .auth-banner code {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--fg-bright);
  }
</style>
