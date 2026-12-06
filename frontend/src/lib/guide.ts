// The in-app guide (pages/Help.svelte): how to get the most from bran, in the
// order a day uses it. Each section is markdown. Keep it to what the app
// does today; a feature that changes should change here in the same commit.

export interface GuideSection {
  id: string
  title: string
  body: string
}

export const GUIDE: GuideSection[] = [
  {
    id: 'morning',
    title: 'The morning read',
    body: `
**Today** opens on the newest briefing: its headline, its top line, and the bold opening of every item, grouped by market. Often that is all you need. Tap it to read in full.

In the full read:

- The grey word at the end of an item is its source. Tap it to open the article.
- **Earlier** and **Later** at the top step between editions.
- **About this report** at the foot says how the briefing was checked and which feeds loaded. **Sources** lists every page it drew on.
- **Discuss in chat** starts a conversation about that briefing. Use it to ask "why does this matter for gilts?" or "what did we say about this last week?".
- **Download** saves the briefing as one file that opens anywhere and prints to PDF.

**Outputs** is the archive: everything your agents have produced, by day. Star the ones worth keeping and use the search box to find an old one.
`,
  },
  {
    id: 'chat',
    title: 'Asking questions',
    body: `
**New chat** is for anything you would ask a well-read colleague.

- Pick **Ask** for a quick answer, **Research** for one that reads the web and cites it, or **Agent** to choose a specialist.
- Type **@** and a name to hand one message to a specific agent without leaving the chat.
- Attach a file with the paperclip, or paste a screenshot.
- When you send a message it moves to the top of the window and the answer writes out beneath it, so you read from the first line. The round arrow button jumps to the newest line if you would rather follow along.
- Under an answer: **Ask again** retries it, and **Make it an automation** turns the question into something that runs on a schedule.

Be specific about what you want back. "Summarise this in five bullets for someone who trades rates" gets a better answer than "summarise this".
`,
  },
  {
    id: 'teammates',
    title: 'Teammates',
    body: `
A teammate is an agent with a name and a standing job. It has four parts, all on the panel beside its chat:

- **A brief**: the job, in your words.
- **One chat** that never closes, where its work arrives and where you steer it.
- **Automations**: the scheduled runs that do its repeating work.
- **Notes**: what it has written down to remember.

### Write the brief like a handover

Say what it owns, what to hand back, and who it is for. Include the length and the order you want. For example: "Brief me on rates, FX and macro each morning. Lead with what changed overnight. One page. I trade gilts, so UK data comes first."

### Steer it by replying

Each report lands in the teammate's chat as a card. Reply there with what you want changed: "shorter", "drop crypto", "always give the level, not just the direction". Its next scheduled run reads your recent messages and applies them. You do not need to edit the brief for day-to-day corrections.

Ask about a report in the same place. It can read the whole of anything it delivered.

### Notes are its memory

A scheduled run and the chat do not share a memory, and neither remembers earlier runs. The notes are what carries over. The teammate is shown them before every run and every reply, and rewrites them when it learns something worth keeping: your preferences and decisions with their dates, what it tried, where longer work stands.

- Read them on the panel. If something is wrong or out of date, press the pencil and fix it. What you write there is what it will believe.
- To make something stick for good, say "remember that…" in the chat, or put it in the notes yourself.
- Notes have a size limit so they stay quick to read. When they fill up the teammate condenses them. **Shorten** in the editor does the same on request: it offers a shorter version for you to check before you save.

### It asks before changing its job

A teammate does not change its own brief or schedule. When it thinks a change would help, a question appears in its chat with **Approve** and **Decline**. Nothing changes until you answer. On a yes, bran makes the change.

### They hand work to each other

Once you have more than one teammate, each knows what the others do. When one finds something that belongs to another's job, it hands it over: the Watchlist monitor spots Nvidia news and asks the Markets desk for a proper write-up. The write-up arrives in the Markets desk chat, marked as a request from the Watchlist monitor, and the monitor's own report says it handed it over.

- You can ask for it directly: "get the Markets desk to write this up".
- Each handover is a run of its own, so a teammate may make six a day, and work that was handed over cannot be handed on again.

### Give it more to do

Ask in its chat for new repeating work ("also send me a Friday wrap at 4pm") and approve the question that follows. Ask it to speak up between reports too ("tell me straight away if the news mentions intervention"): it will propose a watch, described under Automations. Or hand it an automation you already have, from the Automations list on its panel.
`,
  },
  {
    id: 'automations',
    title: 'Automations',
    body: `
An automation is one agent doing one task on a schedule, with or without a teammate.

- Describe it in a sentence and bran drafts the form, or start from a template.
- Write the schedule in plain words: "every weekday at 7am".
- Three options change what you get. A **reviewer** checks each report against the task and sends it back once if it falls short. **Only what changed** compares with the last report and leaves out what has not moved. **Alert when** sets a bar, such as "the pound moves more than 1% in a day"; a run that crosses it is marked as an alert and notified more loudly.

### Wake it on news

An automation can also run when something happens. On its page, under **Also runs when**, add a watch: pick a news feed and a few words. When a new item in that feed mentions one of them, the automation runs straight away and is told what woke it, so it reports on that news instead of writing its whole usual report.

- Reading the feeds costs nothing. A run only starts when something matches.
- Only news published after you add the watch counts, and each item wakes it once.
- Several matches at once make one run. After a run the watch rests for half an hour, then reports anything that matched meanwhile.
- Choose words that are rare enough to mean something: "intervention" or "emergency meeting", not "rates".

A teammate can ask for a watch on its own work. You approve it in the chat like any other change.

**Coming up** on Today shows what runs next. A run that fails appears on Today under **Needs attention**, with what went wrong in plain words.
`,
  },
  {
    id: 'mail',
    title: 'Mail, calendar and files',
    body: `
bran can read your Gmail, your Google Calendar and the files in your OneDrive, and write draft emails, through one agent called **inbox**.

### Your day

**Today** opens with **Your day**: today's calendar and, under **Needs you**, the things waiting on you in your mail.

- Tap an event to be prepared for it: who is involved, and anything in your mail about it.
- **Draft a reply** writes a reply in the right thread and tells you how it opens. It lands in your Gmail Drafts folder. You read it and press Send yourself.
- **The week ahead** and **What's new in my mail** ask those questions for you.
- It refreshes early in the morning and at lunchtime. The round arrow reads your calendar and mail again now.

### Asking it things

Start a chat and pick the inbox agent, or type **@inbox** and your question. "What did the school send this week?", "When am I free on Thursday afternoon?", "Draft a note to Sam moving our call to Friday.", "Find my mortgage letter in OneDrive and tell me the renewal date.", "Make a folder called Receipts inside Tax 2026."

### What it will not do

These limits are built in, not just instructions:

- It cannot send, delete, archive or label mail, it cannot create, change or answer calendar events, and it cannot change, move or delete your files. The one thing it can add is a new, empty folder, when you ask for one. It drafts; you send.
- It has no access to the web. Nothing it reads in your mail or files can be passed to a website.
- No other agent or teammate can start it, hand it work, or receive work from it. The briefing and research agents, which do read the web, cannot reach your mail or files at all. So if you want one of them to work on a file of yours, upload that file to a project yourself.
- A notification about its work says only that there is something to read, never what.

What it tells you is stored in bran on your own server, like any other chat.
`,
  },
  {
    id: 'onedrive',
    title: 'Saving to OneDrive',
    body: `
Reports, and the files in a project, can be saved to your OneDrive.

- At the foot of a report, press **Save to OneDrive**. A minute or so later it reads **Saved to OneDrive**, and that opens the file.
- Files go in a folder called **bran**, in a subfolder named after the automation or agent that wrote the report, with the date at the start of the name. To put them somewhere else, go to **Settings** and change **Save reports in**, for example to Documents/bran.
- To save everything without pressing anything, tick, in the same place, **Save every report an automation or teammate delivers**. New reports are picked up within about ten minutes.

### A project's files

The worksheets, documents and uploads in a project's **Files** panel can be saved too.

- The small upload arrow beside a file saves that one. **Save all to OneDrive** saves every file in the project. A green tick shows a file is saved, and opens it in OneDrive.
- Or ask in the project's chat: "save the Alleyns papers to OneDrive in a folder called Alleyns".
- They go in a folder named after the project (or the name you gave), inside the same place as reports.
- A single file can be up to 1 MB.

It only ever adds files. It cannot read, change, move or delete anything already in your OneDrive, and it will not overwrite: a report that is already there is left as it is. Reports about your mail and calendar are never saved there.
`,
  },
  {
    id: 'projects',
    title: 'Projects',
    body: `
A project keeps related chats, files and automations together, and gives every agent working in it the same background.

- **Files**: upload documents and any chat in the project can read them.
- **Knowledge**: the project's instructions, and facts you pin for agents to keep in mind.
- **Summary**: a short account of where the project stands, which can refresh every evening.

**About me** in Settings is the same idea for everything: a few lines about who you are and how you like answers, applied to every agent.
`,
  },
  {
    id: 'finding',
    title: 'Finding things',
    body: `
- **Ctrl K** (or the Search box) finds chats, outputs and pages by what they say.
- **Recents** in the sidebar lists your chats. The three dots on a chat rename, move or archive it.
- **Runs** is the full activity log, including what each run cost. **How it was made**, at the foot of a report, opens the run behind it: every step, source and tool call.
`,
  },
  {
    id: 'phone',
    title: 'On your phone',
    body: `
Open bran in Safari, tap Share, then **Add to Home Screen**. It then opens full screen like an app.

- The bar at the bottom has the four places you go most. **More** opens everything else.
- A briefing notification opens straight into the reading view.
- If the icon or layout looks out of date after an update, remove bran from the home screen and add it again.
`,
  },
]
