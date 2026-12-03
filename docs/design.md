# Design: how the app looks and feels

Owner: Mohannad. Decided in the first design session, before any screen is built; every screen follows it. For an existing app, the design partner drafts it from the app as it is, and Mohannad confirms or changes it.

How it's decided: the design partner offers 2 or 3 visual directions, each with a clickable mockup of the main screen in `docs/mockups/` (plain HTML, opened in a browser). Mohannad picks one, mixes them, or asks for more. Aim for an app that looks designed on purpose: one clear direction that fits the subject, not a default template. Avoid the generic look (purple gradients, everything centred, emoji as icons, the same rounded card everywhere).

## Direction

"Instrument" (D-042). The app looks like a quiet measuring instrument: thin grid lines, small uppercase labels, big plain numbers. It should feel honest and calm, never like a trading or gambling app: no green or red, nothing flashing, no hype. Amber is used for one thing only, the Predict button. Results have no colour at all: yes, no and no change are told apart by shape and word.

Reference: `docs/mockups/home-c-instrument.html` is the source of truth for the home page.

## Colours

Every colour is a named token, with a light and a dark value. Text tokens have at least 4.5:1 contrast on `bg` and `surface` in both themes.

| Token | Light | Dark | Used for |
| --- | --- | --- | --- |
| `bg` | `#eeede9` | `#111110` | Page background, input background, timeframe keys |
| `surface` | `#f8f7f4` | `#1a1a18` | Modules, readout cells, dropdown, row hover |
| `ink` | `#141414` | `#ecebe6` | Text, thick rules, selected timeframe key, gauge bars, coin-flip line, focus outline, result marks |
| `muted` | `#5c5b56` | `#a3a29b` | Labels, hints, secondary text, pending result |
| `line` | `#cfcdc6` | `#34332f` | Hairlines between cells and rows, empty-value dashes (decoration only, never text) |
| `accent` | `#a35200` | `#f0a24a` | **Only** the Predict button background |
| `accent-ink` | `#ffffff` | `#141414` | Text and arrow on the Predict button |
| `error` | `#a3261c` | `#ff9d90` | Error message text and border |
| `error-soft` | `#f6e2de` | `#3a1d19` | Error message background |

- No success colour and no warning colour. A "yes" result is not green and a "no" result is not red (D-042). Results use ink and the marks under Components.
- `error` is used only for things that went wrong (a form error, the calendar not loading, "busy"). It is never used for a "no" result.
- Theme (D-046): follows the device's light or dark setting only (`prefers-color-scheme`). There is no theme switch on the page.

## Type

- Faces: **Archivo** (headings, body, big values) and **DM Mono** (labels, tickers, times, prices, percentages in lists). Both are free (SIL Open Font License).
- How the fonts are loaded (D-044): from font files in the repo, served by the app itself. Never from Google Fonts or any other outside service.
  - Only the Latin subset, as woff2 files: Archivo as a variable font with both the weight and the width axes (the wide caps need the width axis), and DM Mono 400 and 500.
  - Each `@font-face` uses `font-display: swap`, so text shows straight away in the fallback font.
  - Fallback stacks: Archivo, then `system-ui, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`. DM Mono, then `ui-monospace, "Cascadia Mono", Consolas, Menlo, monospace`.
  - A test checks that every font URL the pages reference returns the file, so a wrong path fails CI instead of quietly falling back (feature criterion 29).
  - The font licence files (SIL Open Font License) go next to the fonts.
  - Where (D-045): font files in `src/stock_predictor/static/fonts/`, served at `/static/fonts/`; the CSS in `src/stock_predictor/static/`.
