# Codex assignment: application repairs (from Claude's code review)

Paste this into Codex as-is.

---

You are the lead application engineer on TWNN Studio (repo `tannerjt1990-sys/twin-studio-`). Claude is the lead audio engineer and is working in parallel on branch `claude/audio-engine`. Do not restart the project, redesign the layout, or remove working features. Zero spending: free tools and free GitHub Actions only.

## Read first

On branch `claude/audio-engine`: `CODE_REVIEW.md`, `WORK_ASSIGNMENTS.md`, `ENGINE_CONTRACT.md`. Fetch it with `git fetch origin claude/audio-engine`.

## Branch and file rules

- Work on a new branch `codex/app-engine` from `main`.
- You own: `frontend/src/main.tsx`, `studio-audio.ts`, `style.css`, `index.html`, `backend/app.py` (except the three spots below), `backend/storage.py`, `sign_in.py`, `providers.py`, `supabase/**`, `Dockerfile`, `compose.yaml`, `railway.json`, `tests/mobile-smoke.cjs`, `tests/storage_smoke.py`, new `tests/app/**`, new `.github/**`, `PROGRESS.md`, `BUILD_PLAN.md`.
- Do NOT edit: `backend/engines.py`, `backend/vocal_cleanup.py`, `backend/music_analysis.py`, `frontend/src/capture-profile.ts`, `tests/audio/**`, `CODE_REVIEW.md`, `ENGINE_CONTRACT.md`, `RECORDING_ENGINE.md`, `LICENSES.md`.
- In `backend/app.py`, leave these alone until Claude's branch merges: the `source()` upload handler, the `media()` file-name whitelist, and the channel-gain line in `produce()`.
- Claude's branch merges into `main` first. Then rebase `codex/app-engine` on `main`, resolve conflicts on your side, and ask Claude to cross-review before merging.
- Update only your own rows in `WORK_ASSIGNMENTS.md` (status + test results). Put your results under "Application" in `TEST_RESULTS.md`.

## Tasks in order

P0
1. **C1 Recording modes.** Add a Speaker / Headphones choice for recording. Use `captureConstraints(mode)` from `frontend/src/capture-profile.ts` for `getUserMedia` instead of the hard-coded constraints at `main.tsx:291`. Default to Speaker unless `defaultRecordingMode()` sees a headset input. Remember the choice in localStorage. Replace the "Use wired headphones" gate with this choice (keep it small, no layout redesign). Why: with echo cancellation off, iPhone 16 / iOS 27 Safari moves the beat to the earpiece at low volume (WebKit bug 326286). Speaker mode needs echo cancellation on.
2. **C2 New upload fields.** When uploading a microphone take, send `monitor` (`speaker` or `headphones`) and `beat_position` (beat time when the recorder started, before latency correction) as described in `ENGINE_CONTRACT.md` §2. File uploads send `monitor=none`. Keep playing `url` by default. Add a per-take Raw/Cleaned toggle that plays `raw_url` vs `url` for the selected clip.
3. **C3 Default gains.** Use each source's `suggested_gain` (when present) as the default channel gain in `starterChannels`, instead of the fixed 1.0 / 0.62. Play the beat monitor during recording at the instrumental channel's gain (`main.tsx:320` passes no channels today).
4. **C4 Audio session reset.** After recording stops, set `navigator.audioSession.type = 'playback'` and then `'auto'` (WebKit bug 282939), instead of restoring the previous type.

P1
5. **C5 Input meter** with a clip light while recording: an `AnalyserNode` on the mic stream. Never connect the mic stream to `context.destination`.
6. **C6 Interruption recovery:** handle track `ended` and `mute`, `navigator.audioSession` state `interrupted`, and `visibilitychange` to hidden. Stop the recorder, save the partial take, and show a message.
7. **C7 Versions:** `restore()` must not hide takes recorded after that version. A new take or nudge should mark the active mix stale instead of clearing `active`/`tracks`, so Export stays available.
8. **C8 Headphone hint:** after mic permission, read `enumerateDevices()` input labels and listen for `devicechange` to preselect the mode.
9. **C9 Measured sync:** when a take's `sync.method` is `measured`, show "Synced from beat". Offer to add `sync.correction_ms` to the current latency setting.
10. **C10 CI:** GitHub Actions workflow running the frontend build, `pytest` (including Claude's `tests/audio` once merged), and Playwright Chromium + WebKit smoke tests on push and PR.
11. **C11:** Change the producer hint text so it lists only instructions that work today (brighter, darker or warmer, more reverb, dry, drop the beat at 0:30).
12. **C12 Deploy:** after both branches merge, deploy `main` to Railway and confirm `/api/health`.

P2
13. **C13 Clips and takes:** propose a UI + data migration for punch-in, loop takes, trim, split, move and undo, building on `ENGINE_CONTRACT.md` §5. Design only. Wait for agreement before coding.

## Done means

- Frontend build and all tests pass, with real output pasted into `TEST_RESULTS.md`.
- Tests added for every task above (mock `getUserMedia`, `enumerateDevices` and `audioSession` where needed).
- Commit in small steps with clear messages and push `codex/app-engine`.
- Report back in plain English: what changed, test evidence, and what still needs a real iPhone. Never claim something works on an iPhone unless it was tested on one.
