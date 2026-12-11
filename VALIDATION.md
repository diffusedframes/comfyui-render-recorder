# Validation — 0.3.0 preview

Checked 11 December 2026 on Windows, ComfyUI 0.47.4, Python 3.12.11, PyTorch 2.10.0+cu130.

## Completed

- Nine standard-library unit tests: submitted/resolved text, unsigned 64-bit seeds, credential-key redaction, cached output records, failed/running jobs, output path containment, opaque objects, disabling, unsupported APIs and recorder errors preserving original execution behavior.
- An isolated CPU-only ComfyUI server with this add-on and test-only fixture nodes.
- Native SaveImage: two 64 × 64 PNG outputs, adjacent records and original embedded prompt/workflow metadata retained.
- Native CreateVideo + SaveVideo: real 64 × 64 H.264 MP4, adjacent record and original embedded prompt/workflow metadata retained (inspected with ffprobe).
- Linked text transformed by a test node and consumed downstream: resolved text preserved, distinct from submitted text.
- Exact seed 18446744073709551615 preserved in the API graph and as decimal text in resolved settings.
- Repeating an identical graph: cached node/output provenance, distinct archives/sidecars, earlier records retained.
- Deliberately failing test node: completed_error archive, no invented outputs.

No model was loaded or sampled for these integration checks. Test fixture nodes are not included in the distributable add-on.

## Additional checks

- One user-triggered Z-Image Turbo inference run on ComfyUI 0.48.2 and RTX 3090: 1024 × 1024 PNG, seed 42, eight steps. Both CLIP text inputs and sampler settings were captured. The adjacent record matched the job; original PNG prompt and workflow metadata matched the saved archive. No capture errors. This verifies that workflow's recording, not its image quality or model performance.
- Six dashboard/backend tests: local assets, search/output/status filters, exact large seeds, original-byte downloads, media allowlisting, traversal/unsupported file blocking, malformed archive tolerance, foreign-host rejection for the loopback companion, and read-only routes.
- Browser review of the dashboard using the existing user-triggered render: preview, readable positive/negative text, settings/model tables, search empty state and file links. Prompt copy returned its browser success state; the automation's separate virtual clipboard did not expose the browser clipboard contents, so clipboard contents were not independently verified.
- JavaScript syntax checked. No remote asset requests are used by the dashboard.
- Updated 0.2.0 add-on loaded in an isolated ComfyUI 0.48.2 server: integrated dashboard and status routes responded successfully; PNG/MP4 recording, exact seed, linked text, cache and controlled-failure integration checks passed again.
- Browser “Download record” produced an actual JSON download. No browser console errors were reported during review.
- The repository-root entry point was loaded as a custom-node pack in an isolated ComfyUI 0.48.2 server. Integrated routes and the PNG/MP4 recording, exact-seed, linked-text, cache and controlled-failure checks passed through that Git-style layout as well.

## Pending

- LTX prompt enhancement and subgraphs, other models, and broader custom-node combinations.
- Other ComfyUI versions, operating systems, output node packs and distributed/multi-process execution.
- Long-running production use and performance/storage measurements.

The café and tram studies remain paused. These recording checks do not validate or restart those studies.

## 0.3.0 cleanup checks

Twenty-five unit/backend tests passed locally, including ten cleanup tests. They cover cancellation/no writes during preparation, single/bulk metadata deletion, unchanged original image/video bytes, cached/shared outputs with distinct sidecars, unknown files inside archives, records created after a confirmation snapshot, stale/expired/replayed confirmations, active recording, mismatched sidecars, cross-origin requests, linked metadata, corrupt records and controlled unlink failures. Tests use disposable synthetic files; no user render or archive was deleted.

The 0.3.0 repository-root package passed the PNG/MP4, linked-text, exact-seed, cached-output and controlled-failure integration checks on an isolated CPU-only ComfyUI 0.48.2 server. Browser checks confirmed single-record confirmation, bulk confirmation disabled until the exact phrase is entered, and cancellation retaining all three test records.

HTTP integration cleanup then removed one synthetic run and the remaining two using the bulk action. Four original media files retained identical SHA-256 hashes, including an original PNG intentionally placed inside an archive folder. Unrelated JSON was retained and owned adjacent records were removed. The test required a dedicated disposable runtime marker; user records were untouched.
