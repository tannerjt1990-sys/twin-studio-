# Test results

Automated software tests only. **None of these results come from a physical iPhone.** Device checks still required are listed at the end of `WORK_ASSIGNMENTS.md`.

## Audio engine (Claude), branch `claude/audio-engine`, 2026-12-11

Environment: cloud Linux container, 2 vCPU x86_64, Python 3.13, numpy 2.2.6, FFmpeg with Rubber Band and LAME, Google Chrome via Playwright.

### Unit and integration tests

`python -m pytest tests/audio -q` → **15 passed** in 56 s.

| Test | Checks |
|---|---|
| `test_loudness_matches_ffmpeg` | numpy BS.1770 loudness within 0.5 LU of FFmpeg `loudnorm` |
| `test_limiter_keeps_ceiling_without_delay` | peaks held under −1.5 dBFS, untouched audio unchanged and not shifted |
| `test_level_match_brings_quiet_take_to_target` | take 20 dB below normal level → −16 ±1 LUFS with more than 10 dB of gain, peak ≤ −1 dBFS |
| `test_bleed_removed_and_voice_kept` × 7 scenarios | sync < 2 ms, beat down > 12 dB in vocal gaps, SI-SDR up > 8 dB, voice level within ±2 dB, spectral distortion reduced |
| `test_quiet_bleed_does_not_damage_voice` | voice not made worse when the beat is quieter than the voice |
| `test_phone_echo_canceller_case_keeps_sync_and_voice` | sync still measured when the phone already removed most bleed; voice not damaged |
| `test_headphone_take_is_left_alone` | no bleed → output identical to input |
| `test_process_take_writes_safe_files_and_keeps_raw` | raw take byte-identical after processing; `level.wav` and `clean.wav` ≤ −1 dBFS; cleaned take at −16 ±1 LUFS |
| `test_upload_hook_returns_contract_fields` | real FastAPI upload: contract fields present, measured offset within 3 ms of truth, all four media URLs served, headphone take skips the search and keeps the UI offset, produce uses the beat's `suggested_gain` |

### Bleed removal on synthetic speaker recordings

`python -m tests.audio.bench`. Each take is 24 s: a synthesized 90 BPM beat played through a simulated phone speaker (weak below 400 Hz, optional overdrive), two speaker paths into a simulated room (direct sound, reflections, decaying tail), system latency, microphone noise, then AAC 128 kbps encoding like iPhone MediaRecorder. The voice is espeak-ng speech at a raw phone level (−24 dBFS RMS). The UI's offset estimate is deliberately 60–120 ms off.

- **Beat cut in gaps:** how much quieter the take gets where the voice is silent (only beat there).
- **SI-SDR:** how close the output is to the voice alone. Higher is better; negative means the beat is louder than the voice.
- **Voice level change:** whether words lost level. Near 0 is good.
- **Spectral distortion:** tone difference from the voice alone in voice-active frames. Lower is better.

| Scenario | Cleaned | Sync error (ms) | Beat cut in gaps (dB) | Vocal SI-SDR before → after (dB) | Voice level change (dB) | Spectral distortion before → after (dB) | Time (s) |
|---|---|---|---|---|---|---|---|
| baseline: beat 6 dB over voice, 120 ms latency | yes | 0.01 | 17.0 | -7.7 → 6.7 | -0.4 | 11.05 → 6.17 | 3.08 |
| loud beat: 12 dB over voice | yes | 0.01 | 14.8 | -13.3 → -1.0 | 0.6 | 14.06 → 8.01 | 2.84 |
| quiet beat: 6 dB under voice | yes | 0.01 | 6.2 | 4.3 → 6.6 | -0.9 | 5.92 → 5.95 | 3.09 |
| long latency: 300 ms (Bluetooth-like) | yes | 0.01 | 15.9 | -7.9 → 5.7 | -0.3 | 10.88 → 6.14 | 3.07 |
| short latency: 40 ms | yes | 0.01 | 16.5 | -7.7 → 6.0 | -0.4 | 10.74 → 6.27 | 2.89 |
| reverberant room: RT60 0.6 s | yes | 0.01 | 17.4 | -7.7 → 6.8 | -0.4 | 11.14 → 6.22 | 2.79 |
| speaker distortion | yes | 0.01 | 17.5 | -10.6 → 4.3 | -0.3 | 12.64 → 6.8 | 2.8 |
| phone moves during take | yes | -0.02 | 16.8 | -7.7 → 6.0 | -0.4 | 10.92 → 6.45 | 2.87 |
| female voice | yes | 0.01 | 14.6 | -7.9 → 4.3 | -0.5 | 11.16 → 6.49 | 2.93 |
| phone echo canceller already on | no | 0.01 | 0.0 | 15.4 → 15.4 | 0.1 | 3.09 → 3.09 | 2.82 |
| headphones: no bleed | no | — | 0.0 | 29.9 → 29.9 | -0.0 | 0.81 → 0.81 | 0.05 |

