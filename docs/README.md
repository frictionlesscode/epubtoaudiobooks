# Design docs

These are the design specs and implementation plans e2a was built from, kept exactly as they were written during the build with [Claude Code](https://claude.com/claude-code) between October and December 2026. Each feature started as a spec (what and why), then a plan (the steps), then the code.

They're a record of how the project was built, not current documentation. "The owner" means the author, status lines like "draft, awaiting approval" are as they stood on the day, and the checklists and "don't touch this folder" notes were instructions to the agent at the time. For how e2a works today, read the [main README](../README.md) and the code.

Later specs change earlier decisions. The first one lists PDFs, unattended batch runs and a GUI as non-goals, and all three were built afterwards.

| # | Feature | Spec | Plan |
|---|---|---|---|
| 1 | EPUB to `.m4b` with Kokoro, chapters, metadata | [spec](superpowers/specs/2026-10-19-epub-to-audiobook-design.md) | [plan](superpowers/plans/2026-10-19-epub-to-audiobook.md) |
| 2 | Tibetan and Sanskrit pronunciation | [spec](superpowers/specs/2026-10-19-pronunciation-design.md) | [plan](superpowers/plans/2026-10-19-pronunciation.md) |
| 3 | PDF books and the unattended drop-folder queue | [spec](superpowers/specs/2026-10-20-pdf-and-queue-design.md) | [plan](superpowers/plans/2026-10-20-pdf-and-queue.md) |
| 4 | Each book in its author's cloned voice | [spec](superpowers/specs/2026-11-09-voice-cloning-design.md) | [plan](superpowers/plans/2026-11-09-voice-cloning.md) |
| 5 | Read-along EPUB3 for every book | [spec](superpowers/specs/2026-11-15-read-along-epub-design.md) | [plan](superpowers/plans/2026-11-15-read-along-epub.md) |
| 6 | Queue app: controls, speed switch, settings, history, scanner | [spec](superpowers/specs/2026-11-15-queue-app-design.md) | built straight from the spec |
