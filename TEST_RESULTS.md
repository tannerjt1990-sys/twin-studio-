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

## Review candidate, 2026-12-12

| Check | Result |
|---|---|
| Lead-only CPU render | Passed. The default produced the recorded vocal and instrumental. The 12.0-second WAV measured −17.09 LUFS and −6.02 dBTP. |
| Opt-in CPU layers | Passed for highs, lows, doubles, harmonies and ad-libs. Each file decoded and contained non-silent audio different from the source. The API soloed a generated harmony, restored the earlier version, and saved an approved default style. The original vocal download remained byte-for-byte identical. |
| Private storage | The final layered API test used the real Commander j storage broker from an isolated application instance, including project cleanup. |
| Layered master | 12.0 seconds, 48 kHz stereo 24-bit WAV at −17.25 LUFS and −5.28 dBTP. The 256 kbps MP3 decoded at 12.024 seconds with padding. No peak correction was needed on this mix. |
| Musical analysis | Optional Librosa estimated 117.5 BPM for the 120 BPM synthesized beat, measured 219.9 Hz for the 220 Hz tone, classified a C-major test chord, and selected different third intervals for A minor and A major. These are fixture checks, not validation against a range of sung takes. |
| Local Qwen3 | Ran Qwen3-0.6B Q8 through llama.cpp on CPU. The requested bright, dry lead-only plan rendered and decoded 11.0 seconds from the public speech fixture. It measured −16.58 LUFS and −5.34 dBTP. |
| ACE-Step adapter | The transport test verified the duration, BPM and key parameters and download handling against a test HTTP fixture. No model generated that fixture. |
| Physical iPhone | Unverified. Browser tests do not establish device audio routing or microphone timing. |

### Reproduce additional checks

Add `--layers` to the production-smoke command and choose a separate output directory to get all five vocal files, the original, processed vocal, beat, and both exports. Run `python -m tests.audio_intelligence_smoke` after installing the optional pinned music dependencies. The mobile smoke script also accepts `upload-layers` in Chromium to exercise the controls and independent playback.

### Free inference constraints

The Cloud host has no NVIDIA device. The [official free ACE-Step 1.5 Space](https://huggingface.co/spaces/ACE-Music/Ace-Step-v1.5) reported ZeroGPU hardware and only `acestep-v15-xl-turbo` in its model selector on inspection. XL Base and the music LM have not run end to end. Beat-phase alignment and listening sign-off with an artist performance remain open. The wired CPU fallback uses FFmpeg and Rubber Band. No paid resources were added.

A separate [XL Base community demo](https://huggingface.co/spaces/DXMatrix/acestep-v15-xl-base-demo) reported `PAUSED`, no current GPU hardware, and HTTP 503 at its Gradio API. It supplied no generation evidence.

### Optional CPU effects and reference mastering

A local CPU render used DeepFilterNet v0.5.6, DASP-PyTorch 0.0.1 with CPU Torch 2.7.1, and Matchering 2.0.6 together. The input was the same recorded speech with a synthetic beat. The previous independently rendered layered mix supplied the test reference. The finished 12-second WAV measured −16.3 LUFS and −5.9 dBTP with FFmpeg's EBU R128 meter. The production smoke test verified WAV and MP3, retained the original recording, and confirmed Matchering as the mastering provider. Run it with `--reference /path/to/authorized-reference.wav` against an instance with the optional providers enabled.
