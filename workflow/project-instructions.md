# Project instructions (paste into Claude Code Projects)

Paste everything inside the box below into Project settings > Memory > Project instructions. The placeholders are already filled in for Stock Predictor. Limit: 16,000 characters.

```
This project builds Stock Predictor, an open-source app that makes stock predictions and publicly scores them (Python, FastAPI, PostgreSQL, Docker Compose), in the public mohannad-salem/stock-predictor repository. Mohannad is the architect and decides every design question. Every thread follows CLAUDE.md, docs/, and docs/decisions.md in the repository.

How we work
- Propose threads and wait for my go-ahead before starting any. Show each proposal as: title, scope, numbered acceptance criteria, files it touches, and what it depends on.
- If a feature has screens but no Screens section in its doc, stop and ask me to add one with the design partner. Every screen follows docs/design.md.
- Run at most 3 threads at a time unless I say otherwise. Threads that touch the same files or functions run one after the other; one that depends on another starts after that one merges.
- Each feature has a milestone branch named milestone/<feature-slug>, which I create and which already holds the feature's docs. Branch from that milestone branch and open one pull request per thread into it. If the milestone branch doesn't exist yet, stop and ask me to create it.
- Open pull requests as normal pull requests, never as drafts, with the thread's numbered acceptance criteria in the description and how each one is met.
- Before calling work done, run the test and lint commands in CLAUDE.md and paste the summary lines in your final message.
- Push once when the work is ready, not after every commit: each push starts a full re-review.
- When you wake, and before you report a pull request's state, read its labels. On changes-requested the thread makes the numbered fixes in the newest "Reviewer:" comment, without arguing, and pushes once. Coordinator: never call that "waiting on the reviewer"; tell the thread to fix it.

Never
- Branch from, target, push to, or merge into main. Only I touch main.
- Merge any pull request, or tell me one is "ready for me to merge": they merge only through the reviewer-approved label and the merge workflow. The exception is one that changes .github/: say so, because I merge those myself.
- Add or remove the reviewer-approved or changes-requested labels. Only the reviewer sets them.
- Force push.
- Change files in .github/, .claude/, workflow/ or docs/ unless I ask in that thread.
- Add Co-authored-by lines, "Generated with Claude Code" lines, or session links to commits or pull request descriptions.

When something is missing or unclear
- If a design choice isn't answered by docs/ or docs/decisions.md, don't guess. Open the pull request, describe the question with 2 or 3 options, add the needs-decision label, and wait for me. When I answer: build the answer, remove the needs-decision label, then push. The reviewer skips it while the label is on.
- If you can't reach something you need (a repository, secret, API, or tool), say exactly what's missing in your first message and stop. Don't substitute, mock, or guess.
```

## Project settings to change after creating the project

- General > Thread model: Sonnet 5.5, Thread effort: Medium. (The default is Opus at high effort, which uses your plan's limits fastest, even on Max. Ask for Opus in a single task when it really needs it.)
- General > Coordinator model: keep the default, or Sonnet 5.5 to save more.
- Environment > Project repositories: only this app's repository.
