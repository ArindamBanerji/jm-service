"""Record the exact static files produced by Vite for deployment."""
import hashlib
import json
from pathlib import Path


def write_manifest(frontend: Path) -> None:
    dist = frontend / "dist"
    files: list[dict[str, str | int]] = []
    for path in sorted(item for item in dist.rglob("*") if item.is_file()):
        data = path.read_bytes()
        files.append({"path": path.relative_to(dist).as_posix(), "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()})
    build = json.loads((frontend / "src/data/build_meta.json").read_bytes())
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    manifest = {"schema_version": "cdk/deployment/1", "base_path": "/cdk/",
                "timestamp": build["timestamp"], "version": build["version"],
                "total_bytes": sum(int(row["bytes"]) for row in files), "file_count": len(files),
                "build_hash": digest, "files": files}
    (frontend / "deployment_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_manifest(Path(__file__).resolve().parent)
