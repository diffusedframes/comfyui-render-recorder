# Diffused Frames Render Recorder

An experimental, local ComfyUI add-on that automatically keeps a readable record of each queued execution. No extra node is needed in your workflow. No additional Python packages are required.

Version **0.3.0 preview** adds confirmed record cleanup to the local render dashboard. Recording was validated with ComfyUI **0.47.4** using CPU utility graphs saving native PNG and MP4 files, and with one real **Z-Image Turbo GPU image run on 0.48.2**. Python **3.12.11**, Windows. LTX inference remains unvalidated. This is a recording tool, not a reproducibility guarantee.

[Download the preview ZIP](https://github.com/diffusedframes/comfyui-render-recorder/releases/tag/v0.3.0-preview) · [Website guide](https://www.diffusedframes.com/guides/comfyui-render-records/) · [Report an issue](https://github.com/diffusedframes/comfyui-render-recorder/issues)

## Install

1. Stop ComfyUI.
2. Extract the download. Copy the `diffusedframes_render_recorder` folder into your installation's `custom_nodes` directory. The file should end up at `custom_nodes/diffusedframes_render_recorder/__init__.py`, without an extra nested folder.
3. Restart ComfyUI. Look for `[DF Render Recorder 0.3.0] Execution observation hooks installed.` in the startup log.
4. Open `/df-render-recorder/` on the **same local address and port as your running ComfyUI**. For example, an installation on port 8000 uses `http://127.0.0.1:8000/df-render-recorder/`; one on 8188 uses `http://127.0.0.1:8188/df-render-recorder/`. Check for “Recording automatically.” No node needs to be connected.
5. Drag `examples/recording-smoke-test.json` onto the canvas and run it. It saves one small, flat teal PNG without loading a model. Keep your existing workflow saved before opening the example.

ComfyUI Desktop: use its custom-node folder, not the application resources directory. Portable installations: use `ComfyUI/custom_nodes` inside the portable installation. There is no `pip install` step and no model download.

For a Git-based installation, clone this repository into `custom_nodes` instead of extracting the release ZIP. The root entry point loads the nested implementation. In a Git clone, `config.json` and the optional companion script are inside the nested `diffusedframes_render_recorder` directory; examples are at the repository root. Do not install both the clone and the ZIP.

The preview is not listed in ComfyUI Manager yet. Users need no account for the ZIP. The `diffusedframes` publisher identity is configured, but Registry publication is still pending; see [Manager publication notes](docs/manager-publication.md).

## Find your record

Open the dashboard at `/df-render-recorder/` to browse renders, preview saved images/video/audio, search prompts/model filenames/seeds, filter by output type or completion status, read captured prompts and settings, copy text, and download the original output or archive files. The library refreshes every 15 seconds while visible. It opens the newest record initially; select another run in the library to inspect it. Large archives are paginated in batches of 50.

The dashboard can delete recorder metadata after confirmation. It never queues, edits, deletes or publishes the original render. It uses local assets, without a CDN, remote fonts, analytics or an account. Video playback depends on browser codec support; the original file remains downloadable. Unfinished records may have newer runtime details in `resolved-inputs.json` than in their summary. The JSON status API is still available at `/df-render-recorder/api/status` (and the older `/status` endpoint for API clients). Browsers opening the old status URL are redirected to the dashboard.

For temporary browsing without restarting a running ComfyUI instance, run the companion using the **same Python environment as ComfyUI**:

```text
python custom_nodes/diffusedframes_render_recorder/dashboard.py --output-directory "YOUR_COMFYUI_OUTPUT_DIRECTORY" --status-url "http://127.0.0.1:8000/df-render-recorder/status" --port 8191
```

Replace the output directory and status address with your installation's values. Open `http://127.0.0.1:8191/df-render-recorder/`. The companion binds only to loopback, reads existing records and checks local recorder status. Stop it with Ctrl+C when finished. It uses `aiohttp`, already required by ComfyUI; there is no new dependency to install. It is not required when using the integrated dashboard after restarting ComfyUI.

Beside a saved output you should see an additional JSON file:

```text
output/video/clip_00001_.mp4
output/video/clip_00001_.mp4.df-012345abcdef.json
```

Open the JSON in a text editor. It includes the output's path and a relative link to the complete archive:

```text
output/df_render_records/YYYY-MM-DD/<queued-prompt-id>/
  run-record.json       summary, settings, model filenames and status
  prompts.txt           submitted and observed text inputs, labeled by node
  api-prompt.json       submitted execution graph
  workflow.json         editable UI workflow, when supplied by the frontend
  resolved-inputs.json  scalar inputs observed when nodes execute
  history.json          completed execution history
```

An API request may omit the UI workflow; the recorder cannot reconstruct its layout. `api-prompt.json` still records the submitted graph. Output nodes must report existing files inside ComfyUI's configured output directory for adjacent JSON files to be written. Temporary previews, arbitrary external saves and unreported files do not get sidecars; the job archive is still saved.

## Delete records while keeping your renders

- **Delete record** in the selected run opens a preview of the record archive and matching adjacent JSON files. Review the output filename and confirm **Delete record**. Cancel or Escape leaves every file untouched.
- **Delete all records** is below the library. It applies to the whole library, including filtered-out records. Review the counts, type `DELETE ALL RECORDS` exactly and confirm.
- Cleanup permanently removes only the recorder's fixed metadata files and verified adjacent sidecars. It preserves original images, videos and audio, exported Downloads copies, unrelated sidecars, and unknown files such as notes. Empty archive/date folders are removed only if they contain nothing else.
- Deletion waits until recording is idle and shares the recorder's execution lock. It uses a short-lived, single-use confirmation tied to a snapshot; changed records must be reviewed again. Unreadable/unverifiable records are preserved and reported. File-permission errors can leave a partially cleaned record for retry; check the result.
- Delete controls accept only local, same-origin dashboard requests. A network-hosted ComfyUI page can still browse records but cannot use cleanup remotely.
- The optional companion delegates cleanup to the running ComfyUI backend. After upgrading, restart ComfyUI to enable the new controls. If ComfyUI is unavailable or still running an earlier add-on version, the companion remains a browser without deletion support.

## What is captured

- Submitted text, settings and model filename inputs in the API graph.
- Resolved plain text and scalar inputs as nodes execute. This can capture text produced by a text-processing or prompt-enhancement node when another node consumes it.
- Seeds without rounding: original integers in the API graph; decimal strings in the settings summary and resolved inputs.
- Execution success/error, cached-node IDs, reported output files, timestamps and basic environment versions.
- Custom-node module/version information where available. This is not a full package inventory.

Text is indexed by node and input. The recorder does **not** automatically identify which text became final model conditioning. A node that generates, changes or encodes text internally without exposing it as a scalar input may not reveal that text. Opaque conditioning, tensor and model objects are represented by placeholders, never copied.

Cached nodes do not execute again, so their resolved inputs may be absent from the new archive. Inspect `cached_node_ids` and the earlier record. A cached output gets a new sidecar that identifies it as cached; earlier records are retained.

Jobs that reach ComfyUI's completion callback are marked `completed_success` or `completed_error`. A process crash can leave `running`; that does not mean the job succeeded. Before completion, `resolved-inputs.json` may be more current than `run-record.json` or `prompts.txt`.

## Privacy and storage

The recorder uploads no records and makes no external network requests. The dashboard communicates with your local server. Records remain on the computer running ComfyUI. If you have enabled ComfyUI network access, protect its existing HTTP file routes; local storage does not make an exposed ComfyUI server private.

Records can include private prompts, client details, filenames, workflow widgets, node responses and error messages. Common **named** credential fields are redacted. This is not a complete secret scanner: secrets in ordinary text, positional widget arrays or unusual fields may remain. Review the entire archive and adjacent JSON before sharing. Native metadata embedded by ComfyUI is not changed or sanitized by this add-on.

Model weights, input assets and model hashes are not included. Keep those separately if needed. No automatic cleanup is performed: each execution adds records, including cached and failed jobs. Delete records when they are no longer needed, after checking retention requirements.

## Disable or remove

Edit `config.json` and restart ComfyUI:

```json
{
  "enabled": false,
  "capture_resolved_inputs": true,
  "write_adjacent_sidecars": true
}
```

`capture_resolved_inputs: false` retains submitted graphs and completion records without observing runtime inputs. `write_adjacent_sidecars: false` keeps only the central archive. `enabled: false` disables all recording. The environment variable `DF_RENDER_RECORDER_DISABLED=1` also disables it. ComfyUI's `--disable-metadata` disables this recorder as well.

To uninstall, stop ComfyUI, move the add-on folder out of `custom_nodes`, and restart. Existing records stay on disk. ComfyUI core files and workflows are not modified.

## Compatibility and limitations

The add-on observes ComfyUI's execution functions with guarded wrappers. It checks the node execution API signature and disables itself if that signature is unsupported. Future core changes or other extensions wrapping the same functions can affect compatibility. Check the status endpoint and run the smoke test after an update.

Capture limits: 2,000 observed nodes per job; 128 invocations per node (plus latest inputs); 512 items per runtime list; 200,000 characters per runtime string; nesting depth 40. Relevant truncation notices are recorded. Submitted graphs have no equivalent list/text truncation. Large graphs can consume noticeable disk space and recording adds some overhead. `execution_observation_seconds` includes overhead; it is not GPU generation time.

Only primitive JSON-like data is serialized. Filenames are evidence of selected inputs, not proof that the same weights or dependencies are installed. Record errors are logged without replacing the original node result or exception. A disk error can still leave an incomplete archive or missing sidecar.

## Validation and contribution

See `VALIDATION.md` for the checks completed and the checks still pending. The smoke-test workflow is deliberately model-free. Test a normal workflow separately before relying on records in production. Please include ComfyUI version, recorder version, output node type and a scrubbed example when reporting issues.

Released under the MIT licence. Developed for [Diffused Frames](https://www.diffusedframes.com/).
