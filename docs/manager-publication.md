# Preparing a ComfyUI Manager listing

This preview is distributed through the Diffused Frames website and GitHub Releases. It is not currently listed in Manager or the Registry. Downloading and using the add-on does not require an account.

## Registry route

The publisher needs to sign in to [Comfy Registry](https://registry.comfy.org/), create a publisher identity and create a publishing API key. The official [publishing guide](https://docs.comfy.org/registry/publishing) describes the steps. A Registry publisher ID is permanent; choose it deliberately.

After the owner has created the publisher, fill in `PublisherId` under `[tool.comfy]` in `pyproject.toml`. Review the packaged file list and the [Registry standards](https://docs.comfy.org/registry/standards), then publish a suitable version with Comfy CLI or a deliberately configured release workflow. The included GitHub workflow only tests/packages; it does not publish to the Registry.

Keep publishing keys out of files, issue reports and chat messages. Use a local secret prompt or GitHub Actions secret when actually configuring publication. Creating the GitHub repository does not establish a Registry listing or approval. Versioned Registry releases cannot be replaced in place.

## Git-based Manager route

The official [Manager publishing guide](https://docs.comfy.org/custom-nodes/backend/manager) also documents a repository/list pull-request route. That needs a GitHub account and an accepted listing change. Availability depends on the Manager version and its data sources; a pull request is not an immediate listing.

This repository includes a root ComfyUI entry point for Git clones. The website/release ZIP contains a direct install folder; use one installation method at a time to avoid loading two copies.