Processing speed: about 0.12 × the take length on this 2-vCPU machine (a 3-minute take ≈ 22 s).

What the numbers say:
- Sync from the leaked beat is exact to a fraction of a millisecond in every speaker case, including 300 ms Bluetooth-like latency and a moving phone.
- The beat drops 15–17.5 dB in the gaps, and the voice goes from buried (SI-SDR −8 to −13 dB) to clearly on top (+4 to +7 dB) without losing level (within 1 dB).
- When the beat is already quieter than the voice, the engine removes less and keeps the voice intact.
- When the phone's own echo canceller has already removed most of the bleed, the engine leaves the take alone but still measures sync.
- Headphone takes are detected as bleed-free and untouched.

Known limits: some drum transients and a low bass remnant remain audible in the gaps (visible in spectrograms). The linear stage reaches about 27 dB on bleed alone and about 16 dB while the voice is present, so a sub-band adaptive filter is the next step for deeper cancellation (A2 follow-up).

### Mix balance after Produce

Cleaned baseline take through the vocal chain, then mixed with the beat at its `suggested_gain`:

| Style | Vocal channel gain | Vocal over beat (LUFS difference) | Vocal stem peak |
|---|---|---|---|
| Clean | 1.512 | +4.0 dB | −1.1 dBFS |
| Warm | 1.640 | +4.0 dB | −1.7 dBFS |
| Atmospheric | 1.473 | +4.0 dB | −1.3 dBFS |
| Punchy | 1.680 | +4.0 dB | −1.3 dBFS |

Before these changes, the same raw take would have sat about 15 dB under the beat.

### Regression: existing phone-viewport browser test

`node tests/mobile-smoke.cjs chromium VOICE.wav BEAT.wav` against this branch, at 390 × 844 with touch:
- microphone fixture → **passed** (record, preview, produce, mix, nudge, WAV + MP3 export, session isolation, restore, delete)
- `upload` mode → **passed**

### Listening samples

Before, after and voice-only WAVs for the baseline, loud-beat, speaker-distortion and phone-canceller scenarios are produced by `python -m tests.audio.bench --samples DIR` and published on a private listening page for the owner.

### Audio engine v2 on 468ac9c, 2026-12-17 (Claude)

`python -m pytest tests/audio -q` → **20 passed** (adds real-voice speaker takes, speaker-mode overdub cleanup, noise reduction, and `monitor_tracks` through the upload API).

Real voice: JFK's 1961 inaugural excerpt (US public domain, 16 kHz, SHA-256 `59dfb9a4…`, the same file CI downloads), played against the synthesized beat through the simulated phone speaker and room, AAC 128 kbps.

| Scenario | Cleaned | Sync error (ms) | Beat cut in gaps (dB) | Vocal SI-SDR before → after (dB) | Voice level change (dB) | Spectral distortion before → after (dB) |
|---|---|---|---|---|---|---|
| real voice: beat 6 dB over voice | yes | 0.01 | 16.1 | -8.1 → 6.9 | -0.4 | 17.03 → 8.4 |
| real voice: loud beat 12 dB over voice | yes | 0.01 | 15.6 | -13.7 → -0.4 | 1.1 | 20.96 → 11.26 |
| real voice: speaker distortion | yes | 0.01 | 17.5 | -11.0 → 5.1 | -0.2 | 19.1 → 9.41 |
| real voice: overdub, earlier vocal leaks too | yes | 0.02 | 17.6 | -8.7 → 6.9 | -0.5 | 18.95 → 8.8 |
| real voice: noisy room (noise 30 dB under voice) | yes | 0.01 | 12.2 | -2.0 → 7.0 | -0.7 | 13.28 → 8.16 |
| real voice: headphones, quiet room | no | — | 0.0 | 37.9 → 37.9 | -0.0 | 1.12 → 1.12 |

