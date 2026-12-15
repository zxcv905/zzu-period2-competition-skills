#!/usr/bin/env python3
"""Validate one self-contained Skill; --smoke runs its synthetic case in isolation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ALLOWED = {".md", ".json", ".csv", ".txt", ".py", ".sh"}
MAX_FILES, MAX_FILE, MAX_TOTAL = 50, 500 * 1024, 2 * 1024 * 1024
SECRET_PATTERNS = [
    re.compile(r"asp_[A-Za-z0-9]{16,}"), re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"(?:PLAYGROUND_TOKEN|GITHUB_TOKEN|BOHRIUM_API_KEY)\s*=\s*[^\s<][^\s]*"),
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(root: Path, require_github: bool = False) -> tuple[list[str], list[dict[str, object]]]:
    problems: list[str] = []
    manifest: list[dict[str, object]] = []
    if not root.is_dir():
        return [f"not a directory: {root}"], manifest
    skill = root / "SKILL.md"
    if not skill.is_file():
        problems.append("SKILL.md is missing at package root")
    else:
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
        if not match:
            problems.append("SKILL.md has no LF-delimited YAML frontmatter")
        else:
            fields = re.findall(r"^([A-Za-z_-]+):", match.group(1), re.M)
            if set(fields) != {"name", "description"} or len(fields) != 2:
                problems.append(f"frontmatter must contain only name and description; found {fields}")
            name = re.search(r"^name:\s*([^\n]+)$", match.group(1), re.M)
            if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name.group(1).strip()):
                problems.append("frontmatter name must be a non-empty lowercase slug")
            try:
                import yaml  # type: ignore
                parsed = yaml.safe_load(match.group(1))
                if not isinstance(parsed, dict) or set(parsed) != {"name", "description"} or not all(isinstance(parsed.get(key), str) and parsed[key].strip() for key in ("name", "description")):
                    problems.append("frontmatter YAML must contain non-empty string name and description only")
            except ImportError:
                # Regex checks above remain a dependency-free structural fallback.
                pass
            except Exception as exc:
                problems.append(f"frontmatter YAML cannot be parsed: {type(exc).__name__}: {exc}")
    required = ["runtime.md", "references/method.md", "references/runtime.md", "scripts/run_case.py", "scripts/diagram_engine.py",
                "scripts/domain.json", "examples/synthetic_case.json", "examples/synthetic_task.md",
                "examples/synthetic_graph.json", "examples/synthetic_source.md", "examples/EXPECTED.md"]
    for rel in required:
        if not (root / rel).is_file():
            problems.append(f"required resource missing: {rel}")
    if (root / "SUBMISSION.md").exists():
        problems.append("SUBMISSION.md is intentionally not part of this Q1/Q3/Q4/Q5 package")
    github = root / "GITHUB_URL.txt"
    if require_github and not github.is_file():
        problems.append("GITHUB_URL.txt is required")
    if github.is_file():
        lines = github.read_text(encoding="utf-8").splitlines()
        if not lines or not re.fullmatch(r"https://github\.com/[^\s]+", lines[0]):
            problems.append("GITHUB_URL.txt first line must be a public HTTPS GitHub URL")
        if len(lines) > 2:
            problems.append("GITHUB_URL.txt has more than two lines")
        if len(lines) == 2:
            candidate = (root / lines[1]).resolve()
            if root not in candidate.parents or not candidate.exists():
                problems.append("GITHUB_URL.txt second line does not resolve inside the package")
    files: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            problems.append(f"symlink: {rel}")
        elif path.is_file():
            files.append((path, rel))
        elif path.is_dir():
            continue
        else:
            problems.append(f"unsupported filesystem entry: {rel}")
    if len(files) > MAX_FILES:
        problems.append(f"{len(files)} files exceeds {MAX_FILES}")
    total = 0
    for path, rel in files:
        size = path.stat().st_size
        total += size
        if size > MAX_FILE:
            problems.append(f"{rel}: {size} bytes exceeds {MAX_FILE}")
        if path.suffix.lower() not in ALLOWED:
            problems.append(f"{rel}: extension {path.suffix!r} is not allowed")
        if any(part in {"__pycache__", ".git", ".venv", "node_modules"} for part in path.parts):
            problems.append(f"{rel}: cache or dependency directory is not allowed")
        try:
            raw = path.read_bytes()
            if raw.startswith(b"\xef\xbb\xbf"):
                problems.append(f"{rel}: UTF-8 BOM is not allowed")
            if b"\r" in raw:
                problems.append(f"{rel}: CR/CRLF line endings are not allowed")
            text = raw.decode("utf-8")
            forbidden_workspace = "/bohr-" + "workspace/"
            forbidden_checkout = "bohrium/diagram-" + "engine"
            if forbidden_workspace in text or forbidden_checkout in text:
                problems.append(f"{rel}: development absolute path/reference breaks independent packaging")
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    problems.append(f"{rel}: potential credential matched {pattern.pattern}")
        except UnicodeDecodeError:
            problems.append(f"{rel}: not valid UTF-8 text")
        mode = 0o755 if path.suffix.lower() in (".py", ".sh") else 0o644
        manifest.append({"path": rel, "bytes": size, "sha256": sha256(path), "zip_mode": f"{mode:04o}"})
    if total > MAX_TOTAL:
        problems.append(f"total {total} bytes exceeds {MAX_TOTAL}")
    # Validate synthetic source integrity without executing any scientific extraction.
    try:
        case = json.loads((root / "examples/synthetic_case.json").read_text(encoding="utf-8"))
        graph = json.loads((root / "examples/synthetic_graph.json").read_text(encoding="utf-8"))
        config = json.loads((root / "scripts/domain.json").read_text(encoding="utf-8"))
        if case.get("synthetic") is not True or not str(case.get("case_id", "")).startswith("SYNTHETIC-"):
            problems.append("synthetic case is not explicitly labelled")
        if graph.get("domain") != config.get("domain"):
            problems.append("synthetic graph domain does not match scripts/domain.json")
        for source in graph.get("sources", []):
            source_path = root / "examples" / source["path"]
            if not source_path.is_file():
                problems.append(f"synthetic source missing: {source['path']}")
            elif source.get("sha256") != sha256(source_path):
                problems.append(f"synthetic source hash mismatch: {source['path']}")
    except Exception as exc:
        problems.append(f"synthetic JSON validation failed: {type(exc).__name__}: {exc}")
    return problems, manifest


def build_zip(root: Path, destination: Path, manifest: list[dict[str, object]]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for item in manifest:
            path = root / str(item["path"])
            info = zipfile.ZipInfo(f"{root.name}/{item['path']}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | int(str(item["zip_mode"]), 8)) << 16
            archive.writestr(info, path.read_bytes())
    with zipfile.ZipFile(destination) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"ZIP CRC failure: {bad}")


def smoke(root: Path) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="skill-independent-smoke-") as temporary:
        temp = Path(temporary)
        out = temp / "unrelated-output"
        work = temp / "unrelated-cwd"
        work.mkdir()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("DIAGRAM_DISABLE_EXPORT", None)
        env.pop("DIAGRAM_DISABLE_FONTS", None)
        env.pop("DIAGRAM_DISABLE_PDFFONTS", None)
        command = [sys.executable, str(root / "scripts/run_case.py"), "--case", str(root / "examples/synthetic_case.json"),
                   "--task", str(root / "examples/synthetic_task.md"), "--spec", str(root / "examples/synthetic_graph.json"),
                   "--out", str(out)]
        process = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True, timeout=150)
        detail = {"returncode": process.returncode, "stdout": process.stdout[-1600:], "stderr": process.stderr[-1600:]}
        if process.returncode != 0:
            return {"result": "fail", **detail}
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        config = json.loads((root / "scripts/domain.json").read_text(encoding="utf-8"))
        base = config.get("artifact_base", "figure")
        svg, pdf, png = (out / f"{base}.svg"), (out / f"{base}.pdf"), (out / f"{base}.png")
        real = (result.get("case_status") == "complete" and svg.is_file() and pdf.read_bytes()[:5] == b"%PDF-" and
                png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and len(png.read_bytes()) > 500)
        return {"result": "pass" if real else "fail", "case_status": result.get("case_status"),
                "real_svg_pdf_png": real, **detail}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, help="Skill root; defaults to this script's parent package")
    parser.add_argument("--smoke", action="store_true", help="run real synthetic SVG/PDF/PNG from an unrelated cwd")
    parser.add_argument("--zip-out", type=Path, help="write deterministic ZIP outside the package")
    parser.add_argument("--require-github", action="store_true", help="require and validate the submission-root GitHub URL")
    args = parser.parse_args()
    root = (args.root or Path(__file__).resolve().parents[1]).resolve()
    problems, manifest = validate(root, args.require_github)
    smoke_report = smoke(root) if args.smoke and not problems else None
    if smoke_report and smoke_report["result"] != "pass":
        problems.append("isolated synthetic smoke failed")
    report = {"root": str(root), "files": len(manifest), "bytes": sum(int(item["bytes"]) for item in manifest),
              "limits": {"files": MAX_FILES, "single_file_bytes": MAX_FILE, "total_bytes": MAX_TOTAL},
              "problems": problems, "smoke": smoke_report, "manifest": manifest}
    print(json.dumps({key: value for key, value in report.items() if key != "manifest"}, ensure_ascii=False, indent=2))
    if problems:
        return 1
    if args.zip_out:
        destination = args.zip_out.resolve()
        if root == destination or root in destination.parents:
            print("ZIP destination must be outside package", file=sys.stderr)
            return 1
        build_zip(root, destination, manifest)
        print(json.dumps({"zip": str(destination), "bytes": destination.stat().st_size, "sha256": sha256(destination), "crc": "pass"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
