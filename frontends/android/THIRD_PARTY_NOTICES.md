# Android dependencies

Hey Orbit uses [Vosk](https://github.com/alphacep/vosk-api), copyright Alpha Cephei Inc., licensed under the [Apache License 2.0](https://github.com/alphacep/vosk-api/blob/master/COPYING). Version: `com.alphacephei:vosk-android:0.3.75`.

The bundled [vosk-model-small-en-us-0.15](https://alphacephei.com/vosk/models) English speech model is licensed under Apache License 2.0 by its publisher. The original model README is preserved in the generated asset. Orbit constrains its grammar to detect a wake phrase; the model weights are unmodified. The distribution also includes a copy of the Apache License 2.0.

Vosk's Android binding uses [JNA 5.18.1](https://github.com/java-native-access/jna/tree/5.18.1), which is dual-licensed under LGPL 2.1 or later and Apache License 2.0. Orbit uses the Apache License 2.0 option. Upstream dependency notices remain in their packaged artifacts.

Typeface notices are bundled separately under `assets/fonts/`.

## Local screen analysis

[LiteRT-LM](https://github.com/google-ai-edge/LiteRT-LM), copyright Google LLC, is used under Apache License 2.0. Orbit pins `com.google.ai.edge.litertlm:litertlm-android:0.19.1`. Upstream notices remain in its packaged artifacts.

The separately downloaded [FastVLM-0.5B LiteRT model](https://huggingface.co/litert-community/FastVLM-0.5B) is derived from Apple’s FastVLM and published under the [Apple Machine Learning Research Model License](https://huggingface.co/apple/deeplabv3-mobilevit-small/blob/main/LICENSE). Revision: `460013246392191f8532e45e518576bb6513eace`. Orbit verifies the converted weights without modifying them. Model bytes are not bundled in the APK.

Qwen2-VL-2B was also evaluated during development under Apache License 2.0, revision `917cf0c90748a37ac1a2711105e3b9a9732c086e`, but is not the phone’s default.

The explicit debug-only Gemini Nano compatibility experiment uses Google’s `com.google.mlkit:genai-prompt:1.0.0-beta5`, subject to the [ML Kit terms](https://developers.google.com/ml-kit/terms) and [GenAI additional terms](https://developers.google.com/ml-kit/genai/terms). It is not part of release builds and does not provide a cloud inference fallback.

## Graph rendering

[Vico](https://github.com/patrykandpatrick/vico), copyright Patryk Goworowski and Patrick Michalik, is used under Apache License 2.0, pinned at `com.patrykandpatrick.vico:compose:3.1.0`. Its upstream notices remain in packaged artifacts.
