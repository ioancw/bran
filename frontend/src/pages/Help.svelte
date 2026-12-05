<script lang="ts">
  // The guide: how to get the most from bran, one section per part of the
  // day. A contents list at the top jumps to a section; /help/<id> opens on
  // one (so other pages can link to "how notes work").
  import { tick } from 'svelte'
  import { GUIDE } from '../lib/guide'
  import Page from '../components/Page.svelte'
  import Prose from '../components/Prose.svelte'

  let { section = null }: { section?: string | null } = $props()

  function jump(id: string, smooth = true) {
    document.getElementById('guide-' + id)?.scrollIntoView({
      behavior: smooth ? 'smooth' : 'auto',
      block: 'start',
    })
  }
  $effect(() => {
    const id = section
    if (!id) return
    // After the sections have rendered (markdown loads lazily).
    void tick().then(() => setTimeout(() => jump(id, false), 150))
  })
</script>

<Page title="Guide">
  {#snippet subtitle()}How to get the most from bran{/snippet}

  <div class="guide">
    <nav class="contents" aria-label="Contents">
      {#each GUIDE as s (s.id)}
        <button type="button" class="contents-item tap" onclick={() => jump(s.id)}>{s.title}</button>
      {/each}
    </nav>

    {#each GUIDE as s (s.id)}
      <section id={'guide-' + s.id} class="guide-section">
        <h2>{s.title}</h2>
        <Prose text={s.body.trim()} />
      </section>
    {/each}
  </div>
</Page>

<style>
  .guide {
    max-width: 720px;
    margin: 0 auto;
    padding-bottom: 48px;
  }
  .contents {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding-bottom: 18px;
    border-bottom: 1px solid var(--border);
  }
  .contents-item {
    padding: 6px 12px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: var(--surface);
    color: var(--fg-dim);
    font: inherit;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
  }
  .contents-item:hover {
    color: var(--fg-bright);
    border-color: var(--border-strong, var(--muted));
  }
  .guide-section {
    padding-top: 28px;
    scroll-margin-top: 64px;
  }
  .guide-section h2 {
    margin: 0 0 12px;
    font-family: var(--font-prose);
    font-size: 24px;
    line-height: 1.25;
    font-weight: 600;
    letter-spacing: -0.01em;
    color: var(--fg-bright);
  }
  .guide-section :global(.prose-md) {
    font-family: var(--font-prose);
    font-size: 16.5px;
    line-height: 1.68;
  }
  .guide-section :global(.prose-md h3) {
    font-size: 17px;
    margin-top: 22px;
  }
</style>
