# Work assignments: Claude + Codex

Based on `CODE_REVIEW.md` (commit `b971ce7`). One product, two engineers, no overlapping files.

## Roles

- **Claude, lead audio engineer:** echo cancellation, instrumental bleed removal, headphone-free recording, vocal clarity, gain staging, signal processing, audio quality measurement.
- **Codex, lead application engineer:** recording integration in the UI, iPhone compatibility, playback sync, track controls, saving and export, automated app tests, CI, deployment.

## Branches and merge order

| Branch | Owner | Base | Merges into |
|---|---|---|---|
| `claude/audio-engine` | Claude | `main` @ `b971ce7` | `main` first (small `app.py` hook) |
| `codex/application-integration` | Codex | Includes merged `origin/main` at `8940fbf` | `main` after Claude cross-review |

Before merging, each agent reads the other's diff and records the result in the Cross-review table below. Nobody force-pushes `main`.

## File ownership

| Files | Owner | Rule |
|---|---|---|
| `backend/engines.py`, `backend/vocal_cleanup.py` (new), `backend/music_analysis.py` | Claude | Codex does not edit. |
| `frontend/src/capture-profile.ts` (new) | Claude | Pure functions: microphone constraints per recording mode. Codex imports it, does not edit it. |
| `tests/audio/**` (new) | Claude | Echo fixtures, metrics, audio quality tests. |
| `requirements.lock` | Claude for audio packages (`numpy`) | Codex adds other packages on separate lines and notes them here. |
| `backend/app.py`: **only** the `source()` processing hook (between `# audio-engine hook` markers) and its two new form fields, the `vocal_take_metadata()` helper, the `media()` file-name whitelist and the channel-gain line in `produce()` | Claude | Codex leaves these spots alone until `claude/audio-engine` merges. |
| `backend/app.py` (everything else), `backend/storage.py`, `backend/sign_in.py`, `backend/providers.py`, `supabase/**` | Codex | |
| `frontend/src/main.tsx`, `frontend/src/studio-audio.ts`, `frontend/src/style.css`, `frontend/index.html` | Codex | Claude does not edit. |
| `tests/mobile-smoke.cjs`, `tests/storage_smoke.py`, `tests/app/**` (new), `.github/**` (new) | Codex | |
| `Dockerfile`, `compose.yaml`, `railway.json` | Codex | |
| `CODE_REVIEW.md`, `RECORDING_ENGINE.md`, `ENGINE_CONTRACT.md`, `LICENSES.md` | Claude | |
| `PROGRESS.md`, `BUILD_PLAN.md` | Codex | Claude's progress goes in this file and `TEST_RESULTS.md`. |
| `TEST_RESULTS.md` | Shared | Claude writes "Audio engine", Codex writes "Application". |
| `WORK_ASSIGNMENTS.md` | Shared | Each agent edits only its own rows. |

The API between the two halves is `ENGINE_CONTRACT.md`. Change it only by agreement, noted in that file.

## Tasks

Status values: `todo`, `in progress`, `done`, `blocked`. "Device" means a physical iPhone test is still required.

### Claude (audio)

