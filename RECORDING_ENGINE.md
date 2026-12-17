# Recording engine

How TWNN Studio records vocals over a beat on an iPhone, with or without headphones, and how the take is cleaned afterwards. Owner: Claude (audio). Contract with the app: `ENGINE_CONTRACT.md`.

## Goal

Record with the iPhone's built-in microphone while the beat plays from the built-in loudspeaker, with no headphones, and still get a clear, in-time vocal on its own track. Headphones stay supported. The raw take is always kept.

## Pipeline

```
 browser (capture-profile.ts)            server (vocal_cleanup.py)                 production
 ─────────────────────────────           ───────────────────────────────           ──────────
 speaker mode: echo-cancelled mic ─┐     original (read-only bytes)                vocal chain
 headphone mode: raw mic           ├──►  source.wav  raw PCM, for A/B              on url,
 beat monitor from loudspeaker    ─┘     level.wav   level-matched (−16 LUFS)      gain from
 upload: offset, monitor,                clean.wav   beat removed + level-matched  stem loudness,
         beat_position                   metadata: loudness, sync, report          beat at
                                                                                   suggested_gain
```

1. **Capture.** `captureConstraints('speaker')` asks for the browser's echo-cancelled input with automatic gain. `captureConstraints('headphones')` asks for the raw input. The UI never routes the microphone to the speakers, so feedback can't happen.
2. **Ingest.** The upload is kept byte-for-byte (`original`) and decoded to 48 kHz PCM (`source.wav`).
3. **Find the beat in the take.** PHAT-weighted cross-correlation at 8 kHz, within ±0.45 s of the UI's estimate, summed over up to six 6-second chunks. Confidence comes from the peak's prominence. A headphone take, or one without the beat, gives near-zero confidence and is left alone.
4. **Measured sync.** Voice and leaked beat reach the microphone at the same moment, so the beat's position inside the take *is* the take's timeline offset. This replaces the browser's latency estimate whenever the beat is found with confidence ≥ 0.6. Error on fixtures: under 0.05 ms.
5. **Echo-path estimate.** For each speaker channel, a 250 ms filter from beat to microphone, re-solved every 0.34 s from ±3 s of audio by regularized least squares on cross-spectra (1.37 s frames). Three passes: each later pass down-weights frequency bands where the previous pass left a large residual, i.e. where the voice dominates (double-talk protection by iteratively reweighted least squares). This follows a moving phone and changing rooms.
6. **Subtract** the predicted bleed.
7. **Residual suppression.** Short-time spectral gain on what the filter missed (speaker distortion, late reverb, codec noise). The leftover is modelled as a fraction of the predicted bleed, spread across neighbouring frequencies and held with an 80 ms decay. The gain floor is −12 dB, and the gain rises fast at voice onsets, so words aren't chopped.
8. **Keep or reject.** Cleaning is kept only if the beat-dominated parts drop by at least 3 dB. Otherwise the level-matched take is used.
9. **Level match.** BS.1770 integrated loudness to −16 LUFS (measured again after cleaning), then a zero-delay look-ahead limiter at −1.5 dBFS. Clipped-sample ratio of the raw take is reported.
10. **Production.** Each produced vocal stem gets a channel gain that brings it back to −16 LUFS after the vocal chain. The beat gets `suggested_gain`, which places it at −20 LUFS. Result: vocals sit 4 dB over the beat in every style, mixed in floating point.

Nothing is overwritten. The app can always play `raw_url`, `level_url` or `clean_url`.

## Overdubs and noise (v2)

- **Speaker-mode overdubs.** When other vocal clips play from the loudspeaker during a take, the app sends their IDs in `monitor_tracks`. Each becomes another reference channel in the same echo-path solve (beat left, beat right, then one channel per vocal), so earlier vocals are removed with the beat instead of leaving a ghost. Alignment uses the sum of everything that played.
- **Steady-noise reduction.** For takes without bleed removal, the noise spectrum is the bias-corrected 10th-percentile frame power per bin. It runs only when that floor is within 20 dB of the speech, with at most 10 dB of reduction and fast recovery at word onsets.

## Why two capture modes

| | Speaker mode | Headphone mode |
|---|---|---|
| Browser echo cancellation | On | Off |
| Automatic gain | On | Off |
| Beat output on iPhone 16 / iOS 27 | Loudspeaker, normal volume | Headphones (built-in speaker would switch to the earpiece) |
| Bleed in take | Small residual after the phone's canceller | None |
| Server cleanup | Removes the residual, measures sync | Level match only |
| Tone | Phone voice processing applied | Most natural |

