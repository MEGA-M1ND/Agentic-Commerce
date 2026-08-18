"""Track 2 Phase 2/2B — real SandboxRunner implementation.

Implements the `SandboxRunner` protocol declared in
evaluators/test_executor.py, with the full 14-step lifecycle from the Phase 2
brief. Every call gets a brand-new temporary workspace directory (via
`tempfile.mkdtemp`) — no two calls ever share a working directory, and
nothing is written outside that directory, so no filesystem or git state can
leak between arms, tasks, or repetitions.

PHASE 2B UPGRADE (environment qualification): dependency establishment now
selects a PER-TASK Python interpreter or JDK (see runners/toolchain.py),
prefers a task's own repository-provided Maven/Gradle wrapper over any
globally-installed build tool, injects py-flask-4045's reconstructed
historical dependency pins, and applies the setuptools/distutils
compatibility shim ONLY when the selected interpreter actually needs it
(Python >= 3.12) rather than unconditionally. See
tasks/environment_discovery_evidence.json and
docs/environment-qualification.md for the evidence behind every choice made
here.
"""
from __future__ import annotations

import glob
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from experiments.coding_agents.stage_aware_architecture.evaluators.plan_coverage import files_touched_by_patch
from experiments.coding_agents.stage_aware_architecture.runners import toolchain
from experiments.coding_agents.stage_aware_architecture.schema import Task

DEFAULT_COMMAND_TIMEOUT_SECONDS = 900

# Phase 2G, Task 1 -- frozen retry policy for network-sensitive git fetch
# calls ONLY (never git apply/checkout/rev-parse, which are local and never
# retried). Small and deterministic, mirroring agents/llm_client.py's
# RETRY_BACKOFF_SECONDS discipline for LLM calls: a bounded number of
# attempts, fixed backoff, never infinite, never used to paper over a
# genuine (non-transient) failure.
GIT_NETWORK_RETRY_MAX_ATTEMPTS = 3
GIT_NETWORK_RETRY_BACKOFF_SECONDS = (2, 4)  # wait before attempt 2, wait before attempt 3

# Substrings (lowercased) that classify a git command's stderr as a
# TRANSIENT NETWORK failure -- the only category ever retried. Deliberately
# narrow and evidence-based (real curl/git error text), not a catch-all:
# anything not matching here (unknown commit / bad ref, repository-state
# mismatch, invalid patch, or any non-network error) is classified
# non_transient and fails on the FIRST attempt, never retried.
_TRANSIENT_NETWORK_ERROR_SUBSTRINGS = (
    "could not resolve host",
    "temporary failure in name resolution",
    "could not resolve proxy",
    "connection reset",
    "connection timed out",
    "could not connect to server",
    "failed to connect",
    "recv failure",
    "send failure",
    "empty reply from server",
    "the remote end hung up unexpectedly",
    "network is unreachable",
    "operation timed out",
    "ssl_connect_cert",
    "gnutls_handshake",
    "early eof",
)


def _classify_git_error(stderr: str) -> str:
    """The ONE place a git command's failure is classified as retryable or
    not. Returns 'transient_network' (retry) or 'non_transient' (fail
    immediately, first attempt only) -- never anything else, so a caller
    can branch on exactly two outcomes."""
    lowered = (stderr or "").lower()
    if any(pat in lowered for pat in _TRANSIENT_NETWORK_ERROR_SUBSTRINGS):
        return "transient_network"
    return "non_transient"


@dataclass
class CommandResult:
    command: str
    cwd: str
    exit_code: Optional[int]
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool = False


@dataclass
class StructuredTestSummary:
    """Task 9 — structured test-outcome counts, ADDITIONAL to (never a
    replacement for) the authoritative exit code. `parser_quality` is always
    populated so a parsing failure is visible rather than silently treated
    as a pass."""

    parser_quality: str  # "structured" | "exit_code_fallback" | "not_attempted"
    tests_collected: Optional[int] = None
    tests_passed: Optional[int] = None
    tests_failed: Optional[int] = None
    tests_skipped: Optional[int] = None
    note: str = ""


@dataclass
class SandboxResult:
    task_id: str
    workspace_path: str
    steps_completed: list[str] = field(default_factory=list)
    lifecycle_status: str = "ok"  # "ok" | "environment_failure" | "error"
    environment_failure_reason: Optional[str] = None
    initial_commit: Optional[str] = None
    head_verified: Optional[bool] = None
    runtime_version_used: Optional[str] = None
    build_tool_used: Optional[str] = None
    compatibility_shims_applied: list[str] = field(default_factory=list)
    dependency_establishment: Optional[CommandResult] = None
    baseline_validation: Optional[CommandResult] = None
    baseline_reproducible: Optional[bool] = None
    baseline_structured_summary: Optional[StructuredTestSummary] = None
    patch_applied: Optional[bool] = None
    patch_apply_error: Optional[str] = None
    patch_sha256: Optional[str] = None
    test_patch_applied: Optional[bool] = None
    test_patch_apply_error: Optional[str] = None
    changed_files: list[str] = field(default_factory=list)
    final_git_diff: str = ""
    fail_to_pass_results: dict[str, bool] = field(default_factory=dict)
    pass_to_pass_results: dict[str, bool] = field(default_factory=dict)
    post_patch_structured_summary: Optional[StructuredTestSummary] = None
    target_test_run: Optional[CommandResult] = None
    regression_test_run: Optional[CommandResult] = None
    total_duration_ms: float = 0.0
    command_log: list[CommandResult] = field(default_factory=list)
    # Phase 2G, Task 1 -- every attempt (success or failure) of this
    # lifecycle's network-sensitive git fetch, in order: {attempt, stderr,
    # latency_ms, classification}. Empty if the fetch succeeded on the
    # first try (the common case), never omitted otherwise.
    network_retry_log: list[dict] = field(default_factory=list)


@dataclass
class BenchmarkCompatibleResult:
    """Phase 2H, Task 2 -- the PRIMARY corrected evaluator: fresh base_commit
    -> apply the agent's system-generated patch -> verify it applied ->
    apply the evaluator-only hidden test_patch -> run tests. Three
    INDEPENDENT status fields (agent_patch_apply_status/
    test_patch_apply_status/test_execution_status) so a test_patch collision
    discovered AFTER the agent patch already applied successfully can never
    retroactively relabel the agent patch as invalid -- see
    failure_classification, which is TEST_PATCH_COLLISION (not
    AGENT_PATCH_INVALID) in exactly that case.

    Deliberately does NOT run a pre-fix baseline validation step (unlike
    run_full_lifecycle) -- that concern was already settled at environment-
    qualification time (Phase 2B/2C); re-deriving it on every evaluation run
    is out of scope for what Task 2 asked for.
    """

    task_id: str
    workspace_path: str
    lifecycle_status: str = "ok"  # "ok" | "environment_failure" | "error"
    environment_failure_reason: Optional[str] = None
    initial_commit: Optional[str] = None
    head_verified: Optional[bool] = None
    runtime_version_used: Optional[str] = None
    build_tool_used: Optional[str] = None
    compatibility_shims_applied: list[str] = field(default_factory=list)
    agent_patch_apply_status: str = "not_attempted"  # not_attempted | applied | failed
    agent_patch_apply_error: Optional[str] = None
    agent_patch_sha256: Optional[str] = None
    agent_changed_files: list[str] = field(default_factory=list)
    test_patch_apply_status: str = "not_attempted"  # not_attempted | applied | failed
    test_patch_apply_error: Optional[str] = None
    test_execution_status: str = "not_attempted"  # not_attempted | executed | skipped_agent_patch_failed | skipped_test_patch_failed
    fail_to_pass_results: dict[str, bool] = field(default_factory=dict)
    pass_to_pass_results: dict[str, bool] = field(default_factory=dict)
    resolved: Optional[bool] = None
    # None | AGENT_PATCH_INVALID | TEST_PATCH_COLLISION | ENVIRONMENT_FAILURE
    failure_classification: Optional[str] = None
    network_retry_log: list[dict] = field(default_factory=list)
    total_duration_ms: float = 0.0


