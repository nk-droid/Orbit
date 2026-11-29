# Orbit diagram artwork

1. [Documentation index](../README.md)
2. [System overview](../architecture/flows.md)

The documentation uses self-contained SVG images from [`docs/assets/diagrams/`](../assets/diagrams/). They share a dark canvas, layered charcoal cards, light text, colored section headers and clear orthogonal arrows. Technology components use the vendors' original logos and brand colors; action and state icons use light strokes. The Orbit logo retains its cyan planet and ring with an amber satellite. Each image has a descriptive title and an accessible text description.

The [brand asset sources](brand-icons/README.md) record the original vendor downloads. The renderer embeds these assets directly in each SVG, including their native colors and gradients. Artwork generation runs locally without network access.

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
| Blue | Client interaction, request flow and application coordination |
| Violet | Models, inference and section headings |
| Green | Local/private data, persistence and verified outcomes |
| Amber | User decisions, consent and approval |
| Red | Explicit error, cancellation or recovery outcomes |
| Numbered timeline | Ordered interactions, with source and receiving components |
| Dashed connector | A conditional path, recovery path or feedback loop |

Keep labels concise, preserve decision conditions and include the relevant privacy and ownership boundaries. Open changed images at full size when reviewing connector routes and text.

Arrowheads sit clear of card borders, with dedicated lanes for return paths. Flows that reach the same terminal marker join before a single arrowhead. Preserve enough space between bends, labels and component boundaries for the complete arrowhead to remain visible.