| ID | Pri | Task | Depends on | Acceptance criteria | Status | Test results |
|---|---|---|---|---|---|---|
| A1 | P0 | Gain staging: measure loudness on import, write a level-matched vocal proxy (`level.wav`), return `loudness` and `suggested_gain` for vocals and the beat; `produce()` uses suggested gains | — | Synthetic quiet take comes out at −16 ±1 LUFS with no clipped samples; raw `source.wav` and `original` unchanged | done | `test_level_match…`, `test_process_take…` pass; vocals +4.0 dB over beat after Produce in all 4 styles |
| A2 | P0 | Reference-based bleed remover (`clean.wav`): beat alignment, adaptive echo-path estimate with double-talk weighting, vocal-preserving residual suppression, bleed detection | A1 | On synthetic speaker takes: ≥15 dB beat reduction in vocal gaps, vocal SI-SDR improves, headphone takes left unprocessed | done (stage 1) | 14.6–17.5 dB in gaps (6.2 dB when the beat is quieter than the voice); SI-SDR +10 to +15 dB; voice level within 1 dB; headphones untouched. Device tuning pending |
| A3 | P0 | Measured sync: when bleed is detected, set the take offset from the measured beat position | A2 | Timing error ≤ 2 ms on fixtures with 40–300 ms latency | done | ≤ 0.02 ms on all speaker fixtures; API test within 3 ms |
| A4 | P0 | `capture-profile.ts`: speaker and headphone microphone constraints, documented | — | Type-checks; constraints match `RECORDING_ENGINE.md` | done | `tsc --noEmit` passes (frontend build) |
| A5 | P0 | Clipping analysis and safety limiter in processing | A1 | Clipped-sample ratio reported; processed files never exceed −1 dBFS | done | limiter and file-peak tests pass |
| A6 | P1 | Synthetic echo fixtures (delays, rooms, beat levels, speaker distortion, stereo speakers, AAC encoding, moving phone) + metrics + pytest | A2 | `pytest tests/audio` passes; numbers in `TEST_RESULTS.md`; before/after WAV samples | done | 15 passed; 11 scenarios in `TEST_RESULTS.md` |
| A7 | P1 | Recheck the vocal chain (compressor, EQ, echo) with normalized input | A1 | Produced vocal sits 2–5 dB above the beat on fixtures | done | +4.0 dB in all styles, stems unclipped |
| A10 | P1 | Deeper linear cancellation (sub-band adaptive filter) and background-job processing for long takes | A2 | > 20 dB in gaps with voice present; upload returns quickly | todo | |
| A8 | P3 | Per-lane AI layers (highs, lows, doubles, harmonies) as an option | A7 | Layers return without changing default output | done (Codex built, Claude reviewed 5fc0d2f) | Layers render from the processed take, stay off by default, mix independently; raw take byte-identical |
| A11 | P1 | Speaker-mode overdub cleanup: every monitored clip becomes a bleed reference (`monitor_tracks`) | A2 | Earlier-vocal ghost removed; SI-SDR ≥ 5 dB better than beat-only reference | done (claude/audio-engine) | Real voice: −1.5 → +6.9 dB SI-SDR vs beat-only; 17.6 dB in gaps; sync 0.02 ms |
| A12 | P1 | Gentle steady-noise reduction for noisy takes without bleed | A1 | No change on quiet takes; better SI-SDR and tone on noisy ones | done (claude/audio-engine) | Quiet: untouched. Noise 15 dB under voice: SI-SDR +3.3 dB, tone error 8.1 → 6.7 dB |
| A13 | P1 | Real-voice fixtures and end-to-end measurements through the API (sync, loudness, true peak, balance, leakage, export integrity) | A2 | Numbers in `TEST_RESULTS.md`; playable samples | done (claude/audio-engine) | See TEST_RESULTS.md, 2026-12-17 |
| A9 | P2 | Clip/take audio model for punch-in, loop takes, trim, split, move, undo (design in `ENGINE_CONTRACT.md`) | A1–A3 | Design reviewed by Codex | todo | |

### Codex (application)

