"""Stage a verified Hugging Face snapshot on the local POSIX filesystem.

The global-volume copy is only a reusable cache; never use it directly for
inference and never alter the old Hub cache or AnythingLLM data.
"""
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import uuid
import time

log = logging.getLogger("model-cache")
GIB = 1024**3


def verify(path, size, digest, algorithm):
    try:
        if not path.is_file() or path.stat().st_size != size or size == 0:
            return False
        h = hashlib.new(algorithm)
        if algorithm == "sha1":
            h.update(f"blob {size}\0".encode())
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(8 * 1024**2), b""):
                h.update(chunk)
        return h.hexdigest() == digest
    except OSError:
        return False


def metadata(file):
    lfs = file.lfs
    digest = (lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)) if lfs else file.blob_id
    size = file.size
    algorithm = "sha256" if lfs else "sha1"
    if not digest or len(digest) != (64 if lfs else 40) or not isinstance(size, int) or size <= 0:
        raise ValueError(f"Missing file integrity metadata: {file.rfilename}")
    return size, digest, algorithm


def needed(name):
    return name.endswith((".safetensors", ".json", ".model", ".txt", ".tiktoken", ".jinja", ".jinja2", ".vocab", ".merges"))


def safe_relative(name):
    p = Path(name)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError("Unsafe model file path")
    return p


def validate_snapshot(root):
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or not cfg.get("model_type"):
        raise ValueError("Missing model_type in config.json")
    for path in root.rglob("*.json"):
        if ".cache" in path.relative_to(root).parts:
            continue
        try:
            with path.open(encoding="utf-8") as f:
                data = json.load(f)
            if path.name.endswith(".safetensors.index.json"):
                weight_map = data.get("weight_map")
                if not isinstance(weight_map, dict) or not weight_map:
                    raise ValueError("Empty weight map")
                for name in set(weight_map.values()):
                    if not (root / safe_relative(name)).is_file():
                        raise ValueError(f"Missing shard: {name}")
        except (ValueError, TypeError, OSError, AttributeError) as exc:
            raise ValueError(f"Invalid model JSON: {path.relative_to(root)}") from exc
    if not list(root.rglob("*.safetensors")):
        raise ValueError("No safetensors weights found")


def mirror_file(src, dst, spec):
    """Keep only verified copies in a new cache namespace."""
    temp = dst.with_name(dst.name + ".partial-" + uuid.uuid4().hex)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, temp)
        if not verify(temp, *spec):
            raise OSError("Persistent cache readback failed")
        os.replace(temp, dst)
    except OSError:
        log.warning("Could not persist verified cache file %s; using local copy", dst.name)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def restore_verified_snapshot(checkpoint, stage, mirror, revision):
    """Reuse only a complete manifest-backed snapshot; never trust partial caches."""
    root = mirror / hashlib.sha256(checkpoint.encode()).hexdigest()
    if revision and (len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision)):
        return False
    try:
        candidates = [root / revision] if revision else sorted(
            root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return False
    for cached in candidates:
        try:
            manifest = json.loads((cached / ".verified-snapshot.json").read_text())
            if manifest["checkpoint"] != checkpoint or manifest["revision"] != cached.name:
                continue
            if len(cached.name) != 40 or any(c not in "0123456789abcdef" for c in cached.name):
                continue
            files = manifest["files"]
            if not files or "config.json" not in files:
                continue
            plan = [(safe_relative(name), tuple(spec)) for name, spec in files.items()]
            if not all(verify(cached / rel, *spec) for rel, spec in plan):
                continue
            if shutil.disk_usage(stage).free < sum(spec[0] for _, spec in plan) + 5 * GIB:
                raise RuntimeError("Insufficient local staging disk for cached checkpoint")
            for rel, spec in plan:
                dest = stage / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cached / rel, dest)
                if not verify(dest, *spec):
                    raise ValueError("Cached checkpoint copy failed verification")
            validate_snapshot(stage)
            log.info("Restored verified checkpoint offline: %s revision=%s", checkpoint, cached.name)
            return True
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            log.warning("Verified snapshot unavailable: %s", cached.name)
    return False


