# Graph cards

1. [Documentation index](../README.md)

Graph cards are available on web, Android, macOS and iOS. Apple targets share `ChartCardView.swift`; iOS uses the same validation and Swift Charts renderer. Chart generation uses cloud Live; rendering is local.

Ask Orbit by voice or text to generate a graph. It returns a `show_task_card` request with `kind: chart` and structured labels, numeric series, and provenance. Each frontend validates the payload and draws the graph in the existing glass task-card deck. No separate graph screen, backend plotting service, model-written JavaScript, HTML, or chart image is required.

Try:

- “Generate an illustrative bar chart of daily steps for Monday, Tuesday, and Wednesday: 3200, 4800, 4100.”
- “Show two example weekly sales series as a line chart. Label the data as illustrative.”
- “Plot an illustrative area chart of study hours over the last seven days.”
- “Show a donut chart using these values: rent 1200, food 400, transport 200.”
- “Plot a sine wave using 20 evenly spaced samples between zero and two pi.”

Start a new voice conversation after updating native apps so the model receives the new tool declaration. Refresh an already open web tab. Normal typed input still works with the microphone off.

## Graph generation flow

The model generates chart data in the cloud. The frontend validates and renders it locally; a chart is not evidence that a local model generated the numbers or that a provider action succeeded.

```mermaid
flowchart TD
    User["Voice or typed graph request"] --> Live["Cloud Gemini Live generates labels, numeric series, and data origin"]
    Live --> Tool["show_task_card with kind chart"]
    Tool --> Validate{"Bounded chart payload is valid?"}
    Validate -->|"No"| Reject["Return an error; do not render model code"]
    Validate -->|"Yes"| Card["Session-only graph card"]
    Card --> Web["Web: Recharts SVG"]
    Card --> Android["Android: Vico Compose chart"]
    Card --> Mac["macOS: Swift Charts"]
    Web --> View["Graph, origin label, legend, and Show data table"]
    Android --> View
    Mac --> View
```

Private screen answers are not fed into this cloud graph flow. Model-reported `sourced` attribution remains a model claim; it is not an authenticated Google result. No arbitrary scripts, HTML, callbacks, or remote chart URLs are accepted.

## Renderers and behavior