Overdub in Speaker mode (earlier vocal leaking at the same level as the new voice): beat-only cleanup leaves a ghost (SI-SDR −1.5 dB, 9.4 dB in gaps). With the earlier vocal as a second reference: **+6.9 dB, 17.6 dB in gaps**, sync 0.02 ms.

Steady-noise reduction on headphone takes (real voice, hiss plus 60 Hz hum):

| Noise vs voice | Runs | SI-SDR (dB) | Spectral distortion (dB) | Voice level change |
|---|---|---|---|---|
| −35 dB | no | 31.7 → 31.7 | 2.10 → 2.10 | 0.0 dB |
| −25 dB | no | 23.0 → 23.0 | 4.21 → 4.21 | 0.0 dB |
| −15 dB | yes | 13.2 → 16.5 | 8.12 → 6.66 | −0.4 dB |

Lower trigger levels removed more noise but dulled clean speech, so the engine runs it only on clearly noisy takes.

#### End to end through the studio API (`python -m tests.audio.e2e_measure`)

The same real-voice speaker take, AAC-encoded like the phone upload, imported as a Speaker take (cleaned) and as a Headphones take (no leak removal), then produced (Clean) and exported.

| Measurement | Speaker take (cleaned) | Headphones take (not cleaned) |
|---|---|---|
| Sync | measured, -0.4 ms error | estimated, 59.6 ms error (UI estimate) |
| Beat in the vocal take, gaps | −15.8 dB | −2.4 dB |
| Vocal SI-SDR of the take | -7.9 → 4.9 dB | -7.9 → -7.5 dB |
| Spectral distortion of the take | 9.24 dB | 14.48 dB |
| Vocal over beat in the mix | +4.3 dB | +4.3 dB |
| Master WAV | -15.9 LUFS, -1.5 dBTP, 24-bit 48 kHz, decodes cleanly | -15.7 LUFS, -1.8 dBTP |
| Master MP3 | -15.9 LUFS, -1.0 dBTP, 256 kbps, decodes cleanly | -15.7 LUFS, -1.6 dBTP |
| MP3 vs WAV | correlation 0.9996, length +32.0 ms (encoder padding) | 0.999, +32.0 ms |

Finding: on the Headphones-marked take, the leaked beat filled the gaps, so steady-noise reduction ran (10 dB) and treated the beat as noise. Picking the right mode matters. Codex can warn when a Headphones take's `processing.noise_floor_db` is above −20 dB.

Regression on 468ac9c with this branch's engine: Chromium phone tests passed in `mic`, `upload` and `upload-layers` modes with the real voice; `tests.production_smoke --layers` passed. Synthetic scenario numbers are unchanged from 2026-12-11.

Speed: about 0.18 × the take length on 2 vCPU here (4.3 s for a 24 s take; 6.7 s with an overdub reference).

## Application

### Parallel sprint checkpoint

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

### Reproduce

Start the studio using [BUILD_PLAN.md](BUILD_PLAN.md). The fixture is an 11-second public speech excerpt from whisper.cpp at `b0a11594aec50892a02cd8d129eee2dfe93a8bb8`. Its SHA-256 is checked in the workflow. The test script generates its own 12-second instrumental. Both are test inputs for a spoken-word mix.

```sh
curl -fsSL https://raw.githubusercontent.com/ggml-org/whisper.cpp/b0a11594aec50892a02cd8d129eee2dfe93a8bb8/samples/jfk.wav -o /tmp/twnn-voice.wav
python -m tests.production_smoke --voice /tmp/twnn-voice.wav --output /tmp/twnn-mix
node tests/mobile-smoke.cjs chromium /tmp/twnn-voice.wav /tmp/twnn-mix/instrumental.wav mic
node tests/mobile-smoke.cjs chromium /tmp/twnn-voice.wav /tmp/twnn-mix/instrumental.wav upload
```