- Wide caps: the wordmark, section titles, the Predict button and the big readout values use Archivo at weight 700 to 800, stretched wide (112% to 125%), uppercase.
- Small labels: DM Mono 500, uppercase, letter spacing 0.14em, in `muted`. Numbered steps use "01", "02", "03" in `ink`.
- Sizes (set in rem so they grow with the browser's text size; px shown at default): 11 (small uppercase labels only) / 13 (hints, secondary) / 15 (body) / 20 (section titles) / 24 (Predict, medium values) / 30 (wordmark) / 64 (big readout values; 48 on narrow screens).
- Weights: 400 body, 500 mono and labels, 600 result words, 700 to 800 wide caps.
- Numbers are shown as they are: 50% is "50%", never rounded or dressed up.

## Spacing and shape

- Spacing scale: 4 / 8 / 12 / 16 / 20 / 24 / 32 / 40 / 48 px.
- Corners: square everywhere (radius 0).
- No shadows. Blocks are separated by 1px hairlines in `line` (cells sit on a `line`-coloured background with a 1px gap, so the gaps are the grid lines). A 2px `ink` rule sits under the header and under the "Your predictions" title.
- Max content width 1180px, 24px side padding.
- Layout widths: three modules in a row from 981px; two plus a full-width Predict row from 641 to 980px; one column at 640px and below.

## Components

- **Header:** wordmark "STOCK / PREDICTOR" on two lines (links home), a one-sentence claim in `muted`, and a market readout with three small label/value pairs: Market (open, closed, or "hours unknown"), Now (day, date and time in ET), Next ("closes 16:00 ET" or "opens Fri 09:30 ET"). The time is when the page was built; it doesn't tick.
- **Primary button (Predict):** the only amber thing in the app. Full-width block, uppercase wide Archivo 700, arrow icon at the right, at least 96px tall in the three-column layout and 64px when stacked. While waiting it says "Predicting…", is disabled and marked busy, and ignores more presses (no double predictions).
- **Secondary button** (for example "Try again"): transparent, 1px `ink` border, DM Mono uppercase 12px, at least 44px tall.
- **Destructive button:** none in version one (nothing can be deleted).
- **Stock chooser:** a text box with a list that filters as you type, by ticker (starts with) or company name (contains), up to 8 matches. Arrow keys move, Enter picks, Escape closes, click picks. The active row is shown inverted (`ink` background). Once a stock is picked, the box shows "TICKER · Company name". No match: "No S&P 500 stock matches "…". Try the ticker, like AAPL." The box has a `bg` fill, a 1px `line` border and a 2px `ink` bottom edge.
- **Timeframe keys:** 72×64px square keys, with the code in DM Mono 20px ("15m") and the full name in tiny uppercase ("15 MINUTES"). The selected key is inverted (`ink` background). Timeframes that aren't allowed are hidden, not dimmed, and one hint line under the keys says why (D-043): "4 hours isn't offered right now: it would end after today's 16:00 ET close." or "15 minutes, 1 hour and 4 hours are offered only while the market is open, and only if they'd end by the close."
- **Readout panel** (below the form): four cells: Call (arrow plus UP or DOWN, big), Confidence (big %), Result due (time in ET, with "About 15 minutes after the timeframe ends."), Tested accuracy (% for this timeframe, with "Coin flip is 50%."). Below them, a gauge with two bars, "This call" and "Tested accuracy", on a 0 to 100 ruler with a dashed `ink` coin-flip line at 50. Then the notice and the prediction's link. When the timeframe has no test data (sample size 0, D-060), the Tested accuracy cell shows a dash and the gauge has no Tested accuracy bar; the This call bar and the dashed 50% line stay. Before any prediction, the cells show a dash in `line` and one sentence saying what to do.
- **Notice:** a small boxed "NOTICE" tag, then the D-019/D-031 text: "Experimental model, not financial advice. Tested accuracy for <timeframe>: <n>% (coin flip is 50%)." plus "Measured on test data, not real prices." when that applies. When the timeframe's sample size is 0, the percentage is replaced by "no test data yet", keeping the coin flip part: "Tested accuracy for 1 month: no test data yet (coin flip is 50%)." (D-060).
- **Result marks** (always next to the word, never alone): Yes = filled square. No = outlined square with a diagonal line. No change = outlined square with a short horizontal line. Pending = dashed outlined square, in `muted`. All in `ink`, no colour.
- **List rows ("Your predictions"):** columns Stock (ticker in mono plus company name) / Time (timeframe code) / Call ("UP 50%") / Made (time ET) / Result (mark, word, and below it either the start → end prices or "result ~<time>"). Each row is a link to `/p/<id>`. Hairline between rows. On narrow screens the columns wrap into two lines and the column headings are hidden. The browser keeps the newest 50 (D-048). A saved ID the server doesn't know shows once as "Not found" in `muted`, with no mark, and is then dropped (D-049).
- **Navigation:** none beyond the wordmark (home) and the row and readout links to `/p/<id>`.
- **Empty states:** a bold uppercase line ("NO PREDICTIONS YET") plus one plain sentence saying what will appear there.
- **Loading:** shown in place (the button text changes, or a list area says it's loading). No spinners that spin forever and no full-page loaders.
- **Errors:** shown inline, right under the control they're about, in an `error-soft` box with an `error` border and text, announced to screen readers. They say what happened and what to do. No pop-ups and no toasts.
- **Confirmations and toasts:** none in version one. The readout appearing is the confirmation that Predict worked.
- **Footer** (every page): "**Not financial advice.** An experiment with a simple model. Don't trade on it." plus a link to the source code on GitHub (D-019).

- **Status checks (D-047):** a pending prediction (on `/p/<id>` and in "Your predictions") checks for news every 60 seconds with htmx polling, but only while the tab is visible. It swaps in the new state when the start price arrives or the result is in, and stops once the prediction is scored. The check only reads our database and never triggers an Alpaca call. It doesn't count towards the Predict rate limit.

## Motion

- The readout fades in over 200ms when a prediction appears. Timeframe keys change colour over 150ms. Nothing else moves.
- Nothing loops, blinks, pulses or counts up. Prices and results never animate.
- When the device asks for reduced motion, all animation and transitions are off.

## Voice

- Plain, short and calm. Say what is true, including when the model is no better than a coin flip.
- Button labels say what happens: "Predict", "Try again".
- Results: "Yes", "No", "No change", "Pending" (matching D-002 and D-022).
- Times always carry "ET" (D-034), for example "15:27 ET today" or "Fri 4 Dec, 14:27 ET".
- Errors say what went wrong and what to do, never raw error text or codes:
  - "Choose a stock from the list first."
  - "Choose a timeframe."
  - "Can't check market hours right now, so no timeframe can be offered yet." with a "Try again" button (D-026).
  - "Busy right now: too many predictions this hour. Try again later." (D-027)
- Never: hype or trading words ("hot pick", "winning", "beat the market", "signal"), exclamation marks, emoji.

## Accessibility

- Touch targets at least 44px (timeframe keys are 72×64, Predict at least 64 tall).
- Text sizes in rem, so they grow with the browser's text size.
- Every control has a visible label. The stock chooser is a proper combobox (screen readers announce the list and the active option). The timeframe keys are real radio buttons in a fieldset with a legend.
- Colour is never the only signal: results use shape plus word, and errors use a box plus words.
- Focus is always visible: a 2px `ink` outline (D-042).
- The readout and error messages are announced when they appear (live regions).
- Contrast at least 4.5:1 for all text in both themes.

## Mockups

- Home page (chosen): [`docs/mockups/home-c-instrument.html`](mockups/home-c-instrument.html). Its yellow top bar is only for the mockup (switching states and theme) and is not part of the app.
- Prediction page `/p/<id>`, every state: [`docs/mockups/prediction-c-instrument.html`](mockups/prediction-c-instrument.html).
- The mockups load fonts from Google only because they're mockups. The app itself serves its own font files (D-044).
- Turned down, kept for reference: `home-a-notebook.html`, `home-b-forecast.html`, `home-c1-strict.html`, `home-c2-friendly.html`.
