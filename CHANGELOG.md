# Changelog

## 0.3.0 preview — 11 December 2026

- Add **Delete record** and **Delete all records** with a metadata preview and confirmation. Bulk cleanup requires typing `DELETE ALL RECORDS`.
- Preserve original media, exported copies, unrelated sidecars and unknown archive files.
- Use single-use snapshot confirmations, reject changed/expired requests, and block cleanup while recording.
- Accept cleanup only from the local dashboard; the companion delegates to the backend recorder lock.
- Configure the existing `diffusedframes` publisher ID. This release is not yet listed in Manager/Registry.


## 0.2.0 preview — 11 December 2026

- First public preview of automatic local execution records and the read-only render dashboard.
- Image, video and audio previews where the browser supports the output format.
- Search by text, model filename or seed; filter by image/video and run status.
- Read submitted and observed prompts/settings, copy text and download original files or records.
- No visible workflow node is required. Existing outputs and native metadata are retained.
- Includes MIT-licensed source, a model-free smoke-test workflow and validation notes.

See `VALIDATION.md` for the tested environments and limits. LTX inference remains unvalidated. This release is not listed in ComfyUI Manager or the Comfy Registry.