Evidence for the routing behavior: WebKit bug [326286](https://bugs.webkit.org/show_bug.cgi?id=326286). On iPhone 16-series devices with iOS 27, output plays from the loudspeaker at normal volume while an echo-cancelled microphone is open, and moves to the earpiece at low volume when echo cancellation is off. The echo-cancelled mode crackled on iOS 27.0–27.0.1, and a retest on 27.2 (2026-11-23) was clean. **Use iOS 27.2 or later.** Returning output to full quality after recording needs `audioSession.type = 'playback'` then `'auto'` ([282939](https://bugs.webkit.org/show_bug.cgi?id=282939)).

If the phone's canceller removes nearly all the bleed, the server has little left to remove. It still uses the faint remainder to measure sync (tested down to bleed 22 dB under the voice with heavy nonlinearity).

## Browser vs native iPhone recording

| Option | Quality | Fits current app | Cost / requirements | Verdict |
|---|---|---|---|---|
| 1. Browser echo cancellation (speaker mode) | Good for intelligibility; voice-processing tone | Yes, a constraint change | Free | **Use now** |
| 2. Custom WebAssembly / AudioWorklet canceller in the browser | Would need the speaker output and mic in one clock domain; iOS doesn't expose the true output signal to the page | Partly | Free, but large effort and unproven on iOS | Not worth it while options 1 + 4 exist |
| 3. Server-side reference cleanup (this engine) | Measured above; works after any capture method | Yes | Free, CPU only | **Use now**, on top of option 1 |
| 4. Native iOS app with `setPrefersEchoCancelledInput` / voice processing | Apple's built-in-speaker echo-cancelled input on supported hardware (added in the Xcode 16.2 SDK) | Needs a new shell app | Needs macOS to build (free GitHub Actions macOS runners can build), plus code signing. A free Apple ID can sign only from Xcode on a Mac, and apps expire after 7 days. TestFlight or App Store needs the $99/year Apple Developer Program. | **Not possible at zero cost without a computer.** Revisit if a Mac or the developer program becomes available. |
| 5. Thin native wrapper (WKWebView) around the current app | Same WebKit limits as Safari unless it adds native audio | Yes | Same signing problem as option 4 | Same verdict as 4 |

Rapchat is a native app. Its exact implementation is not public, and no claim is made about it here.

## Tuning constants (`backend/vocal_cleanup.py`)

| Name | Value | Effect |
|---|---|---|
| `VOCAL_TARGET_LUFS` | −16 | Level of vocal proxies and produced vocal stems |
| `BEAT_TARGET_LUFS` | −20 | Beat level in the first mix (vocal ≈ +4 dB) |
| `SEARCH_SECONDS` | 0.45 | How far from the UI estimate the beat is searched |
| `TAPS` | 12000 (250 ms) | Echo-path length |
| `NEIGHBOURS` | 9 (±3 s) | Adaptation window |
| `PASSES` | 3 | Least-squares passes (double-talk reweighting) |
| `MAX_SUPPRESSION_DB` | 12 | Residual-stage floor (protects the voice) |
| `OVERSUBTRACT`, `LEAK_PERCENTILE`, `LEAK_CAP` | 2.0, 15, 0.2 | Residual-stage strength, chosen by sweep (see `TEST_RESULTS.md`) |

## Testing

- `python -m pytest tests/audio` — unit, scenario and API-hook tests (needs FFmpeg and espeak-ng; httpx for the API test).
- `python -m tests.audio.bench --samples DIR --json FILE` — all scenarios, measurements and listening samples.
- Fixtures (`tests/audio/fixtures.py`) are fully synthetic: numpy beat, espeak-ng voice (test-only tool, not shipped), simulated speaker, room, latency, AAC, moving phone, phone canceller residual, headphones.

## Next steps

1. Deeper linear cancellation: sub-band (STFT-domain) adaptive filter with cross-band taps, aiming past 20 dB with the voice present.
2. Run the cleanup as a background job for long takes (currently inside the upload request, about 0.12 × the take length).
3. Physical iPhone checks (see `WORK_ASSIGNMENTS.md`). Tune the residual stage on real speaker takes.
4. Per-lane AI vocal layers (A8) and the clip/take model (A9).