def prepare(checkpoint, stage, mirror, revision=None):
    if restore_verified_snapshot(checkpoint, stage, mirror, revision):
        return
    from huggingface_hub import HfApi, hf_hub_download
    # Pin the entire snapshot to one resolved commit, not a moving main branch.
    for attempt in range(5):
        try:
            info = HfApi().model_info(checkpoint, revision=revision, files_metadata=True)
            break
        except Exception as exc:
            # Retry only transport failures; authentication and invalid revisions
            # must fail immediately rather than masking configuration errors.
            if not isinstance(exc, OSError) and type(exc).__name__ not in (
                "ConnectError", "ConnectTimeout", "ReadTimeout", "NetworkError"
            ):
                raise
            if attempt == 4:
                raise
            delay = 2 ** (attempt + 1)
            log.warning("Model metadata connection failed; retrying in %ds", delay)
            time.sleep(delay)
    if not info.sha or len(info.sha) != 40:
        raise ValueError("Missing immutable model revision")
    files = [f for f in info.siblings if needed(f.rfilename) and (f.size != 0 or f.rfilename.endswith((".json", ".safetensors")))]
    if not any(f.rfilename == "config.json" for f in files) or not any(f.rfilename.endswith(".safetensors") for f in files):
        raise ValueError("Checkpoint has no config or safetensors")
    plan = [(f, metadata(f)) for f in files]
    required = sum(spec[0] for _, spec in plan) + 5 * GIB
    free = shutil.disk_usage(stage).free
    if free < required:
        raise RuntimeError(f"Insufficient local staging disk: {free/GIB:.1f} GiB free; need {required/GIB:.1f} GiB. Increase container disk.")
    persistent = mirror / hashlib.sha256(checkpoint.encode()).hexdigest() / info.sha
    log.info("Preparing %s revision=%s files=%d local space required %.1f GiB", checkpoint, info.sha, len(plan), required/GIB)
    for f, spec in plan:
        rel = safe_relative(f.rfilename)
        dest = stage / rel
        cached = persistent / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if verify(cached, *spec):
            try:
                shutil.copyfile(cached, dest)
                if verify(dest, *spec):
                    log.info("Verified cached file %s", rel)
                    continue
            except OSError:
                pass
        log.info("Downloading verified file %s", rel)
        result = hf_hub_download(checkpoint, f.rfilename, revision=info.sha, local_dir=stage, force_download=True)
        if Path(result).resolve() != dest.resolve() or not verify(dest, *spec):
            raise ValueError(f"Downloaded file failed integrity verification: {rel}")
        mirror_file(dest, cached, spec)
    validate_snapshot(stage)
    # Publish metadata only after the complete persistent snapshot verifies.
    if all(verify(persistent / safe_relative(f.rfilename), *spec) for f, spec in plan):
        manifest = {"checkpoint": checkpoint, "revision": info.sha,
                    "files": {f.rfilename: spec for f, spec in plan}}
        tmp = persistent / (".verified-snapshot-" + uuid.uuid4().hex)
        try:
            tmp.write_text(json.dumps(manifest), encoding="utf-8")
            os.replace(tmp, persistent / ".verified-snapshot.json")
        except OSError:
            log.warning("Could not publish offline snapshot manifest")
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    log.info("Verified complete checkpoint %s revision=%s", checkpoint, info.sha)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    prepare(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] or None)


def ollama_files(root, tag):
    name, version = tag.split(":")
    rel = Path("manifests/registry.ollama.ai/library") / name / version
    raw = (root / rel).read_bytes()
    manifest = json.loads(raw)
    if manifest.get("schemaVersion") != 2 or not manifest.get("layers"):
        raise ValueError("Invalid Ollama manifest")
    specs = []
    for item in [manifest["config"], *manifest["layers"]]:
        digest = item["digest"]
        size = item["size"]
        if not isinstance(digest, str) or not digest.startswith("sha256:") or len(digest) != 71:
            raise ValueError("Invalid Ollama blob hash")
        int(digest[7:], 16)
        specs.append((Path("blobs") / digest.replace(":", "-"), (size, digest[7:], "sha256")))
    return rel, raw, specs


def copy_ollama_snapshot(source, destination, tag, persist=False):
    """Copy only the requested tag's complete, verified blobs and manifest."""
    try:
        rel, manifest, files = ollama_files(source, tag)
        for path, spec in files:
            if not verify(source / path, *spec):
                raise ValueError("Incomplete Ollama blob")
            if persist:
                if not verify(destination / path, *spec):
                    mirror_file(source / path, destination / path, spec)
            else:
                (destination / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / path, destination / path)
            if not verify(destination / path, *spec):
                raise ValueError("Ollama cache copy failed verification")
        manifest_path = destination / rel
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        # Publish the manifest only after every referenced blob is valid.
        tmp = manifest_path.with_name(manifest_path.name + ".partial-" + uuid.uuid4().hex)
        try:
            tmp.write_bytes(manifest)
            if tmp.read_bytes() != manifest:
                raise ValueError("Ollama manifest readback failed")
            os.replace(tmp, manifest_path)
        finally:
            tmp.unlink(missing_ok=True)
        log.info("Verified Ollama cache copied for %s", tag)
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("Ollama cache not reusable for %s (%s)", tag, type(exc).__name__)
        return False
