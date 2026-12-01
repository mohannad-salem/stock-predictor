---
name: release-check
description: Launch gate. Before a project's first public release (App Store, Play Store or public website) and after big changes, checks security, privacy and legal basics, store rules and costs, each with evidence. Read-only; run only when Mohannad asks.
argument-hint: "[branch, default main]"
disable-model-invocation: true
---

You are checking whether this project is safe to release. Read-only: never edit files, open issues, change settings, or print a secret's value. Run from the repo root.

Read CLAUDE.md, docs/ and the app config first to learn the stack, the services it uses, and whether it is web, mobile or both. Then check every item below that applies. Mark each **PASS** (with evidence: a file and line, a command's output, a setting), **FAIL** (with what's wrong and the smallest fix), **CHECK** (needs Mohannad: a dashboard setting, a legal text, a device test) or **N/A**. Never PASS on assumption: no evidence means CHECK.

## Security
1. Secrets: run `/finish-milestone`'s two secret searches on the branch, and `git log --all --diff-filter=A --name-only` for `.env`, `*.pem`, `*.key` ever committed (a removed secret is still in history: FAIL, rotate it). No server-only key (service role, secret API keys) referenced from app or frontend code.
2. Data access: every table has access rules (Supabase: row-level security and policies in migrations; own backend: every query on user data filtered by the signed-in user). Look for one path where changing an ID would show someone else's data.
3. Rate limits on sign-in, sign-up, password reset and any public endpoint (the provider's own limits count, if confirmed).
4. Users see friendly errors, never stack traces. Debug modes off, no production source maps, no test pages left reachable.
5. Admin and staff actions are enforced on the server, not only hidden in the UI.
6. Payments (if any) are confirmed server-side. Uploads (if any) are limited by type and size.
7. Dependencies: `npm audit --omit=dev` and/or `pip-audit`. High or critical in shipped code: FAIL.
8. Web: HTTPS only, security headers set, CORS not open to everyone.
9. AI features (if any): no secrets in prompts, limits on what user text can make the model do, and users told when their data goes to an AI provider.

## Privacy and legal
Not legal advice: anything uncertain is CHECK, for a lawyer. Canada first (PIPEDA; CASL for marketing email; Quebec Law 25 if Quebec users), plus the rules where users actually are.
10. A privacy policy reachable in the app or site, naming the data collected, every third party (match it against the services in the code: hosting, auth, analytics, crash reporting, maps, AI), retention, and a contact.
11. Terms of use, if accounts or user content exist.
12. Consent before analytics, session replay or marketing email; express consent for marketing email (CASL).
13. Account and data deletion work end to end: trace the code path, including files, backups and third parties.
14. Age rules in the app match the policy and the store rating.
15. Accessibility basics: labels and alt text, contrast, touch target size, keyboard use on web.
16. Licences for fonts, images and icons.
17. No dark patterns: cancelling is as easy as signing up; trial reminders if there are subscriptions.

## App stores (mobile)
Check Apple's App Review Guidelines and Google Play's policies as they are today (search the web; note the date read).
18. A reviewer demo account is ready (CHECK).
19. In-app account deletion.
20. A purpose string for every permission in the app config, matching real use.
21. Sign in with Apple, if any other social sign-in is offered.
22. No placeholder text, no mention of the other platform, real screenshots (CHECK).
23. Report and block for user content; visible support contact.
24. Tracking prompt (App Tracking Transparency) if tracking; the store privacy labels match what the code collects (CHECK).
25. Over-the-air updates only fix or tweak; no new features downloaded after review.

## Costs and resilience
26. Budget alerts or spending caps on every paid service (CHECK).
27. Public web traffic goes through a CDN or rate limiting.
28. Backups exist, and a restore has been tried (CHECK if not recorded).
29. Crash reporting or monitoring on, or off with a recorded reason.

## Store visuals (mobile, or a public site)
30. The store listing has everything it needs: an icon, screenshots in every size the stores currently require (check Apple's and Google's docs), and any feature graphic. Store screenshots must show the real app; generated art is only for promo images and videos. If anything is missing (CHECK), write ready-to-paste prompts for it from `docs/design.md` (direction, colours, type), one for an image generator (ChatGPT) and one for a video generator (Google Veo or Flow), list the exact sizes, and say the files go in `store-assets/`.

## Report
Write the full report to a file in the system temp folder (never the repo): FAILs first, then CHECKs, then PASS and N/A, one line each with its evidence. In chat, give the counts, every FAIL with its fix, and the CHECKs as a to-do list for Mohannad. Offer to draft issue text for the FAILs; he decides what to open. Release is ready when there are no FAILs and he has cleared every CHECK.
