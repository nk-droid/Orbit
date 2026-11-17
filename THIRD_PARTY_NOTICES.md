# Local vision dependencies and models

Orbit’s platform dependencies retain their upstream notices. Local screen awareness adds:

- [Transformers.js](https://github.com/huggingface/transformers.js), Apache License 2.0, pinned to `3.8.1`; ONNX Runtime retains the notices included with its distribution.
- [SmolVLM-500M-Instruct](https://huggingface.co/HuggingFaceTB/SmolVLM-500M-Instruct), copyright Hugging Face, Apache License 2.0, revision `753c1752602b5e739af7a7fa6947a635051897a3`. The public ONNX q8 weights are downloaded separately into the browser cache.
- [Ollama](https://github.com/ollama/ollama), MIT License, installed separately on macOS.
- [Qwen3-VL 2B](https://ollama.com/library/qwen3-vl:2b), copyright Alibaba Cloud, Apache License 2.0. The original model weights are downloaded separately by Ollama.
- [LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM), Apache License 2.0; [FastVLM-0.5B](https://huggingface.co/litert-community/FastVLM-0.5B), Apple Machine Learning Research Model License. See [Android notices](frontends/android/THIRD_PARTY_NOTICES.md) for pinned versions.

The downloaded model weights are not committed or bundled in Orbit’s application source. Full license information and any model limitations are provided by the linked publishers.

## Frontend graph libraries

[Recharts](https://github.com/recharts/recharts), MIT License, version `3.10.1`, renders web graphs; [react-is](https://github.com/facebook/react), MIT License, version `19.2.0`, supplies React element checks. Transitive dependencies retain their upstream notices. [Vico](https://github.com/patrykandpatrick/vico), Apache License 2.0, version `3.1.0`, renders Android graphs. macOS uses Apple’s system Swift Charts framework. The web-only `jsdom:27.4.0` development test dependency uses the MIT License and is not bundled into the production app.
