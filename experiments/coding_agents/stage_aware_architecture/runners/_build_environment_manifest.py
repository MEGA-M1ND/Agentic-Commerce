"""Track 2 Phase 2B, Tasks 2/7/8 — build, gate, and freeze the per-task
environment manifest.

Reads:
  - tasks/environment_discovery_evidence.json (Task 1's raw evidence)
  - runners/toolchain.py (the machine-consumed projection of that evidence)
  - results/gold_roundtrip.json (Task 6's real, zero-LLM-call qualification run)

Writes (ONLY if every one of the 12 tasks reached READY -- Task 7's strict
gate):
  - tasks/environment_manifest.json
  - tasks/environment_manifest.md
and prints their SHA256.

If one or more tasks are NOT READY, this script prints the blocker(s) and
exits nonzero WITHOUT writing anything -- per Task 7's explicit instruction
not to silently drop a task, substitute another, or freeze a partial result.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = TRACK_ROOT / "tasks"
RESULTS_DIR = TRACK_ROOT / "results"
ROUNDTRIP_PATH = RESULTS_DIR / "gold_roundtrip.json"
EVIDENCE_PATH = TASKS_DIR / "environment_discovery_evidence.json"
MANIFEST_JSON_PATH = TASKS_DIR / "environment_manifest.json"
MANIFEST_MD_PATH = TASKS_DIR / "environment_manifest.md"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.runners import toolchain  # noqa: E402

REQUIRED_STATUSES = {"READY", "ENVIRONMENT_FAILURE", "INVALID_BASELINE", "INVALID_GOLD_ROUNDTRIP"}

# Minimum schema per the Phase 2B brief, Task 2.
MANIFEST_FIELDS = [
    "task_id", "repository", "commit", "language", "runtime", "build_tool",
    "dependency_install_command", "baseline_test_command", "post_patch_test_command",
    "regression_test_command", "compatibility_shims", "environment_variables", "evidence",
]


def _python_manifest_entry(task_id: str, task_full: dict, evidence: dict) -> dict:
    ev = evidence["python_tasks"][task_id]
    interp = toolchain.python_interpreter(task_id)
    shims = []
    major, minor = (int(x) for x in ev["selected_python_version"].split("."))
    if (major, minor) >= (3, 12):
        shims.append({
            "name": "setuptools_upgrade_for_distutils_removal",
            "classification": "REQUIRED_BY_HOST_COMPATIBILITY",
            "reason": "distutils was removed from the Python 3.12+ stdlib; a current setuptools provides a "
                      "compatible shim for legacy 'import distutils' call sites.",
        })
    if task_id == "py-flask-4045":
        shims.append({
            "name": "flask_historical_dependency_pins",
            "classification": "REQUIRED_BY_HOST_COMPATIBILITY",
            "reason": "setup.py's Werkzeug/Jinja2/etc. lower bounds are unpinned; without a pip constraints "
                      "file, install resolves to today's PyPI latest, which is incompatible with this "
                      "Flask-2.0.0-era commit. Pins reconstructed from CHANGES.rst + PyPI release dates, "
                      "restore install compatibility only, do not alter Flask's own behavior under test.",
            "pins": toolchain.FLASK_DEPENDENCY_PINS,
        })
    return {
        "task_id": task_id,
        "repository": task_full["repository"],
        "commit": task_full["base_commit"],
        "language": "python",
        "runtime": {"implementation": "cpython", "version": ev["selected_python_version"]},
        "build_tool": {"name": ev["build_tool"], "version": None, "source": "other"},
        "dependency_install_command": "pip install -e .[dev|test|tests] (fallback chain) -> pip install -e . + requirements/tests file -> pip install pytest",
        "baseline_test_command": task_full["hidden"]["test_command"],
        "post_patch_test_command": task_full["hidden"]["test_command"],
        "regression_test_command": task_full["hidden"]["test_command"],
        "compatibility_shims": shims,
        "environment_variables": {},
        "evidence": ev["evidence"],
        "selection_rationale": ev.get("selection_rationale", ""),
        "_interpreter_path": str(interp),
    }


def _java_manifest_entry(task_id: str, task_full: dict, evidence: dict) -> dict:
    ev = evidence["java_tasks"][task_id]
    jdk_version = toolchain.JAVA_TASK_JDK[task_id]
    wrapper = toolchain.JAVA_TASK_WRAPPER[task_id]
    jdk_home = toolchain.jdk_home(task_id)
    # gradle/maven wrapper type names the build tool directly; the two
    # no-wrapper tasks (jackson-core, gson) both fall back to Maven (their
    # own pom.xml + no gradlew present -- see environment_discovery_evidence.json).
    build_tool_name = "gradle" if ev["wrapper"]["type"] == "gradle" else "maven"
    return {
        "task_id": task_id,
        "repository": task_full["repository"],
        "commit": task_full["base_commit"],
        "language": "java",
        "runtime": {"implementation": "temurin", "version": jdk_version},
        "build_tool": {
            "name": build_tool_name,
            "version": ev["wrapper"].get("distribution_url"),
            "source": ev["wrapper"]["source"] if wrapper != "none" else "other",
        },
        "dependency_install_command": (
            f"./{wrapper} --version" if wrapper == "gradlew" else
            (f"./mvnw -q -B dependency:resolve" if wrapper == "mvnw" else "mvn -q -B dependency:resolve (global fallback Maven)")
        ),
        "baseline_test_command": task_full["hidden"]["test_command"],
        "post_patch_test_command": task_full["hidden"]["test_command"],
        "regression_test_command": task_full["hidden"]["test_command"],
        "compatibility_shims": [],
        "environment_variables": {"JAVA_HOME": str(jdk_home).replace("\\", "/")},
        "evidence": ev["evidence"],
        "selection_rationale": ev.get("selection_rationale", ev.get("selection_caveat", "")),
        "_jdk_home": str(jdk_home),
    }


def build_manifest() -> dict:
    if not ROUNDTRIP_PATH.exists():
        raise SystemExit(f"BLOCKER: {ROUNDTRIP_PATH} does not exist -- run _run_gold_roundtrip.py first.")

    full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
    evidence = json.loads(EVIDENCE_PATH.read_text())
    roundtrip = json.loads(ROUNDTRIP_PATH.read_text())
    records_by_id = {r["task_id"]: r for r in roundtrip["records"]}

    task_ids = sorted(full)
    if len(task_ids) != 12:
        raise SystemExit(f"BLOCKER: expected 12 frozen tasks, found {len(task_ids)}")

    missing = [t for t in task_ids if t not in records_by_id]
    if missing:
        raise SystemExit(f"BLOCKER: gold_roundtrip.json is missing results for: {missing}")

    non_ready = [t for t in task_ids if records_by_id[t]["qualification_status"] != "READY"]
    if non_ready:
        print("BLOCKER: not all 12 tasks are READY. Environment manifest will NOT be frozen.", file=sys.stderr)
        for t in non_ready:
            r = records_by_id[t]
            print(f"  {t}: {r['qualification_status']} -- {r.get('environment_failure_reason') or r.get('baseline_failure_reason')}", file=sys.stderr)
        raise SystemExit(1)

    entries = []
    for task_id in task_ids:
        task_full = full[task_id]
        if task_full["language"] == "python":
            entry = _python_manifest_entry(task_id, task_full, evidence)
        else:
            entry = _java_manifest_entry(task_id, task_full, evidence)
        entry["qualification_status"] = records_by_id[task_id]["qualification_status"]
        entry["gold_roundtrip_evidence"] = {
            "baseline_exit_code": records_by_id[task_id]["baseline_exit_code"],
            "post_gold_exit_code": records_by_id[task_id]["post_gold_exit_code"],
            "fail_to_pass_status": records_by_id[task_id]["fail_to_pass_status"],
            "pass_to_pass_status": records_by_id[task_id]["pass_to_pass_status"],
        }
        entries.append(entry)

    manifest = {
        "benchmark_version": "track2-stage-aware-env-v1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(entries),
        "all_ready": True,
        "note": "After this freeze, environment changes require a new benchmark version (Phase 2B Task 8).",
        "tasks": entries,
    }
    return manifest


def render_markdown(manifest: dict) -> str:
    lines = [
        "# Track 2 — Frozen Environment Manifest",
        "",
        f"Frozen: {manifest['created_at']}  |  Benchmark version: `{manifest['benchmark_version']}`  |  {manifest['task_count']}/12 READY",
        "",
        "After this freeze, environment changes require a new benchmark version.",
        "",
        "| task_id | language | runtime | build tool | shims | status |",
        "|---|---|---|---|---|---|",
    ]
    for e in manifest["tasks"]:
        shims = ", ".join(s["name"] for s in e["compatibility_shims"]) or "-"
        bt = e["build_tool"]["name"] + (f" ({e['build_tool']['version']})" if e["build_tool"]["version"] else "")
        lines.append(
            f"| {e['task_id']} | {e['language']} | {e['runtime']['implementation']} {e['runtime']['version']} "
            f"| {bt} | {shims} | {e['qualification_status']} |"
        )
    lines.append("")
    for e in manifest["tasks"]:
        lines.append(f"## {e['task_id']}")
        lines.append("")
        lines.append(f"- repository: `{e['repository']}` @ `{e['commit']}`")
        lines.append(f"- runtime: {e['runtime']['implementation']} {e['runtime']['version']}")
        lines.append(f"- build tool: {e['build_tool']}")
        lines.append(f"- selection rationale: {e['selection_rationale']}")
        if e["compatibility_shims"]:
            lines.append("- compatibility shims:")
            for s in e["compatibility_shims"]:
                lines.append(f"  - **{s['name']}** ({s['classification']}): {s['reason']}")
        lines.append("- evidence:")
        for ev in e["evidence"]:
            lines.append(f"  - {ev}")
        lines.append(f"- gold round-trip: {e['gold_roundtrip_evidence']}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    manifest = build_manifest()
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    manifest["manifest_sha256"] = sha256

    MANIFEST_JSON_PATH.write_text(json.dumps(manifest, indent=2))
    MANIFEST_MD_PATH.write_text(render_markdown(manifest))
    print(f"Wrote {MANIFEST_JSON_PATH}")
    print(f"Wrote {MANIFEST_MD_PATH}")
    print(f"manifest_sha256: {sha256}")
    print(f"{manifest['task_count']}/12 READY -- environment FROZEN.")


if __name__ == "__main__":
    main()
