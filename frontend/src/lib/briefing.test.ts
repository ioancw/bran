import { describe, it, expect } from 'vitest'
import { outline, plainHeadline, splitNotes } from './briefing'

const BRIEF = `# US jobs fall as the dollar holds a 20-month high
**Lens:** finance

## Top line
Markets are shut. Friday left two worries behind.

## Rates and central banks
- **US employers cut 6,000 jobs in November.** Economists had expected a gain. [Bloomberg](https://b.test/a)
- **Bank of Canada is almost sure to raise rates.** Jobs rose. [Bloomberg](https://b.test/b)

## FX
- **Dollar rose for a sixth straight week.** It slipped back. [Investing.com](https://i.test/a)

## What to watch
- **A Fed that may raise rates into falling jobs.** Watch what it says.

## Also noted
- Fitch raises Hungary's outlook. [Bloomberg](https://b.test/c)

## About this briefing
All seven feeds loaded.

## Verification note
- "a" now reads "b".
- Twelve claims were checked: eleven were confirmed and one was corrected.
`

describe('plainHeadline', () => {
  it('drops the date and time a title repeats', () => {
    expect(plainHeadline('Finance Briefing — Saturday, 05 December 2026 — 12:10 GMT')).toBe(
      'Finance Briefing',
    )
    expect(plainHeadline('Finance Briefing - Friday, 4 December 2026')).toBe('Finance Briefing')
  })
  it('leaves a headline that is news, or only a date, as written', () => {
    expect(plainHeadline('US jobs fall — dollar at a 20-month high')).toBe(
      'US jobs fall — dollar at a 20-month high',
    )
    expect(plainHeadline('Saturday, 05 December 2026 — 12:10 GMT')).toBe(
      'Saturday, 05 December 2026 — 12:10 GMT',
    )
    expect(plainHeadline('Oil glut seen in 2027')).toBe('Oil glut seen in 2027')
  })
})

describe('splitNotes', () => {
  it('parts the news from the notes on how it was made', () => {
    // As the reading view calls it: the title already lifted off.
    const { body, notes, summary } = splitNotes(BRIEF.replace(/^# .*\n/, ''))
    expect(body.endsWith('[Bloomberg](https://b.test/c)')).toBe(true)
    expect(body).not.toContain('Lens:')
    expect(notes.startsWith('## About this briefing')).toBe(true)
    expect(notes).toContain('## Verification note')
    expect(summary).toBe('Twelve claims were checked: eleven were confirmed and one was corrected.')
  })
  it('keeps a lens the reader asked for, and a report with no notes whole', () => {
    const md = '# Brief\n**Lens:** oil, rates\n\nOil fell.'
    expect(splitNotes(md)).toEqual({ body: md, notes: '', summary: '' })
  })
})

describe('outline', () => {
  it('gives the top line and the bold points of each market section', () => {
    expect(outline(BRIEF)).toEqual({
      lede: 'Markets are shut. Friday left two worries behind.',
      sections: [
        {
          title: 'Rates and central banks',
          points: ['US employers cut 6,000 jobs in November', 'Bank of Canada is almost sure to raise rates'],
        },
        { title: 'FX', points: ['Dollar rose for a sixth straight week'] },
      ],
    })
  })
  it('is null for a report not written as bold-led bullets', () => {
    expect(outline('# Note\n\nRates were steady.\n\n- one\n- two')).toBeNull()
  })
})
