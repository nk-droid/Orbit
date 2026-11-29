# Orbit diagram artwork

1. [Documentation index](../README.md)
2. [System overview](../architecture/flows.md)

The documentation uses self-contained SVG images from [`docs/assets/diagrams/`](../assets/diagrams/). They share Orbit's dark canvas, cyan accents, rounded cards and readable typography. Each image has a descriptive title and an accessible text description.

## Update an image

The source of truth is [`catalog.json`](catalog.json). Each entry records the document and section using the image, plus its nodes and connections, numbered events or illustrated steps. The four overview images use dedicated compositions in [`render.mjs`](render.mjs).

With Node.js 22.12+ installed, run these commands from the repository root:

```sh
cd docs/diagrams
npm ci
npm run render
npm run check
cd ../..
```

The renderer writes the SVG assets and the check command verifies that the committed images match their source. The layout engine is pinned in `package-lock.json`; it runs locally during artwork generation.

## Visual conventions

| Element | Meaning |
| --- | --- |
| Cyan | Client interaction, request flow and application coordination |
| Lavender | Models and cloud inference |
| Mint | Local/private data, persistence and verified outcomes |
| Amber | User decisions, consent and approval |
| Rose | Explicit error, cancellation or recovery outcomes |
| Numbered timeline | Ordered interactions, with source and receiving components |
| Dashed connector | A conditional path, recovery path or feedback loop |

Keep labels concise, preserve decision conditions and include the relevant privacy and ownership boundaries. Open changed images at full size when reviewing connector routes and text.