@dataclass
class CollisionSafeResult:
    """Phase 2H, Task 3 -- the SECONDARY robustness evaluator. Never a
    replacement for BenchmarkCompatibleResult -- exists only to answer 'if
    we set aside what the agent did to evaluator-owned test files
    specifically, does its SOURCE change still pass the intended tests?'
    `restored_files` records EXACTLY which paths were reset to their
    pristine base_commit content -- always a subset of the hidden
    test_patch's own file list, NEVER any other file the agent touched."""

    task_id: str
    workspace_path: str
    lifecycle_status: str = "ok"
    environment_failure_reason: Optional[str] = None
    runtime_version_used: Optional[str] = None
    build_tool_used: Optional[str] = None
    compatibility_shims_applied: list[str] = field(default_factory=list)
    agent_patch_apply_status: str = "not_attempted"
    agent_patch_apply_error: Optional[str] = None
    restored_files: list[str] = field(default_factory=list)
    test_patch_apply_status: str = "not_attempted"
    test_patch_apply_error: Optional[str] = None
    test_execution_status: str = "not_attempted"
    fail_to_pass_results: dict[str, bool] = field(default_factory=dict)
    pass_to_pass_results: dict[str, bool] = field(default_factory=dict)
    resolved: Optional[bool] = None
    failure_classification: Optional[str] = None
    total_duration_ms: float = 0.0


def _run(cmd: list[str], cwd: Path, timeout: int = DEFAULT_COMMAND_TIMEOUT_SECONDS, env: Optional[dict] = None) -> CommandResult:
    t0 = time.perf_counter()
    full_env = None
    if env:
        full_env = dict(os.environ)
        full_env.update(env)
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=full_env,
        )
        return CommandResult(
            command=" ".join(cmd), cwd=str(cwd), exit_code=proc.returncode,
            stdout=proc.stdout[-20000:], stderr=proc.stderr[-20000:],
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            command=" ".join(cmd), cwd=str(cwd), exit_code=None,
            stdout=(exc.stdout or ""), stderr=(exc.stderr or ""),
            duration_ms=round((time.perf_counter() - t0) * 1000, 2), timed_out=True,
        )
    except FileNotFoundError as exc:
        return CommandResult(
            command=" ".join(cmd), cwd=str(cwd), exit_code=None,
            stdout="", stderr=f"{type(exc).__name__}: {exc}",
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
        )


def _which(executable: str) -> bool:
    return shutil.which(executable) is not None


# subprocess.run(['bash', ...]) fails on Windows with a garbled
# "file not found" error even when 'bash' resolves fine via shutil.which --
# Windows CreateProcess does not perform the same PATH/extension lookup
# subprocess's own which-emulation does. Resolve the absolute path ONCE and
# always invoke that, exactly the same lesson Phase 2 already learned for
# 'python'/'pip' (never trust a bare PATH-resolved name on this platform).
_BASH_EXE = shutil.which("bash") or "bash"


def _java_home_env(jdk_home: Path) -> dict:
    """Forward-slash form -- both the POSIX gradlew/mvnw wrapper shell scripts
    (executed here via git-bash) and native Windows tools tolerate
    forward-slash paths, whereas the reverse (backslash paths fed to a POSIX
    shell script's string concatenation, e.g. "$JAVA_HOME/bin/java") is not
    reliably portable."""
    posix_home = str(jdk_home).replace("\\", "/")
    return {"JAVA_HOME": posix_home}


