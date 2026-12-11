# TWNN Studio test results

## Parallel sprint checkpoint

Candidate branch `codex/application-integration` from `main` at `b971ce7`. The test environment used real FFmpeg rendering on the existing Cloud CPU instance, Chromium and Linux WebKit. No new paid service, GPU runtime, or inference provider was used. The Railway workspace still reported `FREE`. The candidate branch has no Railway deployment.

| Check | Result |
|---|---|
| TypeScript and Vite production build | Passed |
| CPU production API and storage protocol test | Passed. A job without vocals reported a failure. A vocal plus an instrumental completed, returned separate stems, and exported a real mix. |
| Production progress | Polling observed analysis, vocal processing, mixing, mastering, verification, encoding, and saving in order. Queuing and planning can finish between polls. |
| Source preservation and processing | Downloaded original matched the input byte-for-byte. The processed vocal differed after decoding both files to the same PCM format. The master had audible signal after the speech ended. |
| WAV export | Complete decode. 12.000 seconds, stereo, 48 kHz, 24-bit PCM. FFmpeg measured −17.12 LUFS integrated and −6.14 dBTP on this fixture. |
| MP3 export | Complete decode. 12.024 seconds including encoder padding, stereo, 48 kHz, 256 kbps. |
| Chromium at 390 × 844 | Microphone fixture and upload runs passed including arrangement playback, mix controls, latency and clip nudging, production, exports, restores and deletion. |
| Linux WebKit at 390 × 844 | Upload and mobile production flow passed. |
| Claude dispatch | The relay returned HTTP 429. No Claude branch or results were received. The published contract remains the handoff. |

## Reproduce

Start the studio using [BUILD_PLAN.md](BUILD_PLAN.md). The fixture is an 11-second public speech excerpt from whisper.cpp at `b0a11594aec50892a02cd8d129eee2dfe93a8bb8`. Its SHA-256 is checked in the workflow. The test script generates its own 12-second instrumental. Both are test inputs for a spoken-word mix.

```sh
curl -fsSL https://raw.githubusercontent.com/ggml-org/whisper.cpp/b0a11594aec50892a02cd8d129eee2dfe93a8bb8/samples/jfk.wav -o /tmp/twnn-voice.wav
python -m tests.production_smoke --voice /tmp/twnn-voice.wav --output /tmp/twnn-mix
node tests/mobile-smoke.cjs chromium /tmp/twnn-voice.wav /tmp/twnn-mix/instrumental.wav mic
node tests/mobile-smoke.cjs chromium /tmp/twnn-voice.wav /tmp/twnn-mix/instrumental.wav upload
```

The output directory contains the original vocal, processed vocal, instrumental, and finished WAV and MP3. Browser tests need Playwright and Chromium installed. The GitHub workflow uses standard public-repository runners and supplies the pinned browser tooling.

## Remaining verification

- Physical iPhone Safari capture, audio routing, AirPods latency, and Files export.
- Claude’s audio-engine branch and its independent generated-layers, mastering, and quality results.
- ACE-Step XL Base with the music LM and a free inference runtime. Model card metadata was reviewed. The current Cloud machine exposes no NVIDIA device and no free GPU run was performed.
- Acceptance listening using a representative sung or freestyle performance. The current fixture verifies real production and the exact output formats.
