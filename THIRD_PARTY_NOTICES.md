# Local vision dependencies and models

Orbit’s platform dependencies retain their upstream notices. Local screen awareness adds:

- [Firebase JavaScript SDK](https://github.com/firebase/firebase-js-sdk), Apache License 2.0, supplies the on-device inference adapter. Gemini Nano is supplied separately by Chrome under Google's applicable terms; it is not bundled with Orbit.
- macOS uses Apple's system Vision and Foundation Models frameworks. Apple Intelligence downloads and manages its on-device model under Apple's applicable terms; it is not bundled with Orbit.
- [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM), Apache License 2.0; [FastVLM-0.5B](https://huggingface.co/litert-community/FastVLM-0.5B), Apple Machine Learning Research Model License. See [Android notices](frontends/android/THIRD_PARTY_NOTICES.md) for pinned versions.

The downloaded model weights are not committed or bundled in Orbit’s application source. Full license information and any model limitations are provided by the linked publishers.

## Frontend graph libraries

[Recharts](https://github.com/recharts/recharts), MIT License, version `3.10.1`, renders web graphs; [react-is](https://github.com/facebook/react), MIT License, version `19.2.0`, supplies React element checks. Transitive dependencies retain their upstream notices. [Vico](https://github.com/patrykandpatrick/vico), Apache License 2.0, version `3.1.0`, renders Android graphs. macOS uses Apple’s system Swift Charts framework. The web-only `jsdom:27.4.0` development test dependency uses the MIT License and is not bundled into the production app.

## Documentation artwork

The documentation diagrams embed third-party product logos, stored with their sources in [`docs/diagrams/brand-icons/`](docs/diagrams/brand-icons/README.md). The logos and product names are trademarks of their respective owners. They identify the technologies Orbit works with, do not imply endorsement, and are not covered by Orbit's license.

The diagram renderer uses [elkjs](https://github.com/kieler/elkjs), EPL-2.0 OR GPL-3.0-or-later, version `0.12.1`, and [opentype.js](https://github.com/opentypejs/opentype.js), MIT License, version `1.3.4`. They are development tools and are not bundled into the apps.