class RealSandboxRunner:
    """Implements the SandboxRunner protocol (`__call__(task, patch) ->
    dict[str, bool]`) while recording the full 14-step lifecycle via
    `run_full_lifecycle`, which `__call__` delegates to and then narrows down
    to just the test-result dict `execute_tests` needs."""

    def __init__(self, workspace_root: Optional[Path] = None, keep_workspace_on_error: bool = False):
        self.workspace_root = workspace_root
        self.keep_workspace_on_error = keep_workspace_on_error
        # Phase 2G, Task 1 -- reset and repopulated by _run_git_fetch_with_retry
        # on every call; reflects only the MOST RECENT network fetch this
        # instance performed (each of materialize_coder_workspace/
        # validate_baseline/run_full_lifecycle does exactly one).
        self.network_retry_log: list[dict] = []

    def __call__(self, task: Task, patch: str) -> dict[str, bool]:
        result = self.run_full_lifecycle(task, patch)
        return {**result.fail_to_pass_results, **result.pass_to_pass_results}

    # ------------------------------------------------------------ Phase 2G Task 1 -- git network retry
    def _run_git_fetch_with_retry(self, cmd: list[str], cwd: Path, timeout: int) -> CommandResult:
        """The ONE place any network-sensitive git fetch in this class runs
        -- used by materialize_coder_workspace, validate_baseline, and
        run_full_lifecycle (apply_check_against_fresh_checkout gets this
        transitively, since it calls materialize_coder_workspace). Retries
        ONLY on _classify_git_error == 'transient_network'; any other
        failure (unknown commit, repository-state mismatch, or anything
        else) returns immediately after its first and only attempt. Every
        attempt is appended to self.network_retry_log with its attempt
        number, stderr, latency, and classification -- 'success' on a
        clean attempt, so the log is a complete record even when nothing
        ever needed retrying."""
        self.network_retry_log = []
        result = None
        for attempt in range(1, GIT_NETWORK_RETRY_MAX_ATTEMPTS + 1):
            result = _run(cmd, cwd, timeout=timeout)
            classification = "success" if result.exit_code == 0 else _classify_git_error(result.stderr)
            self.network_retry_log.append({
                "attempt": attempt,
                "stderr": result.stderr.strip()[:1000],
                "latency_ms": result.duration_ms,
                "classification": classification,
            })
            if result.exit_code == 0:
                return result
            if classification != "transient_network":
                return result
            if attempt < GIT_NETWORK_RETRY_MAX_ATTEMPTS:
                time.sleep(GIT_NETWORK_RETRY_BACKOFF_SECONDS[attempt - 1])
        return result

    # ------------------------------------------------------------ Phase 2E Task 1/2, renamed+extended Phase 2F Task 1 -- writable coder workspace
    def materialize_coder_workspace(self, task_visible) -> tuple[Optional[Path], Optional[str]]:
        """A plain checkout of `task_visible.base_commit` -- NO dependency
        establishment, NO test_patch, NO gold/agent patch, NO hidden
        requirements, NO evaluator labels ever written into it. This is the
        writable CODER WORKSPACE (Phase 2F, Task 1): exactly the clean
        base_commit repository state a real developer would see, distinct
        from the evaluator's own fresh sandbox (run_full_lifecycle's
        workspace, which DOES receive test_patch and, at evaluation time,
        the final patch) and never containing anything the evaluator sandbox
        does.

        Renamed from Phase 2E's materialize_readonly() -- the mechanism is
        byte-for-byte identical (same checkout, same guarantees); only the
        name changed, because Phase 2F's edit tools (repo_tools.py's
        replace_in_file/create_file) now deliberately mutate this workspace,
        so "readonly" stopped being an accurate name for what it is used for.
        list_tree/read_file/search_code remain non-mutating; nothing about
        this method's own checkout logic changed.

        Deliberately typed to accept a TaskVisible (task_id/repository/
        base_commit only), not a full Task -- callers that only ever hold a
        TaskVisible (arms.py) cannot accidentally pass hidden data through
        here even by mistake, because there's nothing hidden to pass; this
        mirrors every prompt-construction function's TaskVisible-only
        signature elsewhere in this track.

        Caller owns the returned path and MUST call destroy_coder_workspace()
        when done -- this workspace persists across an entire agentic
        tool-use loop (many tool calls, potentially both coder_v1 AND
        coder_revision for C/E -- see Phase 2F Task 4), unlike every other
        method here which owns its workspace for one call only. Returns
        (workspace_path, error_message); on failure workspace_path is None
        and error_message explains why.
        """
        workspace = Path(tempfile.mkdtemp(prefix=f"t2coder_{task_visible.task_id}_", dir=self.workspace_root))
        repo_url = f"https://github.com/{task_visible.repository}.git"
        _run(["git", "init", "-q"], workspace)
        _run(["git", "config", "core.autocrlf", "false"], workspace)
        _run(["git", "remote", "add", "origin", repo_url], workspace)
        fetch_res = self._run_git_fetch_with_retry(["git", "fetch", "--depth", "1", "origin", task_visible.base_commit], workspace, timeout=180)
        if fetch_res.exit_code != 0:
            shutil.rmtree(workspace, ignore_errors=True)
            return None, f"git fetch failed: {fetch_res.stderr.strip()[:500]}"
        checkout_res = _run(["git", "checkout", "-q", "FETCH_HEAD"], workspace)
        if checkout_res.exit_code != 0:
            shutil.rmtree(workspace, ignore_errors=True)
            return None, f"git checkout failed: {checkout_res.stderr.strip()[:500]}"
        head_res = _run(["git", "rev-parse", "HEAD"], workspace)
        if head_res.stdout.strip() != task_visible.base_commit:
            shutil.rmtree(workspace, ignore_errors=True)
            return None, f"HEAD mismatch: expected {task_visible.base_commit}, got {head_res.stdout.strip()}"
        return workspace, None

    def destroy_coder_workspace(self, workspace: Path) -> None:
        if workspace is not None and workspace.exists():
            shutil.rmtree(workspace, ignore_errors=True)

    # ------------------------------------------------------------ Phase 2F Task 3 -- deterministic system-generated diff
    def capture_system_diff(self, workspace: Path, base_commit: str):
        """Phase 2F, Task 3 -- computes the AUTHORITATIVE patch from the
        coder workspace's real, uncommitted working-tree edits via `git diff`
        against HEAD (still the original base_commit checkout -- edit tools
        never commit). Never reads or trusts any model-authored patch text.
        Returns a schema.SystemGeneratedDiff. An empty/no-op edit session
        yields diff="" (changed_files=[]), which callers treat as "no patch
        produced" exactly like an empty model-authored patch would have been
        treated before this phase.

        `git add -A -N .` (intent-to-add, never actually stages content)
        runs first so a brand-new file created via repo_tools.create_file
        shows up in the plain `git diff` below as a full addition -- by
        default `git diff` only shows changes to already-tracked files, so
        without this a create_file edit would be silently invisible to the
        very diff meant to capture it."""
        from experiments.coding_agents.stage_aware_architecture.schema import SystemGeneratedDiff

        _run(["git", "add", "-A", "-N", "."], workspace)
        diff_res = _run(["git", "diff"], workspace)
        files_res = _run(["git", "diff", "--name-only"], workspace)
        diff_text = diff_res.stdout
        changed_files = [f for f in files_res.stdout.splitlines() if f.strip()]
        diff_sha256 = hashlib.sha256(diff_text.encode("utf-8")).hexdigest() if diff_text else ""
        return SystemGeneratedDiff(
            base_commit=base_commit, changed_files=changed_files, diff=diff_text, diff_sha256=diff_sha256,
        )

    # ------------------------------------------------------------ Phase 2F Task 5 -- patch validity invariant
    def apply_check_against_fresh_checkout(self, task_visible, diff_text: str) -> tuple[bool, Optional[str]]:
        """Phase 2F, Task 5 -- before ANY system-generated diff reaches the
        evaluator, apply-check it (`git apply --check`, never actually
        applied here) against a BRAND NEW checkout of the same base_commit --
        deliberately not the same workspace the diff was generated from,
        so this is a genuine second, independent confirmation the diff is
        self-contained and well-formed, not a tautology. Returns
        (apply_check_ok, error_message). A non-empty diff that fails this
        check is a TRANSPORT/INFRASTRUCTURE defect (Task 5's explicit
        classification), never an agent-quality failure -- callers must not
        attempt to hand-repair a failing diff here."""
        if not diff_text or not diff_text.strip():
            return True, None
        workspace, err = self.materialize_coder_workspace(task_visible)
        if err is not None:
            return False, f"could not materialize fresh checkout for apply-check: {err}"
        try:
            diff_file = workspace / "_system_generated.diff"
            diff_file.write_text(diff_text, newline="\n")
            check_res = _run(["git", "apply", "--check", str(diff_file)], workspace)
            if check_res.exit_code != 0:
                return False, check_res.stderr.strip()[:1000]
            return True, None
        finally:
            self.destroy_coder_workspace(workspace)

    # ------------------------------------------------------------ Phase 2 Task 4 / Phase 2B Task 6
    def validate_baseline(self, task: Task) -> SandboxResult:
        """Steps 1-5 only, no patch/model involvement at all -- Task 4's
        'validate all 12 tasks without model calls'. Its own fresh workspace,
        destroyed at the end exactly like the full lifecycle."""
        t_start = time.perf_counter()
        result = SandboxResult(task_id=task.task_id, workspace_path="")
        workspace: Optional[Path] = None
        try:
            workspace = Path(tempfile.mkdtemp(prefix=f"t2baseline_{task.task_id}_", dir=self.workspace_root))
            result.workspace_path = str(workspace)
            result.steps_completed.append("create_workspace")

            repo_url = f"https://github.com/{task.repository}.git"
            result.command_log.append(_run(["git", "init", "-q"], workspace))
            # Git for Windows' system-level gitconfig defaults core.autocrlf=true,
            # which silently converts LF->CRLF on checkout. Gold/test patches are
            # frozen as LF (as stored in the upstream repo blob), so an
            # autocrlf-converted checkout can make `git apply` fail on
            # context-matching for any hunk near a converted line -- a real,
            # host-dependent reproducibility bug, not specific to one task. Force
            # it off per-workspace so checked-out bytes always match what the
            # patch was generated against, regardless of the host's global git
            # install defaults.
            result.command_log.append(_run(["git", "config", "core.autocrlf", "false"], workspace))
            result.command_log.append(_run(["git", "remote", "add", "origin", repo_url], workspace))
            fetch_res = self._run_git_fetch_with_retry(["git", "fetch", "--depth", "1", "origin", task.base_commit], workspace, timeout=180)
            result.command_log.append(fetch_res)
            result.network_retry_log = list(self.network_retry_log)
            if fetch_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git fetch failed: {fetch_res.stderr.strip()[:500]}"
                return result
            checkout_res = _run(["git", "checkout", "-q", "FETCH_HEAD"], workspace)
            result.command_log.append(checkout_res)
            if checkout_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git checkout failed: {checkout_res.stderr.strip()[:500]}"
                return result
            result.steps_completed.append("materialize_repository")

            head_res = _run(["git", "rev-parse", "HEAD"], workspace)
            result.command_log.append(head_res)
            actual_head = head_res.stdout.strip()
            result.initial_commit = actual_head
            result.head_verified = actual_head == task.base_commit
            result.steps_completed.append("verify_head")
            if not result.head_verified:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"HEAD mismatch: expected {task.base_commit}, got {actual_head}"
                return result

            dep_res = self._establish_dependencies(task, workspace, result)
            result.dependency_establishment = dep_res
            result.command_log.append(dep_res)
            result.steps_completed.append("establish_dependencies")
            if dep_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = (
                    f"dependency establishment failed ({task.language}): {dep_res.stderr.strip()[:800]}"
                )
                return result

            if task.hidden.test_patch.strip():
                test_patch_file = workspace / "_test_patch.diff"
                test_patch_file.write_text(task.hidden.test_patch, newline="\n")
                tp_check = _run(["git", "apply", "--check", str(test_patch_file)], workspace)
                result.command_log.append(tp_check)
                if tp_check.exit_code == 0:
                    tp_apply = _run(["git", "apply", str(test_patch_file)], workspace)
                    result.command_log.append(tp_apply)
                    result.test_patch_applied = tp_apply.exit_code == 0
                    if not result.test_patch_applied:
                        result.test_patch_apply_error = tp_apply.stderr.strip()[:1000]
                else:
                    result.test_patch_applied = False
                    result.test_patch_apply_error = tp_check.stderr.strip()[:1000]
            result.steps_completed.append("apply_test_patch")

            baseline_res = self._run_test_command(task, workspace)
            result.baseline_validation = baseline_res
            result.command_log.append(baseline_res)
            result.steps_completed.append("baseline_validation")
            if baseline_res.exit_code is None:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = (
                    f"baseline test command could not be executed: {baseline_res.stderr.strip()[:500]}"
                )
                return result
            baseline_f2p, summary = self._parse_test_results(task, workspace, baseline_res, task.hidden.fail_to_pass_tests)
            result.fail_to_pass_results = baseline_f2p
            result.baseline_structured_summary = summary
            result.baseline_reproducible = (
                any(not passed for passed in baseline_f2p.values()) if baseline_f2p else None
            )
            if not result.baseline_reproducible:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = (
                    "baseline did not reproduce the expected pre-fix failure "
                    f"(exit_code={baseline_res.exit_code}); either the environment doesn't match the "
                    "task's real conditions, or the test_command needs correction"
                )
            return result
        finally:
            result.total_duration_ms = round((time.perf_counter() - t_start) * 1000, 2)
            if workspace is not None and workspace.exists():
                shutil.rmtree(workspace, ignore_errors=True)
                result.steps_completed.append("destroy_workspace")

    # ------------------------------------------------------------ lifecycle
    def run_full_lifecycle(self, task: Task, patch: str) -> SandboxResult:
        t_start = time.perf_counter()
        result = SandboxResult(task_id=task.task_id, workspace_path="")
        workspace: Optional[Path] = None
        try:
            # 1. create fresh workspace
            workspace = Path(tempfile.mkdtemp(prefix=f"t2sandbox_{task.task_id}_", dir=self.workspace_root))
            result.workspace_path = str(workspace)
            result.steps_completed.append("create_workspace")

            # 2. materialize repository at exact frozen commit
            repo_url = f"https://github.com/{task.repository}.git"
            init_res = _run(["git", "init", "-q"], workspace)
            result.command_log.append(init_res)
            # See the matching comment in validate_baseline() -- forces off
            # Git for Windows' system-default core.autocrlf=true so checked-out
            # bytes always match what gold/test patches were generated against.
            result.command_log.append(_run(["git", "config", "core.autocrlf", "false"], workspace))
            remote_res = _run(["git", "remote", "add", "origin", repo_url], workspace)
            result.command_log.append(remote_res)
            fetch_res = self._run_git_fetch_with_retry(
                ["git", "fetch", "--depth", "1", "origin", task.base_commit], workspace, timeout=180
            )
            result.command_log.append(fetch_res)
            result.network_retry_log = list(self.network_retry_log)
            if fetch_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git fetch failed: {fetch_res.stderr.strip()[:500]}"
                return result
            checkout_res = _run(["git", "checkout", "-q", "FETCH_HEAD"], workspace)
            result.command_log.append(checkout_res)
            if checkout_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git checkout failed: {checkout_res.stderr.strip()[:500]}"
                return result
            result.steps_completed.append("materialize_repository")

            # 3. verify git HEAD against task manifest
            head_res = _run(["git", "rev-parse", "HEAD"], workspace)
            result.command_log.append(head_res)
            actual_head = head_res.stdout.strip()
            result.initial_commit = actual_head
            result.head_verified = actual_head == task.base_commit
            result.steps_completed.append("verify_head")
            if not result.head_verified:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = (
                    f"HEAD mismatch: expected {task.base_commit}, got {actual_head}"
                )
                return result

            # 4. establish frozen runtime/dependencies
            dep_res = self._establish_dependencies(task, workspace, result)
            result.dependency_establishment = dep_res
            result.command_log.append(dep_res)
            result.steps_completed.append("establish_dependencies")
            if dep_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = (
                    f"dependency establishment failed ({task.language}): {dep_res.stderr.strip()[:500]}"
                )
                return result

            # Apply the evaluator-only test_patch (reveals the hidden FAIL_TO_PASS
            # tests) BEFORE baseline validation -- NEVER shown to the acting agent,
            # applied by the sandbox itself, exactly matching SWE-bench's own harness
            # convention. Without this, fail_to_pass_tests don't exist in the
            # checkout at all yet (they're NEW tests test_patch adds), so a baseline
            # run couldn't distinguish "test genuinely fails" from "test not found".
            if task.hidden.test_patch.strip():
                test_patch_file = workspace / "_test_patch.diff"
                test_patch_file.write_text(task.hidden.test_patch, newline="\n")
                tp_check = _run(["git", "apply", "--check", str(test_patch_file)], workspace)
                result.command_log.append(tp_check)
                if tp_check.exit_code == 0:
                    tp_apply = _run(["git", "apply", str(test_patch_file)], workspace)
                    result.command_log.append(tp_apply)
                    result.test_patch_applied = tp_apply.exit_code == 0
                    if not result.test_patch_applied:
                        result.test_patch_apply_error = tp_apply.stderr.strip()[:1000]
                else:
                    result.test_patch_applied = False
                    result.test_patch_apply_error = tp_check.stderr.strip()[:1000]
                if result.test_patch_applied:
                    # Commit the evaluator-only test_patch so it becomes part of HEAD --
                    # this makes the LATER `git diff`/changed-files capture (step 12)
                    # reflect ONLY the agent's own contribution, not evaluator setup.
                    result.command_log.append(_run(["git", "add", "-A"], workspace))
                    result.command_log.append(
                        _run(
                            ["git", "-c", "user.email=t2-sandbox@local", "-c", "user.name=t2-sandbox",
                             "commit", "-q", "-m", "apply evaluator test_patch (hidden tests)"],
                            workspace,
                        )
                    )
            result.steps_completed.append("apply_test_patch")

            # 5. run benchmark baseline validation (pre-fix state, hidden tests visible)
            baseline_res = self._run_test_command(task, workspace)
            result.baseline_validation = baseline_res
            result.command_log.append(baseline_res)
            result.steps_completed.append("baseline_validation")
            # A reproducible pre-fix baseline means at least one FAIL_TO_PASS test
            # genuinely fails before the agent's patch is applied -- confirming the
            # task actually reproduces its own bug in this environment.
            baseline_f2p, baseline_summary = self._parse_test_results(
                task, workspace, baseline_res, task.hidden.fail_to_pass_tests
            )
            result.baseline_structured_summary = baseline_summary
            result.baseline_reproducible = (
                any(not passed for passed in baseline_f2p.values()) if baseline_f2p else None
            )

            # 6/7. invoke architecture / capture resulting patch -- the patch is
            # supplied by the caller (test_executor.execute_tests' `patch` arg);
            # this sandbox never calls an LLM itself.
            result.steps_completed.append("receive_patch")

            # 8. apply and verify patch/repository state (the AGENT's patch only --
            # test_patch is already in place from above)
            patch_file = workspace / "_agent_patch.diff"
            # write_text()'s default newline=None does universal-newline
            # translation, silently converting embedded \n to \r\n on
            # Windows -- corrupting an otherwise-valid LF-formatted patch
            # (gold/test patches are frozen as LF, as stored in the
            # upstream repo blob) into one that no longer matches the
            # (now correctly LF, since core.autocrlf=false) checked-out
            # file bytes. newline="\n" preserves exact bytes.
            patch_file.write_text(patch, newline="\n")
            check_res = _run(["git", "apply", "--check", str(patch_file)], workspace)
            result.command_log.append(check_res)
            if check_res.exit_code != 0:
                result.patch_applied = False
                result.patch_apply_error = check_res.stderr.strip()[:1000]
                result.lifecycle_status = "error"
                # Still fall through to record what we can before cleanup.
            else:
                apply_res = _run(["git", "apply", str(patch_file)], workspace)
                result.command_log.append(apply_res)
                result.patch_applied = apply_res.exit_code == 0
                if not result.patch_applied:
                    result.patch_apply_error = apply_res.stderr.strip()[:1000]
            result.patch_sha256 = hashlib.sha256(patch.encode("utf-8")).hexdigest()
            result.steps_completed.append("apply_verify_patch")

            if result.patch_applied:
                # 9/10. execute target tests + configured regression tests
                post_patch_res = self._run_test_command(task, workspace)
                result.target_test_run = post_patch_res
                result.regression_test_run = post_patch_res  # same invocation covers both sets here
                result.command_log.append(post_patch_res)
                f2p, post_summary = self._parse_test_results(
                    task, workspace, post_patch_res, task.hidden.fail_to_pass_tests
                )
                p2p, _ = self._parse_test_results(
                    task, workspace, post_patch_res, task.hidden.pass_to_pass_tests
                )
                result.fail_to_pass_results = f2p
                result.pass_to_pass_results = p2p
                result.post_patch_structured_summary = post_summary
                result.steps_completed.append("execute_target_and_regression_tests")

            # 11. stdout/stderr/exit codes -- already captured per-command in command_log

            # 12. capture final git diff
            diff_res = _run(["git", "diff"], workspace)
            result.command_log.append(diff_res)
            result.final_git_diff = diff_res.stdout
            files_res = _run(["git", "diff", "--name-only"], workspace)
            result.command_log.append(files_res)
            result.changed_files = [f for f in files_res.stdout.splitlines() if f.strip()]
            result.steps_completed.append("capture_final_diff")

            return result
        finally:
            # 13. timing already accumulated per-command; total below
            result.total_duration_ms = round((time.perf_counter() - t_start) * 1000, 2)
            # 14. destroy sandbox
            if workspace is not None and workspace.exists():
                if not (self.keep_workspace_on_error and result.lifecycle_status != "ok"):
                    shutil.rmtree(workspace, ignore_errors=True)
                    result.steps_completed.append("destroy_workspace")

    # ------------------------------------------------------------ Phase 2B Task 6 -- gold round-trip
    def run_gold_roundtrip(self, task: Task) -> SandboxResult:
        """Zero LLM calls. Fresh sandbox -> exact commit -> evaluator
        test_patch -> intended baseline failure -> apply GOLD patch (never an
        agent patch) -> target tests pass -> regression tests -> destroy
        sandbox. This is the final qualification gate (Phase 2B Task 6/7):
        a task is only READY if this whole chain succeeds for real."""
        return self.run_full_lifecycle(task, task.hidden.gold_patch)

    # ------------------------------------------------------------ Phase 2H, Task 2 -- corrected primary evaluator
    def run_benchmark_compatible_lifecycle(self, task: Task, agent_patch: str) -> BenchmarkCompatibleResult:
        """fresh base_commit -> apply agent_patch -> verify applied -> apply
        hidden test_patch -> run FAIL_TO_PASS/PASS_TO_PASS tests. The agent
        never sees task.hidden anywhere in this method -- it only receives
        `agent_patch`, a plain string, exactly as run_full_lifecycle's
        `patch` parameter always has."""
        t_start = time.perf_counter()
        result = BenchmarkCompatibleResult(task_id=task.task_id, workspace_path="")
        workspace: Optional[Path] = None
        try:
            workspace = Path(tempfile.mkdtemp(prefix=f"t2benchcompat_{task.task_id}_", dir=self.workspace_root))
            result.workspace_path = str(workspace)
            repo_url = f"https://github.com/{task.repository}.git"
            _run(["git", "init", "-q"], workspace)
            _run(["git", "config", "core.autocrlf", "false"], workspace)
            _run(["git", "remote", "add", "origin", repo_url], workspace)
            fetch_res = self._run_git_fetch_with_retry(
                ["git", "fetch", "--depth", "1", "origin", task.base_commit], workspace, timeout=180
            )
            result.network_retry_log = list(self.network_retry_log)
            if fetch_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git fetch failed: {fetch_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result
            checkout_res = _run(["git", "checkout", "-q", "FETCH_HEAD"], workspace)
            if checkout_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git checkout failed: {checkout_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result

            head_res = _run(["git", "rev-parse", "HEAD"], workspace)
            actual_head = head_res.stdout.strip()
            result.initial_commit = actual_head
            result.head_verified = actual_head == task.base_commit
            if not result.head_verified:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"HEAD mismatch: expected {task.base_commit}, got {actual_head}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result

            dep_res = self._establish_dependencies(task, workspace, result)
            if dep_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"dependency establishment failed ({task.language}): {dep_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result

            # --- apply the AGENT's system-generated patch against the pristine base_commit ---
            result.agent_patch_sha256 = hashlib.sha256((agent_patch or "").encode("utf-8")).hexdigest()
            if not agent_patch or not agent_patch.strip():
                result.agent_patch_apply_status = "not_attempted"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            agent_patch_file = workspace / "_agent_patch.diff"
            agent_patch_file.write_text(agent_patch, newline="\n")
            check_res = _run(["git", "apply", "--check", str(agent_patch_file)], workspace)
            if check_res.exit_code != 0:
                result.agent_patch_apply_status = "failed"
                result.agent_patch_apply_error = check_res.stderr.strip()[:1000]
                result.failure_classification = "AGENT_PATCH_INVALID"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            apply_res = _run(["git", "apply", str(agent_patch_file)], workspace)
            if apply_res.exit_code != 0:
                result.agent_patch_apply_status = "failed"
                result.agent_patch_apply_error = apply_res.stderr.strip()[:1000]
                result.failure_classification = "AGENT_PATCH_INVALID"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            # verified: the agent patch DID apply cleanly against a pristine base_commit.
            result.agent_patch_apply_status = "applied"
            result.agent_changed_files = files_touched_by_patch(agent_patch)
            _run(["git", "add", "-A"], workspace)
            _run(
                ["git", "-c", "user.email=t2-sandbox@local", "-c", "user.name=t2-sandbox",
                 "commit", "-q", "-m", "apply agent patch"],
                workspace,
            )

            # --- apply the evaluator-only hidden test_patch -- never shown to the agent ---
            if task.hidden.test_patch.strip():
                test_patch_file = workspace / "_test_patch.diff"
                test_patch_file.write_text(task.hidden.test_patch, newline="\n")
                tp_check = _run(["git", "apply", "--check", str(test_patch_file)], workspace)
                if tp_check.exit_code != 0:
                    result.test_patch_apply_status = "failed"
                    result.test_patch_apply_error = tp_check.stderr.strip()[:1000]
                    # CRITICAL (Task 2): agent_patch_apply_status stays "applied" --
                    # a test_patch collision NEVER retroactively relabels an
                    # already-proven-successful agent-patch apply.
                    result.failure_classification = "TEST_PATCH_COLLISION"
                    result.test_execution_status = "skipped_test_patch_failed"
                    return result
                tp_apply = _run(["git", "apply", str(test_patch_file)], workspace)
                if tp_apply.exit_code != 0:
                    result.test_patch_apply_status = "failed"
                    result.test_patch_apply_error = tp_apply.stderr.strip()[:1000]
                    result.failure_classification = "TEST_PATCH_COLLISION"
                    result.test_execution_status = "skipped_test_patch_failed"
                    return result
                result.test_patch_apply_status = "applied"
            else:
                result.test_patch_apply_status = "not_attempted"

            # --- run configured FAIL_TO_PASS/PASS_TO_PASS tests ---
            test_res = self._run_test_command(task, workspace)
            f2p, _ = self._parse_test_results(task, workspace, test_res, task.hidden.fail_to_pass_tests)
            p2p, _ = self._parse_test_results(task, workspace, test_res, task.hidden.pass_to_pass_tests)
            result.fail_to_pass_results = f2p
            result.pass_to_pass_results = p2p
            result.test_execution_status = "executed"
            result.resolved = bool(f2p) and all(f2p.values()) and (all(p2p.values()) if p2p else True)
            return result
        finally:
            result.total_duration_ms = round((time.perf_counter() - t_start) * 1000, 2)
            if workspace is not None and workspace.exists():
                shutil.rmtree(workspace, ignore_errors=True)

    # ------------------------------------------------------------ Phase 2H, Task 3 -- collision-safe robustness evaluator
    def run_collision_safe_robustness_lifecycle(self, task: Task, agent_patch: str) -> CollisionSafeResult:
        """SECONDARY evaluator: apply agent_patch, restore ONLY the hidden
        test_patch's own files to their pristine base_commit content
        (discarding whatever the agent did to THOSE specific paths, and
        nothing else), apply test_patch, run the same authoritative tests.
        Never exposes the evaluator test-file list to any acting agent --
        `task.hidden.test_patch` is read here, evaluator-side, exactly as
        run_full_lifecycle already does; nothing new is disclosed. Never
        modifies the stored agent_patch string itself -- only this isolated
        workspace's working tree."""
        t_start = time.perf_counter()
        result = CollisionSafeResult(task_id=task.task_id, workspace_path="")
        workspace: Optional[Path] = None
        try:
            workspace = Path(tempfile.mkdtemp(prefix=f"t2collisionsafe_{task.task_id}_", dir=self.workspace_root))
            result.workspace_path = str(workspace)
            repo_url = f"https://github.com/{task.repository}.git"
            _run(["git", "init", "-q"], workspace)
            _run(["git", "config", "core.autocrlf", "false"], workspace)
            _run(["git", "remote", "add", "origin", repo_url], workspace)
            fetch_res = self._run_git_fetch_with_retry(
                ["git", "fetch", "--depth", "1", "origin", task.base_commit], workspace, timeout=180
            )
            if fetch_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git fetch failed: {fetch_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result
            checkout_res = _run(["git", "checkout", "-q", "FETCH_HEAD"], workspace)
            if checkout_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"git checkout failed: {checkout_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result

            dep_res = self._establish_dependencies(task, workspace, result)
            if dep_res.exit_code != 0:
                result.lifecycle_status = "environment_failure"
                result.environment_failure_reason = f"dependency establishment failed ({task.language}): {dep_res.stderr.strip()[:500]}"
                result.failure_classification = "ENVIRONMENT_FAILURE"
                return result

            if not agent_patch or not agent_patch.strip():
                result.agent_patch_apply_status = "not_attempted"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            agent_patch_file = workspace / "_agent_patch.diff"
            agent_patch_file.write_text(agent_patch, newline="\n")
            check_res = _run(["git", "apply", "--check", str(agent_patch_file)], workspace)
            if check_res.exit_code != 0:
                result.agent_patch_apply_status = "failed"
                result.agent_patch_apply_error = check_res.stderr.strip()[:1000]
                result.failure_classification = "AGENT_PATCH_INVALID"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            apply_res = _run(["git", "apply", str(agent_patch_file)], workspace)
            if apply_res.exit_code != 0:
                result.agent_patch_apply_status = "failed"
                result.agent_patch_apply_error = apply_res.stderr.strip()[:1000]
                result.failure_classification = "AGENT_PATCH_INVALID"
                result.test_execution_status = "skipped_agent_patch_failed"
                return result
            result.agent_patch_apply_status = "applied"

            # --- restore ONLY evaluator-owned test_patch files -- never any other path ---
            test_patch_files = files_touched_by_patch(task.hidden.test_patch)
            restored: list[str] = []
            for rel_path in test_patch_files:
                restore_res = _run(["git", "checkout", task.base_commit, "--", rel_path], workspace)
                if restore_res.exit_code == 0:
                    restored.append(rel_path)
                else:
                    # Path doesn't exist at base_commit (test_patch creates it
                    # fresh) -- remove whatever the agent's patch put there so
                    # test_patch can cleanly create it, exactly as it would
                    # against a pristine base with no agent patch applied yet.
                    target = workspace / rel_path
                    if target.exists() and target.is_file():
                        target.unlink()
                        restored.append(rel_path)
            result.restored_files = restored

            _run(["git", "add", "-A"], workspace)
            _run(
                ["git", "-c", "user.email=t2-sandbox@local", "-c", "user.name=t2-sandbox",
                 "commit", "-q", "-m", "collision-safe: agent patch with evaluator-owned test files restored"],
                workspace,
            )

            if task.hidden.test_patch.strip():
                test_patch_file = workspace / "_test_patch.diff"
                test_patch_file.write_text(task.hidden.test_patch, newline="\n")
                tp_check = _run(["git", "apply", "--check", str(test_patch_file)], workspace)
                if tp_check.exit_code != 0:
                    result.test_patch_apply_status = "failed"
                    result.test_patch_apply_error = tp_check.stderr.strip()[:1000]
                    result.failure_classification = "EVALUATOR_TEST_SETUP_FAILURE"
                    result.test_execution_status = "skipped_test_patch_failed"
                    return result
                tp_apply = _run(["git", "apply", str(test_patch_file)], workspace)
                if tp_apply.exit_code != 0:
                    result.test_patch_apply_status = "failed"
                    result.test_patch_apply_error = tp_apply.stderr.strip()[:1000]
                    result.failure_classification = "EVALUATOR_TEST_SETUP_FAILURE"
                    result.test_execution_status = "skipped_test_patch_failed"
                    return result
                result.test_patch_apply_status = "applied"
            else:
                result.test_patch_apply_status = "not_attempted"

            test_res = self._run_test_command(task, workspace)
            f2p, _ = self._parse_test_results(task, workspace, test_res, task.hidden.fail_to_pass_tests)
            p2p, _ = self._parse_test_results(task, workspace, test_res, task.hidden.pass_to_pass_tests)
            result.fail_to_pass_results = f2p
            result.pass_to_pass_results = p2p
            result.test_execution_status = "executed"
            result.resolved = bool(f2p) and all(f2p.values()) and (all(p2p.values()) if p2p else True)
            return result
        finally:
            result.total_duration_ms = round((time.perf_counter() - t_start) * 1000, 2)
            if workspace is not None and workspace.exists():
                shutil.rmtree(workspace, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def _establish_dependencies(self, task: Task, workspace: Path, result: SandboxResult) -> CommandResult:
        if task.language == "python":
            return self._establish_python_dependencies(task, workspace, result)
        if task.language == "java":
            return self._establish_java_dependencies(task, workspace, result)
        return CommandResult(
            command="(unsupported language)", cwd=str(workspace), exit_code=1,
            stdout="", stderr=f"No dependency-establishment path for language={task.language}",
            duration_ms=0.0,
        )

    def _establish_python_dependencies(self, task: Task, workspace: Path, result: SandboxResult) -> CommandResult:
        # Per-task interpreter selection (Phase 2B Task 1/2) -- NEVER sys.executable
        # or a bare PATH-resolved 'python'/'pip'. See toolchain.py for the
        # evidence behind each task's selected version.
        python_interp = toolchain.python_interpreter(task.task_id)
        result.runtime_version_used = f"python-{toolchain.PYTHON_TASK_VERSION[task.task_id]}"
        result.build_tool_used = "pip"

        venv_res = _run([str(python_interp), "-m", "venv", str(workspace / ".venv")], workspace, timeout=120)
        if venv_res.exit_code != 0:
            return venv_res
        venv_python = self._venv_python(workspace)

        # Phase 2B Task 5 -- compatibility-shim audit: the setuptools upgrade
        # (needed because distutils was removed from the stdlib in Python
        # 3.12) is applied ONLY when the task's SELECTED interpreter is
        # actually 3.12+. All 6 frozen Python tasks select 3.6-3.10 (see
        # toolchain.PYTHON_TASK_VERSION), every one of which ships stdlib
        # distutils natively, so for all 6 this shim is classified
        # NOT_REQUIRED and is skipped rather than injected unconditionally.
        # This branch exists so the classification stays TRUE by
        # construction rather than by claim -- see
        # docs/environment-qualification.md's shim-audit table and
        # tests/test_track2_phase2b.py::TestPythonShimAudit.
        selected = toolchain.PYTHON_TASK_VERSION[task.task_id]
        major, minor = (int(x) for x in selected.split("."))
        if (major, minor) >= (3, 12):
            _run([str(venv_python), "-m", "pip", "install", "-U", "setuptools"], workspace, timeout=120)
            result.compatibility_shims_applied.append("setuptools_upgrade_for_distutils_removal")

        # Phase 2B Task 4 -- py-flask-4045's reconstructed historical dependency
        # pins, applied as a pip constraints file so EVERY install in this
        # workspace (extras, base, requirements-file, standalone pytest) is
        # bound to them, never left to resolve against today's PyPI latest.
        constraints_file: Optional[Path] = None
        if task.task_id in ("py-flask-4045",):
            constraints_file = workspace / "_dependency_pins.constraints.txt"
            constraints_file.write_text(
                "\n".join(f"{name}=={ver}" for name, ver in toolchain.FLASK_DEPENDENCY_PINS.items())
            )
            result.compatibility_shims_applied.append("flask_historical_dependency_pins")

        # Phase 2B Task 5 -- py-pytest-7168/7373 self-version via setuptools_scm
        # from git tag history, which a shallow clone doesn't have (see
        # toolchain.SETUPTOOLS_SCM_PRETEND_VERSION for the full evidence
        # trail). Only restores a satisfiable version string for pytest's own
        # internal minversion gate; does not touch any test's behavior.
        pip_env: Optional[dict] = None
        if task.task_id in toolchain.SETUPTOOLS_SCM_PRETEND_VERSION:
            pip_env = {"SETUPTOOLS_SCM_PRETEND_VERSION": toolchain.SETUPTOOLS_SCM_PRETEND_VERSION[task.task_id]}
            result.compatibility_shims_applied.append("setuptools_scm_pretend_version_for_shallow_clone")

        def pip_install(args: list[str], timeout: int) -> CommandResult:
            cmd = [str(venv_python), "-m", "pip", "install", *args]
            if constraints_file is not None:
                cmd += ["-c", str(constraints_file)]
            return _run(cmd, workspace, timeout=timeout, env=pip_env)

        # Increasingly-permissive install fallback chain, since the exact right
        # extras/test-requirements file varies per project and we don't have
        # SWE-bench's own per-repo conda environment specs available in this
        # environment. Try the richest install first; log every attempt tried.
        attempts: list[CommandResult] = []
        for extra in (".[dev]", ".[test]", ".[tests]"):
            res = pip_install(["-e", extra], timeout=300)
            attempts.append(res)
            if res.exit_code == 0:
                # Still make sure pytest is present even if the extra didn't pull it.
                pytest_res = pip_install(["pytest"], timeout=120)
                attempts.append(pytest_res)
                res.stdout = f"[succeeded via '{extra}' after {len(attempts)} attempts]\n" + res.stdout
                return res

        base_res = pip_install(["-e", "."], timeout=300)
        attempts.append(base_res)
        if base_res.exit_code != 0:
            base_res.stderr = (
                f"[all {len(attempts)} install attempts failed; last error below]\n" + base_res.stderr
            )
            return base_res

        reqs_file = workspace / "tests" / "requirements" / "py3.txt"
        if reqs_file.exists():
            req_res = pip_install(["-r", str(reqs_file)], timeout=300)
            attempts.append(req_res)
            if req_res.exit_code != 0:
                return req_res

        pytest_res = pip_install(["pytest"], timeout=120)
        attempts.append(pytest_res)
        base_res.stdout = f"[base install succeeded; {len(attempts)} total attempts]\n" + base_res.stdout
        return base_res

    def _establish_java_dependencies(self, task: Task, workspace: Path, result: SandboxResult) -> CommandResult:
        jdk_home = toolchain.jdk_home(task.task_id)
        result.runtime_version_used = f"jdk-{toolchain.JAVA_TASK_JDK[task.task_id]}"
        env = _java_home_env(jdk_home)
        wrapper = toolchain.JAVA_TASK_WRAPPER.get(task.task_id, "none")

        if wrapper == "mvnw":
            mvnw = workspace / ("mvnw.cmd" if os.name == "nt" else "mvnw")
            if not mvnw.exists():
                return CommandResult(
                    command="(wrapper check)", cwd=str(workspace), exit_code=1, stdout="",
                    stderr=f"expected Maven wrapper at {mvnw} but it was not found in the checkout",
                    duration_ms=0.0,
                )
            result.build_tool_used = "maven_wrapper"
            reactor_scope = toolchain.JAVA_TASK_MAVEN_REACTOR_SCOPE.get(task.task_id)
            if reactor_scope:
                goal = (
                    "install -DskipTests -Dmaven.test.skip.exec=true -Dcheckstyle.skip=true "
                    "-Dcheckstyle_unix.skip=true -Drat.skip=true -Dmaven.javadoc.skip=true "
                    + " ".join(reactor_scope)
                )
            else:
                goal = "dependency:resolve"
            return _run([_BASH_EXE, "-lc", f"./mvnw -q -B {goal}"], workspace, timeout=1200, env=env)
        if wrapper == "gradlew":
            gradlew = workspace / "gradlew"
            if not gradlew.exists():
                return CommandResult(
                    command="(wrapper check)", cwd=str(workspace), exit_code=1, stdout="",
                    stderr=f"expected Gradle wrapper at {gradlew} but it was not found in the checkout",
                    duration_ms=0.0,
                )
            result.build_tool_used = "gradle_wrapper"
            return _run([_BASH_EXE, "-lc", "./gradlew --version"], workspace, timeout=300, env=env)

        # wrapper == "none": no repository-provided wrapper -- fall back to the
        # qualification-acquired GLOBAL Maven (.toolchains/maven), never a bare
        # PATH-resolved 'mvn'.
        mvn = toolchain.GLOBAL_MAVEN_HOME / "bin" / "mvn"
        if not mvn.exists() and not (toolchain.GLOBAL_MAVEN_HOME / "bin" / "mvn.cmd").exists():
            return CommandResult(
                command="(toolchain check)", cwd=str(workspace), exit_code=1, stdout="",
                stderr=f"global Maven fallback not found at {toolchain.GLOBAL_MAVEN_HOME}", duration_ms=0.0,
            )
        result.build_tool_used = "global_maven"
        mvn_posix = str(toolchain.GLOBAL_MAVEN_HOME / "bin" / "mvn").replace("\\", "/")
        return _run([_BASH_EXE, "-lc", f'"{mvn_posix}" -q -B dependency:resolve'], workspace, timeout=900, env=env)

    def _venv_python(self, workspace: Path) -> Path:
        return workspace / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (
            "python.exe" if os.name == "nt" else "python"
        )

    def _run_test_command(self, task: Task, workspace: Path) -> CommandResult:
        if task.language == "python":
            venv_python = self._venv_python(workspace)
            junit_path = workspace / "_junit_report.xml"
            cmd = self._resolve_python_test_command(task.hidden.test_command, venv_python, junit_path)
            return _run(cmd, workspace, timeout=DEFAULT_COMMAND_TIMEOUT_SECONDS)

        jdk_home = toolchain.jdk_home(task.task_id)
        env = _java_home_env(jdk_home)
        test_command = self._resolve_java_test_command(task.task_id, task.hidden.test_command)
        return _run([_BASH_EXE, "-lc", test_command], workspace, timeout=DEFAULT_COMMAND_TIMEOUT_SECONDS, env=env)

    @staticmethod
    def _resolve_python_test_command(test_command: str, venv_python: Path, junit_path: Path) -> list[str]:
        """Maps a task's recorded test_command string onto the ISOLATED per-
        workspace venv, never a bare `pytest`/`python` resolved from PATH.
        Appends `--junit-xml` when the command is pytest-shaped, so
        `_parse_test_results` can attempt structured per-test parsing
        (Phase 2B Task 9) while exit code remains authoritative regardless."""
        parts = test_command.split()
        if not parts:
            return [str(venv_python)]
        if parts[0] == "pytest":
            return [str(venv_python), "-m", "pytest", *parts[1:], f"--junit-xml={junit_path}"]
        if parts[0] == "python":
            return [str(venv_python), *parts[1:]]
        if parts[0] == "bin/test":
            return [str(venv_python), *parts]
        return [str(venv_python), "-m", *parts]

    @staticmethod
    def _resolve_java_test_command(task_id: str, test_command: str) -> str:
        """gradlew invocations are used as recorded (the wrapper script itself
        resolves the correct Gradle distribution). Bare 'mvn' invocations are
        rewritten to the task's own Maven wrapper when the repository ships
        one, else to the qualification-acquired global Maven -- a bare
        PATH-resolved 'mvn' is never used for a Java task. A per-task Gradle
        task-scoping fix (toolchain.JAVA_GRADLE_TASK_SCOPE_FIXES) is applied
        as a whole-token replacement when present -- see that dict's
        docstring for why (e.g. mockito's unqualified 'test' task name)."""
        parts = test_command.split()
        scope_fixes = toolchain.JAVA_GRADLE_TASK_SCOPE_FIXES.get(task_id, {})
        parts = [scope_fixes.get(p, p) for p in parts]
        test_command = " ".join(parts)

        if not test_command.startswith("mvn"):
            return test_command
        wrapper = toolchain.JAVA_TASK_WRAPPER.get(task_id, "none")
        if wrapper == "mvnw":
            return "./mvnw" + test_command[len("mvn"):]
        mvn_posix = str(toolchain.GLOBAL_MAVEN_HOME / "bin" / "mvn").replace("\\", "/")
        return f'"{mvn_posix}"' + test_command[len("mvn"):]

    # ------------------------------------------------------------ Phase 2B Task 9
    def _parse_test_results(
        self, task: Task, workspace: Path, run_result: CommandResult, test_ids: list[str]
    ) -> tuple[dict[str, bool], StructuredTestSummary]:
        """Exit code remains the AUTHORITATIVE, always-computed signal (never
        removed, never a blocker if structured parsing is unavailable/fails).
        Structured per-test parsing is attempted ADDITIONALLY when supported;
        any parsing failure is recorded in `parser_quality`/`note`, never
        silently upgraded to a false success."""
        if run_result.timed_out or run_result.exit_code is None:
            summary = StructuredTestSummary(parser_quality="not_attempted", note="command did not complete")
            return {tid: False for tid in test_ids}, summary

        overall_pass = run_result.exit_code == 0
        fallback = {tid: overall_pass for tid in test_ids}

        if task.language == "python":
            junit_path = workspace / "_junit_report.xml"
            if junit_path.exists():
                try:
                    parsed, summary = self._parse_junit_xml(junit_path, test_ids)
                    if parsed:
                        return parsed, summary
                    # File existed but no requested ids matched any reported
                    # testcase -- fall through to exit-code with that visible.
                    summary.note = summary.note or "junit-xml parsed but matched none of the requested test ids"
                    return fallback, summary
                except ET.ParseError as exc:
                    return fallback, StructuredTestSummary(
                        parser_quality="exit_code_fallback",
                        note=f"junit-xml present but failed to parse ({exc}); exit_code={run_result.exit_code} used instead",
                    )
            return fallback, StructuredTestSummary(
                parser_quality="exit_code_fallback",
                note="no junit-xml report produced (command was not pytest-shaped or failed before producing one)",
            )

        # Java: FAIL_TO_PASS/PASS_TO_PASS entries in these 6 frozen tasks mix
        # genuine JUnit test names with Gradle TASK names (e.g.
        # "compileTestJava"), which have no JUnit XML representation at all --
        # for those, the overall build exit code IS the authoritative,
        # already-deterministic success criterion (Phase 2B Task 9's own
        # carve-out: "do not make the parser a blocker"). We still attempt a
        # best-effort aggregate scan of surefire/gradle XML reports for
        # diagnostic counts, without letting it override any per-id verdict.
        summary = self._scan_java_structured_counts(workspace)
        return fallback, summary

    @staticmethod
    def _parse_junit_xml(junit_path: Path, test_ids: list[str]) -> tuple[dict[str, bool], StructuredTestSummary]:
        tree = ET.parse(junit_path)
        root = tree.getroot()
        testcases = root.findall(".//testcase")
        passed_map: dict[str, bool] = {}
        for tc in testcases:
            classname = tc.get("classname", "")
            name = tc.get("name", "")
            node_id_dot = f"{classname}::{name}" if classname else name
            failed = tc.find("failure") is not None or tc.find("error") is not None
            skipped = tc.find("skipped") is not None
            passed_map[node_id_dot] = (not failed) and (not skipped)
            # Also index by bare test name and by the pytest-style
            # "path/to/file.py::test_name" derivable from classname's dotted
            # module path, to maximize the chance of matching however this
            # task's fail_to_pass_tests ids happen to be formatted.
            passed_map[name] = passed_map[node_id_dot]

        result: dict[str, bool] = {}
        matched = 0
        for tid in test_ids:
            if tid in passed_map:
                result[tid] = passed_map[tid]
                matched += 1
                continue
            short = tid.rsplit("::", 1)[-1].rsplit(".", 1)[-1]
            if short in passed_map:
                result[tid] = passed_map[short]
                matched += 1
            else:
                result[tid] = False

        n_failed = sum(1 for tc in testcases if tc.find("failure") is not None or tc.find("error") is not None)
        n_skipped = sum(1 for tc in testcases if tc.find("skipped") is not None)
        summary = StructuredTestSummary(
            parser_quality="structured" if matched else "exit_code_fallback",
            tests_collected=len(testcases),
            tests_passed=len(testcases) - n_failed - n_skipped,
            tests_failed=n_failed,
            tests_skipped=n_skipped,
            note=f"matched {matched}/{len(test_ids)} requested test ids against {len(testcases)} reported testcases",
        )
        return (result if matched else {}), summary

    @staticmethod
    def _scan_java_structured_counts(workspace: Path) -> StructuredTestSummary:
        patterns = [
            str(workspace / "**" / "surefire-reports" / "TEST-*.xml"),
            str(workspace / "**" / "test-results" / "test" / "TEST-*.xml"),
        ]
        xml_files: list[str] = []
        for pattern in patterns:
            xml_files.extend(glob.glob(pattern, recursive=True))
        if not xml_files:
            return StructuredTestSummary(
                parser_quality="exit_code_fallback",
                note="no surefire/gradle XML test reports found; some FAIL_TO_PASS/PASS_TO_PASS ids for this "
                     "task are Gradle TASK names (not JUnit test names) with no XML representation anyway",
            )
        total = passed = failed = skipped = 0
        parse_errors = 0
        for f in xml_files:
            try:
                root = ET.parse(f).getroot()
            except ET.ParseError:
                parse_errors += 1
                continue
            cases = root.findall(".//testcase")
            total += len(cases)
            for tc in cases:
                if tc.find("failure") is not None or tc.find("error") is not None:
                    failed += 1
                elif tc.find("skipped") is not None:
                    skipped += 1
                else:
                    passed += 1
        note = f"aggregated {len(xml_files)} XML report file(s); {parse_errors} failed to parse"
        return StructuredTestSummary(
            parser_quality="structured" if total else "exit_code_fallback",
            tests_collected=total, tests_passed=passed, tests_failed=failed, tests_skipped=skipped, note=note,
        )