| Platform | Frontend renderer | Interaction |
| --- | --- | --- |
| Web | [Recharts](https://recharts.github.io/) 3.10.1 with React 19 | Responsive SVG, value tooltips, legends, expandable data table; library loaded only when a graph is displayed |
| Android / Kotlin | [Vico](https://github.com/patrykandpatrick/vico) 3.1.0 | Native Compose chart, legends, expandable horizontally/vertically scrollable data table; compatible with the existing SDK 36 setup |
| macOS / Swift | [Swift Charts](https://developer.apple.com/documentation/charts) | Native line/bar/area/sector marks, legends, accessible mark labels, expandable data table; no new Swift package |

All clients support line, grouped bar, unstacked area, pie, and donut charts. Up to four series can share a Cartesian plot. A pie/donut uses one nonnegative series with a positive total. Zero pie values remain in the legend/table and have no visible slice. Missing Cartesian values remain missing; lines and areas do not connect across gaps or replace them with zero. Cartesian axes include zero and share the same domain policy across devices.

X categories are ordered text labels. They are not a continuous numeric/time axis; mathematical functions should use evenly spaced samples. There is no scatter plot, logarithmic axis, stacking control, chart editor, image export, or arbitrary code execution in this version.

Cards support the existing minimize, restore, dismiss, and clear controls. Their data stays in the current workspace, and are never closed automatically (see [task cards](task-cards.md)). Asking for several graphs at once ("show me 10 graphs") makes one `show_task_card` call per graph in the same turn, up to the 16-card cap. `./scripts/run-macos.sh --check-many-charts` checks this against real Gemini Live: on 22 November 2026, with the current instruction, 6 of 6 runs showed exactly 10 charts in one batch. Before the instruction asked for multiple cards, the model refused and offered to go one by one. A looser version of the instruction once produced 20 calls (16 shown, 4 refused at the cap). Signing out or recreating the workspace clears them. Stopping/reconnecting voice alone does not clear graph cards. Graphs are not saved history and are not synchronized across devices.

## Data generation and origin

Graph generation uses the normal **cloud Firebase AI Logic Live model** for a voice/typed request. The resulting data is rendered on the frontend. The card tool’s `localOnly` result means session-only presentation; it does not mean the generating model ran on-device.

Every graph shows a data-origin label:

- `illustrative`: “Illustrative data · generated by Orbit” for invented/examples/hypotheticals.
- `provided`: “User-provided data · formatted by Orbit.”
- `calculated`: “Calculated by Orbit” for derived values, such as sampled functions.
- `sourced`: “Source stated by Orbit,” with required plain-text attribution. This is model-reported attribution, rather than a trusted provider success badge.

The model is instructed to request actual data when unavailable and to avoid inventing connected-service statistics. Numerical derivations are generated by the model; a chart is not evidence that data was independently verified or an external action executed.

Screen-awareness privacy remains separate: images, OCR, and local screen answers are not sent to the graph-generating cloud conversation. Private screen analysis does not automatically call the graph tool.

## Payload

```json
{
  "kind": "chart",
  "title": "Daily steps",
  "body": "An illustrative three-day example.",
  "chart": {
    "type": "bar",
    "dataKind": "illustrative",
    "labels": ["Mon", "Tue", "Wed"],
    "series": [{"name": "Steps", "values": [3200, 4800, 4100]}],
    "xLabel": "Day",
    "yLabel": "Steps",
    "unit": "steps"
  }
}
```

The contract is in `shared/schemas/task-card.schema.json`; the model instructions are in `shared/config/card-tool.json`. Each client enforces validation before adding a card:

- Required title/body retain the existing 120/1,200 Unicode-code-point limits.
- 1–60 unique category labels, each 1–80 code points. Pie/donut: at most 12.
- 1–4 uniquely named series, each with exactly one value per category. Pie/donut: one series.
- Values must be finite numbers within ±1 trillion. Numeric strings, booleans, NaN/infinity, all-missing series, invalid pie values, and mismatched lengths are rejected.
- Optional x/y labels: 80 code points; unit: 32; source: 160. Sourced data requires attribution.
- Unknown fields, model-supplied render code/callbacks/URLs to load, trusted status/action IDs, and mixed checklist/chart payloads are rejected. Displayed labels/source text are plain text.

Successful requests return `displayed`, `cardId`, `localOnly: true`, and `externalActionExecuted: false`. The Live controllers deduplicate repeated call IDs. Chart data cannot bind reminder or Google actions.

## Checks

Shared good/bad payload fixtures: `shared/fixtures/charts.json`.

```sh
npm --prefix frontends/web run test:cards
npm --prefix frontends/web run test:charts
npm --prefix frontends/web run test:assistant
npm --prefix frontends/web run build
./scripts/run-android.sh --build-only
./scripts/run-macos.sh --check-chart
```

The web render check uses a simulated DOM to verify all five SVG renderers, data-table rows, and text escaping. It is a component test, not a live-browser visual check. Android unit tests cover the shared chart validation vectors and missing values. The Mac Live check uses synthetic requested numbers with microphone capture off, diagnostic playback muted, and no provider actions; it verifies an actual model-generated chart card plus a spoken reply.

On the Samsung S23 FE, the installed app was also checked through its normal typed-input UI: Firebase Live generated an illustrative bar chart, the native chart appeared, and expanding “Show data” displayed all three requested values (3,200, 4,800, 4,100). This check used no microphone or screen capture.

For an offline native layout render, compile/run `scripts/render-chart-preview.swift` with `ChartData.swift`, `ChartCardView.swift`, and `OrbitGlass.swift`. It draws the fixture views directly to `.cache/chart-preview.png`, without capturing any screen/window. The pure Swift validator can be checked by compiling `scripts/check-chart-data.swift` with `ChartData.swift`.
