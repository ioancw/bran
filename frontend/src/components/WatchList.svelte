<script lang="ts">
  // An automation's watches: the news that wakes it between its scheduled
  // runs. Each is a feed and a few words; a new item mentioning one starts a
  // run. Listed with what last woke it; added and removed here.
  import { api } from '../lib/api'
  import { errorText } from '../lib/errors'
  import { href, link } from '../lib/router.svelte'
  import { relativeTime, localDateTime } from '../lib/time'
  import { toast } from '../lib/toast.svelte'
  import Icon from './Icon.svelte'
  import type { Watch } from '../lib/types'

  let { scheduleName, paused = false }: { scheduleName: string; paused?: boolean } = $props()

  const OTHER = '__other__'
  let watches = $state<Watch[]>([])
  let feeds = $state<string[]>([])
  let every = $state(10)
  let loaded = $state(false)

  let adding = $state(false)
  let feed = $state('')
  let url = $state('')
  let words = $state('')
  let saving = $state(false)
  let problem = $state('')

  let seq = 0
  async function load() {
    const mine = ++seq
    try {
      const res = await api.watches(scheduleName)
      if (mine !== seq) return
      watches = res.watches
      feeds = res.feeds
      every = res.every_minutes
      if (!feed) feed = res.feeds[0] ?? OTHER
    } catch {
      /* the card simply stays empty */
    } finally {
      if (mine === seq) loaded = true
    }
  }
  $effect(() => {
    void scheduleName
    void load()
  })

  async function add() {
    if (saving) return
    problem = ''
    const target = feed === OTHER ? url.trim() : feed
    if (!target) return void (problem = 'Give the feed’s web address.')
    if (!words.trim()) return void (problem = 'Say which words to watch for.')
    saving = true
    try {
      await api.newWatch(scheduleName, target, words)
      words = ''
      url = ''
      adding = false
      await load()
    } catch (e) {
      problem = errorText(e)
    } finally {
      saving = false
    }
  }
  async function remove(w: Watch) {
    try {
      await api.deleteWatch(w.id)
      watches = watches.filter((x) => x.id !== w.id)
    } catch (e) {
      toast(errorText(e), 'err')
    }
  }
</script>

<div class="card">
  <h2 class="card-title">Also runs when</h2>
  {#if !loaded}
    <p class="text-muted note">…</p>
  {:else}
    {#if watches.length}
      <ul class="watches">
        {#each watches as w (w.id)}
          <li>
            <div class="w-top">
              <span class="w-feed">{w.feed}</span>
              <span class="text-muted">mentions</span>
              <button
                class="btn-icon w-remove"
                title="Stop watching for this"
                aria-label="Remove the watch on {w.feed}"
                onclick={() => remove(w)}><Icon name="x" size={12} /></button
              >
            </div>
            <div class="w-words">
              {#each w.words as word (word)}<span class="pill mute">{word}</span>{/each}
            </div>
            <div class="w-state text-muted">
              {#if w.error}
                <span class="w-err" title={w.error}>The feed could not be read last time</span>
              {:else if w.fired_at}
                <span title={localDateTime(w.fired_at)}>Last woke it {relativeTime(w.fired_at)}</span>:
                {w.last_match}
              {:else if w.checked_at}
                Watching. Nothing has matched yet.
              {:else}
                Starts with the next check.
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {:else if !adding}
      <p class="text-muted note">
        Only on its schedule. Add a watch to wake it when the news mentions something.
      </p>
    {/if}

    {#if adding}
      <form
        class="w-form"
        onsubmit={(e) => {
          e.preventDefault()
          void add()
        }}
      >
        <label class="label-cap" for="w-feed">News feed</label>
        <select id="w-feed" class="field" bind:value={feed}>
          {#each feeds as f (f)}<option value={f}>{f}</option>{/each}
          <option value={OTHER}>Another feed…</option>
        </select>
        {#if feed === OTHER}
          <input
            class="field"
            type="url"
            inputmode="url"
            placeholder="https://… (an RSS or Atom feed)"
            aria-label="Feed web address"
            bind:value={url}
          />
        {/if}
        <label class="label-cap" for="w-words">Mentions any of</label>
        <input
          id="w-words"
          class="field"
          placeholder="intervention, emergency meeting, BoJ"
          bind:value={words}
        />
        <p class="text-muted note">
          Separate with commas. Pick words rare enough to mean something: each match starts a run.
        </p>
        {#if problem}<p class="w-err note" role="alert">{problem}</p>{/if}
        <div class="w-actions">
          <button type="button" class="btn-ghost btn-sm" onclick={() => (adding = false)}>Cancel</button>
          <button type="submit" class="btn-primary btn-sm" disabled={saving}>
            {saving ? 'Adding…' : 'Add watch'}
          </button>
        </div>
      </form>
    {:else}
      <button class="btn-outline btn-sm w-add" onclick={() => (adding = true)}>
        <Icon name="plus" size={12} />Add a watch
      </button>
    {/if}

    {#if watches.length}
      <p class="text-muted note foot">
        {#if paused}
          Paused with the automation.
        {:else if every}
          Feeds are read every {every} minutes. Only news published after a watch was added counts.
        {:else}
          Watches are switched off on this server.
        {/if}
        <a href={href('/help/automations')} use:link>How watches work</a>
      </p>
    {/if}
  {/if}
</div>

<style>
  .note {
    margin: 0;
    font-size: 12px;
    line-height: 1.5;
  }
  .foot {
    margin-top: 10px;
  }
  .watches {
    list-style: none;
    margin: 0 0 10px;
    padding: 0;
  }
  .watches li {
    padding: 8px 0;
  }
  .watches li + li {
    border-top: 1px solid var(--border);
  }
  .w-top {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
  }
  .w-feed {
    font-weight: 500;
    color: var(--fg-bright);
  }
  .w-remove {
    margin-left: auto;
  }
  .w-words {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin: 5px 0;
  }
  .w-state {
    font-size: 12px;
    line-height: 1.45;
  }
  .w-err {
    color: var(--red);
  }
  .w-form {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .w-form .label-cap {
    margin-top: 4px;
  }
  .w-actions {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
    margin-top: 4px;
  }
  .w-add {
    margin-top: 4px;
  }
</style>
