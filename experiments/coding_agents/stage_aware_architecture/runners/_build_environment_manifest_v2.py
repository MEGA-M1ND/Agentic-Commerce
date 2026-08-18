"""Track 2 Phase 2C, Task 5/7/8 -- freeze the Benchmark V2 environment manifest.

Same strict gate as V1's _build_environment_manifest.py: only writes
tasks/environment_manifest_v2.json/.md if all 12 V2 tasks reached READY in
results/gold_roundtrip_v2.json. V1's environment_manifest.json/.md are never
touched.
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
ROUNDTRIP_PATH = RESULTS_DIR / "gold_roundtrip_v2.json"
EVIDENCE_PATH = TASKS_DIR / "environment_discovery_evidence.json"
EVIDENCE_V2_ADDITIONS_PATH = TASKS_DIR / "environment_discovery_evidence_v2_additions.json"
MANIFEST_JSON_PATH = TASKS_DIR / "environment_manifest_v2.json"
MANIFEST_MD_PATH = TASKS_DIR / "environment_manifest_v2.md"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.runners import toolchain  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners._build_environment_manifest import (  # noqa: E402
    _python_manifest_entry,
    render_markdown,
)

REMOVED_TASK_IDS = {"java-jackson-databind-3666", "java-jib-4144"}

SANDBOX_FIXES_APPLIED_GLOBALLY = [
    "core.autocrlf=false forced on every task workspace at git init (Git for Windows' "
    "system-level default is core.autocrlf=true, which silently converts LF->CRLF on "
    "checkout -- gold/test patches are frozen as LF, as stored in the upstream repo blob, "
    "so an autocrlf-converted checkout could make `git apply` fail on context-matching).",
    "Patch files (test_patch, agent/gold patch) now written with newline='\\n' explicitly -- "
    "pathlib.Path.write_text()'s default newline=None does universal-newline translation, "
    "which also silently converted embedded \\n to \\r\\n on Windows, corrupting an "
    "otherwise-valid LF patch on write regardless of the autocrlf fix above.",
    "Both fixes are structural/host-level corrections applied uniformly to every task's "
    "sandbox lifecycle, not per-task shims -- discovered while qualifying java-dubbo-11781 "
    "(Phase 2C) but verified (via re-running the full 12-task round-trip) not to change the "
    "outcome for any of the 10 already-READY V1 tasks.",
]


def _java_manifest_entry_v2(task_id: str, task_full: dict, evidence: dict) -> dict:
    ev = evidence["java_tasks"][task_id]
    jdk_version = toolchain.JAVA_TASK_JDK[task_id]
    wrapper = toolchain.JAVA_TASK_WRAPPER[task_id]
    jdk_home = toolchain.jdk_home(task_id)
    build_tool_name = "gradle" if ev["wrapper"]["type"] == "gradle" else "maven"

    dependency_install_command = (
        f"./{wrapper} --version" if wrapper == "gradlew" else
        (f"./mvnw -q -B dependency:resolve" if wrapper == "mvnw" else "mvn -q -B dependency:resolve (global fallback Maven)")
    )
    reactor_scope = toolchain.JAVA_TASK_MAVEN_REACTOR_SCOPE.get(task_id)
    if reactor_scope:
        dependency_install_command = (
            "./mvnw -q -B install -DskipTests -Dmaven.test.skip.exec=true -Dcheckstyle.skip=true "
            "-Dcheckstyle_unix.skip=true -Drat.skip=true -Dmaven.javadoc.skip=true "
            + " ".join(reactor_scope)
            + " (reactor-scoped install, not a blanket dependency:resolve -- see "
            "toolchain.JAVA_TASK_MAVEN_REACTOR_SCOPE's docstring: dubbo-container-api "
            "depends on the sibling reactor module dubbo-common, which dependency:resolve "
            "cannot see since it hasn't been installed to the local repo yet)"
        )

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
        "dependency_install_command": dependency_install_command,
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
        raise SystemExit(f"BLOCKER: {ROUNDTRIP_PATH} does not exist -- run _run_gold_roundtrip_v2.py first.")

    full = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
    evidence_v1 = json.loads(EVIDENCE_PATH.read_text())
    evidence_v2_additions = json.loads(EVIDENCE_V2_ADDITIONS_PATH.read_text())
    evidence = {
        "python_tasks": evidence_v1["python_tasks"],
        "java_tasks": {**evidence_v1["java_tasks"], **evidence_v2_additions["java_tasks"]},
    }
    roundtrip = json.loads(ROUNDTRIP_PATH.read_text())
    records_by_id = {r["task_id"]: r for r in roundtrip["records"]}

    task_ids = sorted(full)
    if len(task_ids) != 12:
        raise SystemExit(f"BLOCKER: expected 12 V2 tasks, found {len(task_ids)}")

    missing = [t for t in task_ids if t not in records_by_id]
    if missing:
        raise SystemExit(f"BLOCKER: gold_roundtrip_v2.json is missing results for: {missing}")

    non_ready = [t for t in task_ids if records_by_id[t]["qualification_status"] != "READY"]
    if non_ready:
        print("BLOCKER: not all 12 V2 tasks are READY. Environment manifest V2 will NOT be frozen.", file=sys.stderr)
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
            entry = _java_manifest_entry_v2(task_id, task_full, evidence)
        entry["qualification_status"] = records_by_id[task_id]["qualification_status"]
        entry["gold_roundtrip_evidence"] = {
            "baseline_exit_code": records_by_id[task_id]["baseline_exit_code"],
            "post_gold_exit_code": records_by_id[task_id]["post_gold_exit_code"],
            "fail_to_pass_status": records_by_id[task_id]["fail_to_pass_status"],
            "pass_to_pass_status": records_by_id[task_id]["pass_to_pass_status"],
        }
        entries.append(entry)

    manifest = {
        "benchmark_version": "track2-stage-aware-env-v2",
        "supersedes": "tasks/environment_manifest.json (V1) -- V1 preserved unmodified",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(entries),
        "all_ready": True,
        "replaced_tasks": {
            "removed": sorted(REMOVED_TASK_IDS),
            "added": ["java-dubbo-11781", "java-logstash-14058"],
        },
        "sandbox_fixes_applied_globally": SANDBOX_FIXES_APPLIED_GLOBALLY,
        "note": "After this freeze, environment changes require a new benchmark version (V3).",
        "tasks": entries,
    }
    return manifest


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
    print(f"{manifest['task_count']}/12 READY -- V2 environment FROZEN.")


if __name__ == "__main__":
    main()
