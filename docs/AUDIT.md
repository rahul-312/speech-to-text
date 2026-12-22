# Repository audit, 22 December 2026

Reviewed the application, local feature extraction, dataset release and tokenizer code, tests, dependency manifests, configuration and Docker packaging at 8ac1a61. Recognition remains intentionally unavailable. Its persistence tests use a fake engine. No training data, hosted speech APIs or production databases were used.

## Confirmed issues and remediation

Severity reflects impact in this repository. A package advisory establishes an affected version, without establishing that a vulnerable feature is reachable here.

| Priority | Evidence and root cause | Change and verification |
| --- | --- | --- |
| High | pip-audit flagged seven Django advisories and multiple pip advisories, including duplicate entries. | Pinned Django 6.1.4 per the [Django security release](https://www.djangoproject.com/weblog/2026/dec/02/security-releases/). Updated the project virtual environment's pip from 24.3.1 to 26.3.1. Repeat scan clean. |
| High | The socket accepted idle peers indefinitely before authentication. Recording limits applied only after start. | Expire unstarted sockets after 15 seconds with close code 4408. Tested expiry and normal startup. |
| High for future recognition | A stale full-model save on rename could revert status and duration after finalization. | Save only title and update time. Regression interleaves a finalization between loading and saving. |
| Medium | Finalization exceptions were logged while reporting success. A whitespace final cleared pending words. | Report interruption and an error on failed persistence. Keep the interim through a blank final. Injected both cases in consumer tests. |
| Medium | Deep JSON and unpaired Unicode surrogates could raise uncaught exceptions. Control parsing lacked a size check. | Bound controls to 8,192 characters, handle parser recursion and reject invalid passcode encodings. Tested malformed frames. |
| Medium | Authentication waited for audio queue overflow, leaving replay without a timeout. Stop could wait indefinitely. Malformed JSON and growing browser send buffers lacked failure handling. | Added 15-second connect and stop timers, a backlog threshold of about 15 seconds of PCM, and immediate cleanup on local failure. Tested late events, malformed JSON and slow sends. |
| Medium | Floating point accumulation at 44.1 kHz lost a sample at the one-second boundary. Processing could continue after flush. | Integer timing and terminal flush. Tested exact counts and constant amplitude across 128-sample blocks at 16, 44.1 and 48 kHz. |
| Medium | Canonically equivalent speaker IDs could enter different splits because only case folding was applied. | Normalize case-folded IDs to NFC. Regression uses composed and decomposed IDs. |
| Medium | Read-aloud could start after Stop or navigation while voices loaded. The timeout left an event listener attached. | Invalidate old playback callbacks and clean up both listener and timer. Tested delayed voice loading. |
| Low | Access checks downloaded history and DRF discarded prefetched segments during PATCH. | Use authenticated OPTIONS and load segments only when serialized. Added query-count assertions. |
| Low | CLI replay accepted an empty WAV because zero samples matched the header. | Reject empty input and cover it with a WAV fixture. |

## Preventive hardening

- Protected REST responses now carry no-store. No shared-cache leak was observed.
- Dataset validation rejects anchored paths before filesystem resolution. Tests cover absolute paths and parent traversal.
- Docker runs as nobody after collecting static assets. Uvicorn receives a 65,536-byte message limit and queue length 16. Its installed CLI accepts both flags. The largest supported audio message is 64,000 bytes. The image still needs a build and startup test against a disposable database. A writable volume with suitable permissions is needed for containerized SQLite.

## Historical measurements before account migration

Windows, Python 3.13.1, in-memory SQLite, DRF APIClient, 10 transcripts with 100 segments each and 10,000 ASCII text characters per segment. One warm-up and 30 timed requests per operation. The paired run below compared both paths on Django 6.1.4, reinstating the old prefetch for the PATCH comparison. Times are local medians, excluding network and browser rendering.

| Operation | SQL statements before → after | Response bytes before → after | Median ms before → after |
| --- | ---: | ---: | ---: |
| Access check | 2 → 0 | 102,022 → 1,465 | 5.39 → 2.34 |
| Rename | 4 → 3 | 1,007,586 → 1,007,586 | 22.45 → 18.53 |

Separate runs under different load gave 2.84 → 2.32 ms for access and 11.95 → 15.32 ms for rename. Query and byte reductions are repeatable. A production latency improvement remains unproven. The feature extractor was unchanged.

## Verification

| Check | Result |
| --- | --- |
| Backend pytest | 23 baseline, 46 on SQLite and the same 46 on isolated PostgreSQL 15 |
| Engine unittest discovery | 12 baseline, 16 final |
| Frontend Vitest | 13 baseline, 34 final |
| Ruff, Oxlint, TypeScript build mode, git diff whitespace check | Passed |
| Vite production build | Passed, main JS 323.43 kB, 102.53 kB gzip |
| Django static collection and migration drift | 157 assets, no model changes |
| npm audit, pip-audit on installed environment, pip check | No known findings after updates, no broken requirements |
| Django deployment check | W004 and W008 resolved. W005 and W021 retained pending domain-wide TLS review |

## Follow-up verification

- A three-second Windows default microphone capture and a synthetic 440 Hz tone each passed through FeaturePreview in 100 ms chunks. Each produced 48,000 mono PCM16 samples at 16 kHz and 299 frames with finite 80-band summaries. Microphone peak was −49.48 dBFS and RMS was −71.23 dBFS. The synthetic peak was −12.04 dBFS and RMS was −15.05 dBFS. Neither clipped. Audio stayed in memory and was discarded. The quiet microphone input confirms a signal, but does not establish spoken voice quality. Browser capture and real device removal remain unverified.

- Production enables HTTPS redirects, one-hour HSTS and WSS enforcement. Uvicorn handles proxy trust through FORWARDED_ALLOW_IPS. Tests cover raw forwarded headers, secure requests and plaintext WebSocket rejection.
- Three synthetic streams through local Uvicorn delivered 1,800 chunks over 60 seconds with p95 6.79 ms and maximum 29.08 ms. With two workers, three streams delivered 600 chunks over 20 seconds with p95 4.45 ms and maximum 5.70 ms. These are loopback send-to-feature timings with synthetic PCM and simulated proxy headers. They exclude physical capture and TLS.
- Device loss and worklet failure now release capture, preserve buffered playback and mark the test interrupted. Mock device tests cover listener cleanup.
- Additional files include .dockerignore, backend/config/settings.py, backend/tests/test_production.py, backend/transcriptions/management/commands/mark_interrupted.py, frontend/src/audio/microphone.ts and microphone.test.ts, frontend/src/useRecorder.ts, frontend/src/recorderState.ts and recorderState.test.ts, scripts/check_container.py and scripts/check_streaming.py.

## Open risks and limits

- **High before public exposure.** Verify HTTPS redirects, WSS, proxy header sanitization and HSTS at the real ingress. Set trusted proxy CIDRs explicitly. Restrict direct access to the service. No Docker executable or hosted deployment was available for verification.
- **Medium.** Recording slots and sign-in budgets are shared. Pending authenticated connections are still capped per process. Rate-limit new connections at ingress and test database failover before scaling.
- **Medium.** Browser microphone capture, hardware loss, browser permissions, slow networks and full-duration concurrent recordings need device and load tests. Browser WAV duration is checked after decoding. Audio memory pressure remains possible. The worklet still uses weighted averaging and has no dedicated anti-alias filter.
- **Medium for model development.** Speaker normalization cannot detect aliases or similar recordings with different PCM. Script checks cannot verify spoken language, consent scope or transcription accuracy. No real model accuracy or inference latency was measured.
- **Low.** Large transcript detail responses, full first-segment previews and substring search can be expensive. Measure representative PostgreSQL workloads before changing the API or adding indexes. Python transitive dependencies and Docker base tags remain unpinned. The pip upgrade applies to this virtual environment only.

## Files changed during the initial audit

- Root — Dockerfile, README.md, requirements.txt and docs/AUDIT.md.
- backend/transcriptions — consumers.py, permissions.py, recognition.py, serializers.py and views.py.
- backend/tests — test_api.py and test_consumer.py.
- frontend/public — pcm-worklet.js.
- frontend/src — App.tsx, api.ts, api.test.ts, audio/previewSocket.ts, audio/previewSocket.test.ts, pcm-worklet.test.js, speech.ts and speech.test.ts.
- speech_engine — data.py, replay.py, test_audio.py and test_data.py.

## Pasted review reconciliation

| ID | Verified state and decision |
| --- | --- |
| H1 | Session authentication and owner-scoped history, search and segment operations. Cross-account and unassigned record tests pass. Only authorized administrators should receive management privileges. |
| H2 | Database-backed limits by address and account across workers. Passwords and usernames are excluded from rejection logs. |
| H3 | Login uses Django sessions and CSRF. Logout revokes the session, clears cached queries and alerts other tabs. Active sockets recheck credentials every 15 seconds. |
| H4, L1, L2 | Authenticated sockets have a start deadline and local pending cap. Database leases enforce the recording cap across workers and automatically expire after a crash. |
| H5 | Rejected over-budget dataset inputs before hashing, added record and label bounds and tests for atomic rejection. Duplicate detection still grows with unique recordings up to the record cap. |
| M1 | No confirmed tail loss on ordered WebSocket delivery. The client now checks the final sample acknowledgement on a normal stop. Server-enforced limits may intentionally truncate audio. |
| M2 | Controlled message shapes and lengths, three malformed controls close the socket. Tests include oversized binary and control frames. |
| M3 | Tests inject failures in send, finish and event consumption and verify context exit. Stalled sends time out and cancel. A future recognizer must support cooperative cancellation. |
| M4 | Track queue depth, overload and maximum audio sink send time. Under backlog, coalesce intermediate updates and preserve the final counters. |
| M5 | Validate a bounded WAV prefix before full decode, including declared chunk bounds, channels and duration. Browser decoding still uses memory proportional to the recording. |
| M6 | Startup reconciliation tests protect recent recordings. No audio resume or durable preview storage. |
| M7, L4 | Extracted idempotent recorder cleanup. Unit tests simulate rapid stop, restart, disposal and late microphone permission. Browser navigation still needs an end-to-end test. |
| M8 | Existing TLS configuration verified locally. Public checks deferred by request. |
| L3 | Added independent voice selection and script tests, plus a stop/restart callback regression. |
| L5 | Reject transcript text on PATCH. Manual text and segment edits are bounded. The ASGI request cap includes chunked uploads. |
| L6 | GitHub Actions workflow added locally. Remote execution and Docker build remain unverified. |

Three paired runs with 100 queued 100 ms chunks of silence reduced feature summaries from 101 to 11. Median serialized summary payload fell from 180,445 to 19,664 bytes, excluding message type and framing. Each run finished with 160,000 samples and 999 frames. A separate Uvicorn run verified the new acknowledgement for three simultaneous streams, 450 chunks total, with 6.96 ms p95 local round trip.

This pass also changed backend/config/asgi.py, backend/tests/test_session.py, backend/transcriptions/feature_preview.py and session.py, frontend/src/passcode.ts and passcode.test.ts, frontend/src/replay.ts and replay.test.ts, frontend/src/audio/recorderSession.ts and recorderSession.test.ts, docs/DATASET.md and .github/workflows/checks.yml.

## Account and coordination migration

The account migration supersedes earlier shared-passcode instructions. The ASR
training roadmap is unchanged. Production requires PostgreSQL. Migration 0002
adds a protected owner reference, an owner/date index, login budgets and
recording slots. Unassigned rows are invisible through the application API.
A trusted administrator must explicitly assign legacy records. New records
derive their owner from the authenticated session for both REST and recognition.

Two separate Uvicorn processes using one local PostgreSQL database accepted
two concurrent recordings with a configured cap of two and rejected a third.
Two 18-second test streams delivered 360 chunks through lease renewal. Login
and logout succeeded across processes. This checks coordination on loopback,
without simulating public TLS or regional database failure.

Additional changes include backend/config/urls.py, transcriptions/accounts.py,
slots.py, admin.py, models.py, migration 0002, frontend/vite.config.ts and the
database settings and test scripts. The old permissions.py and browser
passcode helpers were retired. The container smoke test uses isolated
PostgreSQL. A real Docker build and hosted ingress remain unverified.

## Follow-up review of cancellation and contention

The previous [GitHub run](https://github.com/rahul-312/speech-to-text/actions/runs/51036044338)
passed the dependency scans and Docker smoke test. The following changes
were verified locally after that run.

| Finding | Verification and change |
| --- | --- |
| HTTP response lifecycle | Django normally reads the body first. No double response was observed. The ASGI wrapper now validates the declared length and buffers up to 1 MiB of API body before dispatch. Oversized requests never enter Django. Fixed-length JSON and chunked uploads returned 413 on local Uvicorn. |
| Login reservations | No first-insert failure reproduced. PostgreSQL tests used 16 concurrent requests per case with a three-attempt budget. Shared address and shared username each produced three 401s and thirteen 429s. A targeted account can still be locked for the remainder of its fixed 60-second window. |
| Recording slots | Twenty-four simultaneous claims on four slots produced four owners. Login and slot reservations now retry escaped unique conflicts, serialization failures and deadlocks up to twice outside caller-owned transactions. |
| Recorder initialization | The original connecting UI disabled Stop. Cancel now releases the context and rejects late microphone handles. Immediate PCM is buffered until the transport attaches. Mock tests cover resume, permission delay and first and last samples. |
| Ingress | The local pending cap remains per worker. [Ingress configuration](INGRESS.md) is an example awaiting deployment and validation. |
| Cancellation | Creation and finalization each have a five-second cooperative timeout. Cancellation before completion marks the row interrupted. Cancellation during final persistence lets the selected status commit before propagating. A stalled database or process crash can still require recovery. |
| Abort during drain | A late abort now overrides queued Stop while preserving accepted audio. Tests exercise send, finish and WebSocket disconnect during a slow write. |

PostgreSQL passed 65 backend tests. SQLite passed 62 and skipped the three
PostgreSQL contention tests. All 37 frontend tests and 16 engine tests passed,
along with Ruff, Oxlint, TypeScript and the Vite production build.

## Follow-up on protected writes and capture startup

The cancellation regression reproduced a missing database error before the
fix. A failed protected write now logs the original exception and chains it
to the caller's cancellation. The pre-socket buffer holds at most 150 chunks
of 3,200 bytes each. Overflow closes the audio context and discards a late
microphone handle. A mounted React test using jsdom and a mocked permission
prompt verifies that cancelling before permission resolves stops the late
track, opens no socket and leaves the recording page idle.

The API wrapper now passes a single ASGI event through unchanged after
checking its size. A paired local microbenchmark compared the previous and
updated wrappers with a one-read stub, using seven runs per case. Median
wrapper time fell from 4.11 to 3.34 microseconds for empty requests (20,000
calls per run) and from 1,225 to 2.14 microseconds for a preallocated 1 MiB
event (100 calls per run). These figures exclude network transport, Django
and parsing. Both oversized fixed-length and chunked requests returned 413
through Uvicorn.

The updated suite passed 68 backend tests on PostgreSQL, 65 on SQLite with
three PostgreSQL-only skips, 40 frontend tests and 16 engine tests.
