"""Build a small, dependency-free install ZIP from an explicit allowlist."""
import hashlib
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
NAME = "diffusedframes_render_recorder"
FILES = ["__init__.py", "hooks.py", "recorder.py", "config.json", "dashboard.py", "deletion.py", "dashboard/index.html", "dashboard/style.css", "dashboard/app.js"]
DOCS = ["README.md", "LICENSE", "VALIDATION.md", "docs/manager-publication.md"]


def build():
    directory = ROOT / "dist"
    directory.mkdir(exist_ok=True)
    destination = directory / "diffusedframes-render-recorder-0.3.0-preview.zip"
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        for filename in FILES:
            archive.write(ROOT / NAME / filename, NAME + "/" + filename)
        for filename in DOCS:
            archive.write(ROOT / filename, NAME + "/" + filename)
        for path in sorted((ROOT / "examples").glob("*")):
            if path.is_file():
                archive.write(path, NAME + "/examples/" + path.name)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(".zip.sha256").write_text(digest + "  " + destination.name + "\n")
    print(destination)
    print("SHA-256: " + digest)


if __name__ == "__main__":
    build()
