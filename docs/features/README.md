# Feature goals

One file per feature, written with the design partner. Template:

```
# Feature: <name>

Goal: what the user can do when this is done, in one or two sentences.

Acceptance criteria:
1. ...
2. ...

Screens (or write "No UI"):
- <screen>: what's on it, and how it looks when empty, loading, failed, offline and done. Follows docs/design.md.
  Mockup (optional): docs/mockups/<file>.html
  Check: double taps, raw error text, the keyboard covering inputs, Back losing typed input, dark mode.

Out of scope:
- ...
```

Then run `/new-milestone <slug>` in an ordinary `claude` session and ask the project to plan it (workflow/README.md, steps 2 and 3).
