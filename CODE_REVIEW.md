# TWNN Studio code review

Reviewer: Claude (lead audio engineer). Reviewed commit: `b971ce7` on `main`, 2026-12-11.
Scope: the whole repository, with the recording path read line by line. Findings are checked against the code, and against the published WebKit bug reports where iPhone behavior is involved. Anything that needs a physical iPhone to confirm is labeled **needs device test**.

## Summary

The studio builds and runs. The phone-viewport browser test (`tests/mobile-smoke.cjs`) passes with both microphone and upload capture in Chromium. The project model, job queue, versioning, export, sign-in and storage adapters are in good shape.

The owner's complaint (beat plays, vocals hard to hear) has **three independent root causes**. Any one of them can make vocals sound buried. Together they explain the report.

1. **The recording turns off echo cancellation, and that moves iPhone playback to the earpiece.** `frontend/src/main.tsx:291` requests `{echoCancellation:false, noiseSuppression:false, autoGainControl:false}`. On iPhone 16 models with iOS 27, WebKit bug [326286](https://bugs.webkit.org/show_bug.cgi?id=326286) documents that a microphone opened with echo cancellation off sends output to the earpiece at much lower volume. With echo cancellation on, output plays from the loudspeaker at normal volume. The same thread reports that this mode crackled on iOS 27.0–27.0.1 and was clean on 27.2. With echo cancellation off, nothing removes the beat from the microphone either, so a speaker take contains a loud second copy of the beat.
2. **There is no gain staging.** `RecordingEngine.ingest` (`backend/engines.py`) converts the take to PCM without measuring or setting its level. A raw phone microphone with automatic gain control off typically lands around −30 to −24 LUFS, while a commercial beat is mastered around −10 to −8 LUFS. The arrangement preview plays vocals at gain 1.0 and the beat at 0.62 (`main.tsx:8-14`). `produce()` uses the same fixed gains (`DEFAULT_GAIN`, `backend/engines.py`). So the vocal sits roughly 12–18 dB under the beat in preview, in production and in the export. Mastering (`loudnorm`) raises the whole mix but keeps the balance.
3. **Leaked beat in the vocal track doubles the instrumental.** With speaker playback and no cancellation, the vocal track carries the beat, delayed by output, air and input latency. Mixed with the clean beat, this smears the drums (comb filtering and flamming) and adds more beat energy on top of the vocal. Nothing in the pipeline removes it.

Secondary causes: the beat monitor ignores the instrumental volume setting (it always plays at gain 1), and the latency estimate ignores input latency and the timing of the recorder's start event.

## Status by area

| Area | Status | Notes |
|---|---|---|
| Architecture (FastAPI + React + FFmpeg engines) | Working | Clean separation. Engines are replaceable classes. One process with SQLite and in-memory jobs, as documented. |
| Frontend ↔ backend integration | Working | JSON API, background jobs with polling, ownership checks per browser session. |
| Microphone recording | **Broken on iPhone speaker playback** | Root causes 1–3. Works with headphones and in the desktop browser test. |
| Playback (arrangement preview) | Working | Web Audio multitrack with mute, solo and gain (`studio-audio.ts`). |
| Audio routing / audio session | **Partial** | Sets `play-and-record` before capture. Restores the previous type after capture, but WebKit reports that returning to full-quality output needs `playback` then `auto` ([282939](https://bugs.webkit.org/show_bug.cgi?id=282939)). |
| Signal processing | Partial | Vocal chain (high-pass, presence EQ, compressor, echo) is sound but assumes a normalized input. No cleanup stage exists for speaker bleed. |
| Track management | Working | User-added lanes, per-lane takes, nudge. One take per lane. |
| Vocal/beat sync | Partial | Manual latency setting and nudge work. The automatic estimate covers output latency only. |
| Gain and volume | **Broken** | Root cause 2. |
| Encoding / decoding | Working | MediaRecorder `audio/mp4` on Safari, WebM elsewhere, decoded to 48 kHz PCM. Originals kept read-only. |
| AI integrations | Working, optional | Local rule producer always on. Chat-model and ACE-Step adapters are opt-in. |
| Auto vocal layers (highs, lows, doubles, harmonies, ad-libs) | **Disabled** | `produce()` replaces the plan's layers with the lead only (`backend/app.py`, `plan.model_copy(update={"layers": [lead]})`). The engine code is still there. The UI hint "no doubles" now does nothing. |
| Mixing / mastering | Working | FFmpeg `amix` with offsets, `loudnorm` to −16 LUFS or a reference, limiter, 24-bit WAV and 256 kbps MP3, decode check. |
| Mobile / iPhone Safari | **Needs device test** | Never run on a physical iPhone. Chromium only. No WebKit run in this session. |
| Memory / performance | Acceptable | Pure-Python waveform analysis loops over every 8 kHz sample, so a 10-minute take costs a few CPU-seconds. |
| Dependencies | Working | Pinned. Debian FFmpeg includes Rubber Band and LAME. |
| Security / privacy | Good | Session cookie (HttpOnly, SameSite=Strict), optional password with HMAC cookie, cross-site write block, path whitelist for media, private bucket. No secrets in the public repo or its history. |
| Error handling | Good | Typed errors, friendly messages, failed renders clean up. |
| Saving / export | Partial | Versions and exports work. Any new upload or nudge clears `active` and `tracks`, so Export is unavailable until the next Produce. Restoring a version replaces `sources` and hides newer takes. |
| Placeholders / simulated features | None found | ACE-Step and chat producer are real adapters, disabled without servers. |

## Findings

| ID | Priority | Finding | Root cause | Files | Repair | Owner |
|---|---|---|---|---|---|---|
| R1 | Critical | Beat goes to the earpiece and vocals are buried on iPhone speaker takes | Echo cancellation forced off at capture | `frontend/src/main.tsx:291` | Two capture modes. Speaker mode uses the browser's echo-cancelled input. Headphone mode keeps the raw input. Constraints live in `frontend/src/capture-profile.ts`. | Claude (profile), Codex (wiring) |
| R2 | Critical | Vocal 12–18 dB under the beat in preview and export | No loudness measurement or gain staging | `backend/engines.py` (ingest, `DEFAULT_GAIN`), `main.tsx:8-14` | Measure loudness on import. Write a level-matched, non-destructive vocal proxy. Return `loudness` and `suggested_gain` per source and use them as default channel gains. | Claude (backend), Codex (preview defaults) |
| R3 | Critical | Leaked beat doubles the instrumental | No reference-based cleanup | none yet | Offline bleed remover that uses the known beat as the reference: alignment, adaptive linear echo-path estimation, vocal-preserving residual suppression. Keep the raw take for A/B. | Claude |
| R4 | High | Speaker takes drift off-beat | Latency estimate omits input latency and recorder start timing | `main.tsx:298-308` | When the take contains beat bleed, measure the offset from it (bleed and voice reach the mic together). Return `sync` metadata. Keep the manual setting for headphone takes. | Claude (measurement), Codex (UI) |
| R5 | High | No input meter or clipping warning | Not implemented | `main.tsx` | Meter from an `AnalyserNode` on the mic stream, never connected to the speakers. Backend reports clipped-sample ratio per take. | Codex (meter), Claude (clip analysis) |
| R6 | High | Recording is not recovered after an interruption (call, Siri, app switch) | No handlers for track end, mute, or `audioSession` state changes | `main.tsx` | Stop and save the partial take, show a message. | Codex |
| R7 | High | Restoring a version hides newer takes | `restore()` replaces `sources` with the version's copy | `backend/app.py` restore | Keep current sources, restore only the mix, or ask first. | Codex |
| R8 | Medium | Export disappears after any new take or nudge | `state.update(active=None, tracks={})` on every source change | `backend/app.py` source, nudge | Mark the active version stale instead of clearing it. | Codex |
| R9 | Medium | Beat monitor ignores the instrumental volume | `sound.start(decoded, startAt, [])` passes no channels | `main.tsx:320` | Pass the instrumental channel gain to the monitor. | Codex |
| R10 | Medium | Audio session stays in a degraded output mode after recording | Restores the previous type only | `main.tsx:274-276` | Set `playback`, then `auto`, after capture. | Codex |
| R11 | Medium | Auto vocal layers disabled, hint text stale | Layers replaced with lead only in `produce()` | `backend/app.py`, `main.tsx:560` | Bring layers back per lane as an option (P3), and change the hint now. | Claude (layers), Codex (hint) |
| R12 | Low | Waveform analysis is slow on long takes | Python loops per sample | `backend/engines.py` analyze | Vectorize with numpy. | Claude |
| R13 | Low | No CI | No workflow | `.github/` | Free GitHub Actions on the public repo: build, Python tests, Playwright Chromium and WebKit. | Codex |
| R14 | Low | In-memory jobs vanish on restart | Process-local job table | `backend/app.py` | Documented limitation. The client times out cleanly. | — |

## Headphone-free recording: platform facts

- **Browser echo cancellation on iPhone.** iOS Safari applies its own echo cancellation when `echoCancellation` is on, and in iOS 27.2 it plays through the loudspeaker cleanly at normal volume (bug 326286, retest 2026-11-23). On 27.0–27.0.1 it crackles. **The owner's iPhone 16 Pro Max should be on iOS 27.2 or later.**
- **Echo cancellation off** gives the most natural vocal tone but routes output to the earpiece on these devices. This mode is right only with headphones.
- **Native option.** Apple added `AVAudioSession.setPrefersEchoCancelledInput` (Xcode 16.2 SDK) for recording the built-in mic while playing through the built-in speaker on supported hardware. Using it means a native iOS app. That needs a Mac or a cloud macOS build plus Apple code signing. Installing on a phone without a paid developer account requires a computer to re-sign every 7 days. With no computer and zero spending, native is **not currently practical**. Details: `RECORDING_ENGINE.md`.
- **Rapchat.** Rapchat's implementation is proprietary and not documented publicly. This review makes no claim about how it works.
- **Server-side cleanup** works regardless of browser: the studio already has the exact beat that played, so it can remove what the phone's echo cancellation leaves behind, offline, with no time pressure.

## Recommended repair order

1. P0 (Claude): capture profiles, gain staging, bleed remover, measured sync, clipping analysis, synthetic echo fixtures and measurements.
2. P0 (Codex): wire capture modes and the new upload fields, use suggested gains, audio session reset, then deploy.
3. P1 (Codex): input meter, interruption recovery, restore and export fixes, CI.
4. P2: clip and take model for punch-in, loop takes, trim, split, move, undo (design first).
5. P3: per-lane AI vocal layers, generation, smarter mixing.

Assignments, file ownership and acceptance criteria: `WORK_ASSIGNMENTS.md`. Codex's ready-to-run brief: `CODEX_ASSIGNMENT.md`.
