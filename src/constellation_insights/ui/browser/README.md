# Notebook browser components

`ci.ui` produces the public HTML tags and JSON payloads in `../linked.py`.
`runtime_bundle()` packages this directory according to `bundle.json` into one classic
script. This works in Marimo's editor, served notebook frames and embedded output
without a separate module server or build step. Keep the manifest as the single
source of script order; the Node tests assemble that same graph.
Notebooks with host metadata reference
`/assets/workspace-runtime.js?v=<content revision>`. Studio and editor sessions
without that metadata register the same bytes once as a Marimo virtual file.
Both reuse the script across updates; standalone exports embed it. The active
session chooses the URL; only the script content is cached in Python.

The bundle has one private closure per rendering document. `workspace.js` is its
composition root: it creates the state and runtime, supplies their interfaces to
the domain modules, and registers the existing `ci-*` elements. If another output
loads the script, registration and document listeners are reused. The factories
are private implementation boundaries, not new APIs for notebooks.

| Module | Owns | Boundary |
| --- | --- | --- |
| `state.js` | Committed record choices, local cursor/brush state, write acknowledgements and host protocol | DOM-free; control and transport operations are injected |
| `runtime.js` | Mounting, Marimo control discovery, shadow-root themes and common selection gestures | Supplies `Component`, the host connection, formatting and interaction helpers |
| `catalogs.js` | Catalog paging and selected-record details | Reads its own payload and selection state |
| `charts.js` | UTC axes, time-series geometry, gaps, marker piles and brushing | Publishes cursor/brush changes through its workspace store |
| `bindings.js` | Native table replies, marks in custom HTML or SVG, Python result freshness, Atlas ports and URL/view adapters | Translates external protocols into store and host operations |
| `solar.js` | Disk replay, forecast, Kp and activity components | Receives the shared replay/solar libraries explicitly |

`components.css` holds shared controls and catalog/chart styles; `solar.css`
holds disk-specific styles. The original forecast/activity renderers and their
styles remain reusable under `assets/`. `solar-reports.js` adapts their lookups to
the calling component's shadow root, and `solar-reports.css` supplies the notebook
presentation. Do not copy those scientific/rendering algorithms into this folder.

Domain views own only their shadow DOM. Selection identifiers and store
operations connect them; they never query another view's DOM. Runtime theme
bridges and binding adapters explicitly inspect native Marimo controls to apply
styles and exchange reactive values. A workspace
owns its temporary cursor and brush, while committed choices are shared within
the notebook document so Python has one authoritative control per selection.

Unmounting must release observers, animation frames, ports and temporary hover
ownership. A replaced port cannot publish queued messages. Theme bridges must
release removed Marimo controls even when the surrounding study remains mounted.
These cases are covered by `workspace-lifecycle.test.cjs`; state, charts, solar
replay and report tests also run through the shipped bundle rather than copied
component classes.
