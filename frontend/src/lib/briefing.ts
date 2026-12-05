// Reading a briefing's shape out of its markdown: the news, apart from the
// notes about how it was made; and the news in outline, for a card.

const DATEISH =
  /\b(mon|tues|wednes|thurs|fri|satur|sun)day\b|\b\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|^\d{1,2}:\d{2}(\s*[A-Za-z]{2,4})?$/i

/** "Finance Briefing — Saturday, 05 December 2026 — 12:10 GMT" → "Finance
 * Briefing". The page already says when a report was written; a title that
 * repeats it is harder to read. A title that is only a date is left alone. */
export function plainHeadline(headline: string): string {
  const parts = headline.split(/\s+[—–-]\s+/)
  if (parts.length < 2) return headline
  const kept = parts.filter((p) => !DATEISH.test(p.trim()))
  return kept.length && kept.length < parts.length ? kept.join(' — ') : headline
}

// Sections that are about the briefing, not the news. They close a report.
const NOTES =
  /^#{1,3}[ \t]+(about this (briefing|report)|verification note|feed timestamps|feeds unavailable)[ \t]*$/im
// The default lens says nothing; a lens the reader asked for is kept.
const DEFAULT_LENS = /^\*\*Lens:\*\*[ \t]*finance\.?[ \t]*\n+/i

function plain(line: string): string {
  return line
    .replace(/^\s*([-*+]|\d+[.)])\s+/, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*_`]/g, '')
    .trim()
}

/** The report, and apart from it the closing notes on sourcing and checking
 * (markdown, '' when there are none). `summary` is the notes' last line: where
 * the fact-check says how it went, or the writer says a check did not run. */
export function splitNotes(markdown: string): { body: string; notes: string; summary: string } {
  const text = markdown.replace(/^\s+/, '').replace(DEFAULT_LENS, '')
  const m = NOTES.exec(text)
  if (!m) return { body: text, notes: '', summary: '' }
  const notes = text.slice(m.index).trim()
  const lines = notes.split('\n').filter((l) => l.trim() && !/^#/.test(l.trim()))
  let summary = lines.length ? plain(lines[lines.length - 1]) : ''
  if (summary.length > 170) summary = summary.slice(0, 169).replace(/\s+\S*$/, '') + '…'
  return { body: text.slice(0, m.index).replace(/\s+$/, ''), notes, summary }
}

export interface Outline {
  /** The opening paragraph: the day in two or three sentences. */
  lede: string
  /** Each market section with the bold opening of each of its bullets. */
  sections: { title: string; points: string[] }[]
}

// Sections whose bullets are not the day's news in headline form.
const NOT_NEWS = /^(also noted|what to watch|so what|left field|cross-source|about this|verification|feed)/i

/** A briefing in outline: its top line and, per section, the bold lead-in of
 * each bullet. Null when the report is not written that way (fewer than two
 * such bullets), so a card can fall back to an excerpt. */
export function outline(markdown: string): Outline | null {
  const { body } = splitNotes(markdown)
  const sections: Outline['sections'] = []
  const lede: string[] = []
  let ledeOpen = true
  let current: Outline['sections'][number] | null = null
  let skip = false
  for (const raw of body.split('\n')) {
    const line = raw.trim()
    const h = /^(#{1,3})[ \t]+(.+?)[ \t]*$/.exec(line)
    if (h) {
      if (h[1] === '#') continue
      if (lede.length) ledeOpen = false
      const title = plain(h[2])
      skip = NOT_NEWS.test(title)
      current = null
      if (!skip && !/^top (line|theme)$/i.test(title)) {
        current = { title, points: [] }
        sections.push(current)
        ledeOpen = false
      }
      continue
    }
    if (!line) {
      if (lede.length) ledeOpen = false
      continue
    }
    const b = /^[-*+][ \t]+\*\*(.+?)\*\*/.exec(line)
    if (b) {
      ledeOpen = false
      if (current && !skip) current.points.push(plain(b[1]).replace(/[.:]$/, ''))
      continue
    }
    if (ledeOpen && !/^([-*+>|`]|\*\*[^*]+:\*\*)/.test(line)) lede.push(plain(line))
  }
  const kept = sections.filter((s) => s.points.length)
  if (kept.reduce((n, s) => n + s.points.length, 0) < 2) return null
  return { lede: lede.join(' '), sections: kept }
}
