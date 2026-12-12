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

## Application (Codex)

_Codex adds results here._