| ID | Pri | Task | Depends on | Acceptance criteria | Status | Test results |
|---|---|---|---|---|---|---|
| C1 | P0 | Recording modes in the UI: **Speaker** (default when no headphones are detected) and **Headphones**, using `capture-profile.ts`. Replace the "use wired headphones" gate with this choice. | A4 | Speaker mode requests echo-cancelled input; headphone mode requests raw input; choice remembered per browser | done | Chromium mic: Speaker and Headphones request the respective echo-cancellation constraints and respect a saved manual choice. Device pending. |
| C2 | P0 | Send the new upload fields (`monitor`, `beat_position`) from `ENGINE_CONTRACT.md`; play `url` by default; add a per-take Raw/Cleaned A/B using `raw_url` | A1, A2 | API test confirms fields arrive; A/B plays both files | done | Chromium mic and upload: form fields verified. Raw and Cleaned each play. Audio pytest also verifies both private media URLs. |
| C3 | P0 | Use `suggested_gain` as each track's default gain in the arrangement preview; monitor at full volume by default and scale down relative to suggested gain | A1 | Fresh project: vocal and beat defaults come from metadata | done | Chromium verified unity monitor gain, slider reduction and independent arrangement playback. |
| C4 | P0 | Audio session reset after recording: `playback`, then `auto` | — | Code path covered by a unit test with a mocked `navigator.audioSession` | done | Chromium mic with mocked audioSession: playback then auto after normal and interrupted takes. Device pending. |
| C5 | P1 | Input level meter and clip light while recording (`AnalyserNode` on the mic stream, never connected to the speakers) | C1 | Meter moves with fake-mic input in Chromium; no audio path from mic to output | done | Chromium fake microphone registers a nonzero input level. The graph terminates at the analyser. Device pending. |
| C6 | P1 | Interruption recovery: track `ended`/`mute`, `audioSession` state `interrupted`, page hidden → stop, save the partial take, tell the artist | C1 | Simulated track end saves the take | done | Chromium simulated track end saves a partial take and shows confirmation. Other interruption handlers need device testing. |
| C7 | P1 | Restore keeps newer takes; new takes mark the active mix stale instead of deleting it, so Export stays available | — | API tests for both | done | Mobile browser test adds a new take, restores v1, nudges the newer clip and verifies it remains saved and Export stays available. |
| C8 | P1 | Headphone route hint: after permission, check `enumerateDevices()` input labels and `devicechange` to preselect the mode | C1 | Unit test with mocked device lists | done | Chromium mocked input labels and devicechange select Headphones and Speaker. Manual override wins. Device pending. |
| C9 | P1 | Use measured sync: show "Synced from beat" when `sync.method` is `measured`; offer to add `sync.correction_ms` to the latency setting | A3 | UI test with a fixture response | done | Browser fixture shows Synced from beat and applies −35 ms to saved latency. Audio pytest verifies measured sync from synthetic beat bleed. |
| C10 | P1 | CI on GitHub Actions (free for public repos): frontend build, `pytest`, Playwright Chromium and WebKit smoke tests | — | Green run on the branch | done | Workflow adds espeak-ng, audio pytest, music checks and Linux WebKit alongside existing build and Chromium checks. See TEST_RESULTS.md for runs. |
| C11 | P1 | Update the stale "no doubles" hint | — | Hint lists only working instructions | done | Producer and help text list supported instructions. Frontend build passed. |
| C12 | P1 | Deploy merged `main` to Railway; health check; record the result | C1–C4, A1–A3 | `/api/health` OK on the live URL | done | Railway deployment 8508687915 succeeded for main at 75bde19. Health returned ok with Supabase. |
| C13 | P2 | Clip/take UI and data migration for punch-in, loop takes, trim, split, move, undo | A9 | Design agreed before code | todo | |
| C14 | P1 | Speaker overdubs | Engine v2 | Send only audible vocal IDs | ready for review | Chromium checked verse ID, armed lane exclusion and headphone omission |
| C15 | P1 | Headphones warning | Engine v2 | Warn above −20 dB | ready for review | Chromium with injected −19 dB result |
| C16 | P1 | Background vocal cleanup | Engine v2 | Queued uploads, progress and recovery | ready for review | 120 s original verified, four app tests passed |

## Cross-review

| Change | Author | Reviewer | Result | Date |
|---|---|---|---|---|
| Engine v2 0eecda8 | Claude | Codex | Approved with application guard 2e36040 for non-finite noise floors. Engine follow-up in ENGINE_CONTRACT.md. | 2026-12-17 |

## Physical iPhone tests still required

These cannot be automated from the cloud and are not claimed as done:

1. Speaker mode on iPhone 16 Pro Max, iOS 27.2+: beat audible from the loudspeaker at normal volume, no crackle, vocal clear after cleanup.
2. Headphone mode with wired headphones and with AirPods.
3. Interruption: incoming call during a take.
4. Export to Files.