The output directory contains the original vocal, processed vocal, instrumental, and finished WAV and MP3. Browser tests need Playwright and Chromium installed. The GitHub workflow uses standard public-repository runners and supplies the pinned browser tooling.

### Remaining verification

- Physical iPhone Safari capture, audio routing, AirPods latency, and Files export.
- Claude’s audio-engine branch and its independent generated-layers, mastering, and quality results.
- ACE-Step XL Base with the music LM and a free inference runtime. Model card metadata was reviewed. The current Cloud machine exposes no NVIDIA device and no free GPU run was performed.
- Acceptance listening using a representative sung or freestyle performance. The current fixture verifies real production and the exact output formats.

### Review candidate, 2026-12-12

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

#### Reproduce additional checks

Add `--layers` to the production-smoke command and choose a separate output directory to get all five vocal files, the original, processed vocal, beat, and both exports. Run `python -m tests.audio_intelligence_smoke` after installing the optional pinned music dependencies. The mobile smoke script also accepts `upload-layers` in Chromium to exercise the controls and independent playback.

#### Free inference constraints

The Cloud host has no NVIDIA device. The [official free ACE-Step 1.5 Space](https://huggingface.co/spaces/ACE-Music/Ace-Step-v1.5) reported ZeroGPU hardware and only `acestep-v15-xl-turbo` in its model selector on inspection. XL Base and the music LM have not run end to end. Beat-phase alignment and listening sign-off with an artist performance remain open. The wired CPU fallback uses FFmpeg and Rubber Band. No paid resources were added.

A separate [XL Base community demo](https://huggingface.co/spaces/DXMatrix/acestep-v15-xl-base-demo) reported `PAUSED`, no current GPU hardware, and HTTP 503 at its Gradio API. It supplied no generation evidence.

#### Optional CPU effects and reference mastering

A local CPU render used DeepFilterNet v0.5.6, DASP-PyTorch 0.0.1 with CPU Torch 2.7.1, and Matchering 2.0.6 together. The input was the same recorded speech with a synthetic beat. The previous independently rendered layered mix supplied the test reference. The finished 12-second WAV measured −16.3 LUFS and −5.9 dBTP with FFmpeg's EBU R128 meter. The production smoke test verified WAV and MP3, retained the original recording, and confirmed Matchering as the mastering provider. Run it with `--reference /path/to/authorized-reference.wav` against an instance with the optional providers enabled.

### Merged recording integration, 2026-12-12

Merged `origin/main` at `8940fbf` into `codex/application-integration`. The results below use Linux, Python 3.12, FFmpeg 7.1.5, Chromium with a fake microphone, and Linux WebKit. The request and routing checks use browser mocks where needed.

| Command or check | Observed result |
|---|---|
| `npm --prefix frontend run build` | Passed TypeScript and Vite. Vite transformed 1,580 modules. |
| `python -m pytest tests/audio -q --tb=short` | `15 passed, 1 warning in 107.73s`. The warning was the Starlette TestClient deprecation for AnyIO's BlockingPortal alias. |
| `python -m tests.production_smoke` | Passed. 12.0 s WAV, −17.17 LUFS and −3.61 dBTP. MP3 decoded at 12.024 s. |
| `python -m tests.production_smoke --layers` | Passed. Five distinct decoded layers, harmony solo and restore. 12.0 s WAV, −17.29 LUFS and −3.53 dBTP. |
| `python -m tests.audio_intelligence_smoke` | `Measured 117.5 BPM and 219.9 Hz. Harmony and ACE-Step transport checks passed.` |
| `python -m tests.storage_smoke` | `Passed S3 upload, restore and project deletion against protocol stubs.` |
| `tests/mobile-smoke.cjs chromium … mic` | Passed Speaker and Headphones constraints, route preference and mocked device detection, meter input, normal and interrupted uploads, playback-to-auto reset, latency, and mobile produce/mix/export/delete. |
| `tests/mobile-smoke.cjs chromium … upload` and `upload-layers` | Both passed. Real speech upload, Raw/Cleaned playback, channel gains, mute/solo and shared playhead, clip nudge, measured-sync fixture, and export after restoring with a newer take. |
| `tests/mobile-smoke.cjs webkit … upload` | Passed in Linux WebKit using real speech audio. |
| Existing Railway `/api/health` | HTTP 200 with `status=ok`, `storage=supabase`. The candidate awaits cross-review and merge before Railway deployment. |

Physical iPhone Safari, loudspeaker and AirPods routing, real interruption recovery, and export to Files still require device checks. The measured-sync display used a mocked metadata response over a real upload. The audio pytest separately verifies real measured timing on a synthetic bleed fixture.

The first hosted run passed the build, audio suite, production and Chromium checks. Linux WebKit flagged page overflow at the mobile viewport. Added mobile root overflow containment and viewport diagnostics to the smoke test before rerunning the workflow.

### Recording monitor release, 2026-12-13

[CI passed](https://github.com/tannerjt1990-sys/twin-studio-/actions/runs/49079318534) at `75bde19`. Chromium verified unity gain at the default beat level and proportional attenuation when the fader is lowered. Railway reported deployment 8508687915 successful at that commit. The live health check returned ok with Supabase.

The post-release branch adds source-level vocal previews, a muted output for the meter and a speaker-measured latency label. The build and Chromium microphone and upload tests passed locally. Under concurrent browser load Linux WebKit timed out waiting for single-track playback. The standalone rerun passed. Physical iPhone routing and meter behavior remain unverified.

### Mobile DAW rebuild, 2026-12-17

- TypeScript and Vite production build passed.
- Chromium mobile smoke passed with a browser test microphone and separately with a speech upload. Added coverage for full playback after selection, monitoring other lanes without the armed lane, retry after a forced save failure, three takes, clip movement and undo, and live stem playback.
- Linux WebKit passed speech upload through production, mixing, export and deletion. Physical iPhone Safari, Bluetooth latency and hardware microphone quality remain unverified.
- Production smoke with layers rendered five vocal stems and a 12-second mix at -17.29 LUFS and -3.53 dBTP. Outputs were stereo 48 kHz 24-bit WAV and 256 kbps MP3. This fixture tests signal processing, not musical quality.
- Development-only analysis used morluto/rea (rea-agents 7.2.0) on compiled Vite assets. Fed its symbol coordinates to storytold/craft-anything 0.7.0 (js-source-locate) with local source maps. From 6704a17 to the rebuild, getUserMedia mapped from main.tsx line 373 to 423, the analyser from 394 to 444, and buffer scheduling stayed in studio-audio.ts line 53. Source maps and reports are excluded from release assets.

### Application · engine v2 review and integration, 2026-12-17

- Verified Claude's green run 50140770484 at 0eecda8. Locally reran all 20 engine tests with eSpeak NG and the pinned JFK recording. All passed. The first attempt lacked eSpeak NG on PATH.
- Found a silent-take regression at 0eecda8. A one-second all-zero WAV produced NaN and both upload and subsequent project list returned 422. The app guard in 2e36040 uses level.wav, reports a null noise floor and prevents invalid JSON persistence. The underlying NumPy warning still needs an engine-side fix.
- Four application tests passed covering silent takes, private job status and staged input lifetime, failed jobs leaving the project intact, and a muted beat with deduplicated vocal references.
- TypeScript/Vite build and Chromium microphone fixture, speech upload, upload with layers and Linux WebKit speech upload passed. Speaker overdub scheduled the instrumental and verse, sent just the verse ID, and excluded the armed hook. Headphones omitted monitor_tracks. The warning test injects −19 dB into a completed job to check the UI.
- A 120 s repeated speech WAV without backing audio returned a local job ID in 0.04 s and completed in 4.63 s with a byte-identical original. This does not measure Railway or cellular upload speed.
- Reproduced the real-speech benchmark using tests.audio.e2e_measure with simulated loudspeaker leakage. Absolute timing error was 0.4 ms versus 59.6 ms, reduction between lines 15.6 dB versus 2.5 dB. Speaker take SI-SDR improved from −7.9 to +4.8 dB. The cleaned 40 s WAV measured −15.9 LUFS and −1.7 dBTP, with vocal 4.3 dB over instrumental and decoded MP3 correlation 0.9996.
- No hardware iPhone microphone, AirPods, room acoustics or interruption tests. No new services or dependencies.
