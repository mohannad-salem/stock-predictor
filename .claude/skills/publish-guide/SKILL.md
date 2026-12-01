---
name: publish-guide
description: Publishes the project's 101 guide (docs/guide.html) as a private web page and keeps it at the same link. Run after the design partner writes or updates the guide (project design, milestone close). Run only when Mohannad asks, in an ordinary claude session.
disable-model-invocation: true
---

You are publishing this project's 101 guide, `docs/guide.html`, with the Artifact tool. Read-only on everything else.

1. Check `docs/guide.html` exists and has no `TODO` left. If it does, stop and list where; the design partner fills them (design session, or "milestone close").
2. Look for the guide's link on the line starting `101 guide:` in CLAUDE.md, "The project" section.
   - Link found: publish `docs/guide.html` with `url` set to that link, so it updates the same page.
   - No link: publish it as a new page (icon `book`, a one-sentence description of the app), then add the link to that line in CLAUDE.md, for example `- The 101 guide: docs/guide.html (published at <link>)`. That CLAUDE.md change goes on the milestone branch with the docs; Mohannad commits and pushes it.
3. Open the published page and check once: the diagram draws, nothing is cut off at phone width, and both light and dark read well. Fix what's wrong in `docs/guide.html` and publish once more if needed.
4. Give Mohannad the link. The page is private: say he can share it from the page's Share menu.
