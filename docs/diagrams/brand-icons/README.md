# Technology artwork

1. [Diagram artwork](../README.md)
2. [Documentation index](../../README.md)

The diagrams embed vendor artwork with its original geometry, colors and gradients. Each asset is stored locally and recorded in [`manifest.json`](manifest.json) with its source URL, media type and SHA-256 hash. [`brand-icons.mjs`](../brand-icons.mjs) verifies these hashes and embeds the files into the generated SVG images.

| Technology | Original asset source |
| --- | --- |
| Firebase | [Firebase brand assets](https://firebase.google.com/static/downloads/brand-guidelines/SVG/logo-logomark.svg) · [Brand guide](https://firebase.google.com/brand-guidelines) |
| Kiro | [Kiro application icon](https://kiro.dev/icon.svg) |
| FastAPI | [FastAPI documentation icon](https://fastapi.tiangolo.com/img/favicon.png) |
| SQLite | [SQLite banner artwork](https://sqlite.org/images/sqlite370_banner.svg) |
| GitHub | [GitHub icon for dark backgrounds](https://github.githubassets.com/favicons/favicon-dark.svg) |
| Slack | [Slack brand icon](https://a.slack-edge.com/1f40066/marketing/img/nav/logo.svg) |
| Notion | [Notion application icon](https://www.notion.so/images/logo-ios.png) |
| Gemini | [Google Gemini product icon](https://www.gstatic.com/images/branding/productlogos/gemini/v1/192px.svg) |
| Chrome | [Google Chrome logo](https://www.google.com/chrome/static/images/chrome-logo.svg) |
| Google | [Google product mark](https://www.gstatic.com/images/branding/googleg/1x/googleg_standard_color_128dp.png) |
| Gmail | [Google Gmail product icon](https://www.gstatic.com/images/branding/product/2x/gmail_2020q4_48dp.png) |
| Google Maps | [Google Maps product icon](https://fonts.gstatic.com/s/i/productlogos/maps/v7/192px.svg) |
| Android | [Android robot artwork](https://developer.android.com/static/images/brand/android-head_flat.svg) · [Brand guide](https://developer.android.com/distribute/marketing-tools/brand-guidelines) |
| Python | [Python icon](https://www.python.org/static/opengraph-icon-200x200.png) · [Logo resources](https://www.python.org/community/logos/) |
| TypeScript | [TypeScript application icon](https://www.typescriptlang.org/icons/icon-512x512.png) · [Brand guide](https://www.typescriptlang.org/branding/) |
| Kotlin | [Kotlin icon](https://kotlinlang.org/assets/images/favicon.svg) · [Brand assets](https://kotlinlang.org/docs/kotlin-brand-assets.html) |
| Swift | [Swift artwork](https://www.swift.org/assets/images/swift.svg) |
| Apple | [Apple navigation artwork](https://www.apple.com/) |
| Playwright | [Playwright logo](https://playwright.dev/img/playwright-logo.svg) |
| React | [React logo for dark backgrounds](https://react.dev/images/brand/logo_dark.svg) |
| Model Context Protocol | [MCP logo for dark backgrounds](https://raw.githubusercontent.com/modelcontextprotocol/docs/main/logo/dark.svg) |
| LiteRT | [Google AI Edge LiteRT artwork](https://raw.githubusercontent.com/google-ai-edge/LiteRT/main/docs/sources/litert_logo.png) |
| Gradle | [Gradle elephant artwork](https://gradle.org/assets/images/homepage/gradlephant.svg) |

## Standalone marks

The Swift, MCP and LiteRT assets include their wordmarks. Viewports in the manifest select the standalone marks while preserving the embedded source bytes. The Python viewport uses the existing transparent padding around its mark. The Apple mark comes from the vendor's navigation SVG, displayed on a white badge with its original black fill.

SQLite's standalone mark uses the database and feather paths from the official banner, with its original gradient. The complete source artwork is retained in [`originals/sqlite.svg`](originals/sqlite.svg). A white badge preserves the contrast of its original navy details.

## Update an asset

Download the artwork from the vendor, retain its native format and colors, and update the corresponding source URL and SHA-256 hash in the manifest. Run `npm run render` and `npm run check` from `docs/diagrams`, then inspect the generated images at their normal reading size. Technology artwork uses its native palette; diagram layers and connectors use the shared diagram palette.
