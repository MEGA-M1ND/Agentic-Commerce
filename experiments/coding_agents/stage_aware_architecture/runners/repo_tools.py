"""Track 2 Phase 2E, Task 1 (extended Phase 2F, Task 2) -- the shared, frozen
repository-access interface.

Every coding-capable stage (coder, coder_revision) gets IDENTICAL access to
these five tools, backed by the SAME kind of workspace:
`RealSandboxRunner.materialize_coder_workspace(task)` -- a plain checkout of
`task.base_commit` with NO dependency establishment, NO test_patch, NO
gold/agent patch, NO hidden requirements ever written into it. There is no
"privileged" variant for multi-stage arms; arms.py passes every
coder/coder_revision call the exact same five functions with the exact same
limits (MAX_ENTRIES, MAX_READ_BYTES, MAX_SEARCH_RESULTS below), regardless of
which arm or how many upstream stages preceded it.

Phase 2F, Task 2 addition: replace_in_file/create_file are the ONLY way any
coding stage mutates the workspace -- the model never writes files directly,
and no arm gets a bespoke or richer edit mechanism than another. The
resulting patch is never taken from the model's own words; it is computed
deterministically by the system afterward (see sandbox.py's
capture_system_diff, agents/coder.py). delete_file was considered and
deliberately NOT added -- neither of the two Phase 2F smoke tasks (a pylint
config fix, a Mockito enum stub) plausibly requires deleting a file, and
adding an unused capability would be scope creep the corrected architecture
doesn't need; see methodology_manifest_v4.json for this decision recorded
explicitly.

Structural guarantee this module is designed to make checkable: none of
these five functions accepts or references TaskHidden, gold_patch,
test_patch, or any fail_to_pass/pass_to_pass identifier -- they take only a
workspace Path plus path/query/content strings, and the workspace itself
never had evaluator-only content written into it (see
materialize_coder_workspace's docstring). See
tests/test_track2_phase2e.py::TestRepoToolsCannotAccessHiddenData and
tests/test_track2_phase2f.py's workspace-isolation tests.
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path

from experiments.coding_agents.stage_aware_architecture.schema import RepoToolCall

MAX_TREE_ENTRIES = 300
MAX_TREE_DEPTH = 4
MAX_READ_BYTES = 20_000
MAX_SEARCH_RESULTS = 40
MAX_SEARCH_FILES_SCANNED = 3000

_SKIP_DIR_NAMES = {".git", "__pycache__", "node_modules", ".venv", "venv", ".gradle", ".mvn", "target", "build", "dist", ".idea", ".vscode"}
_BINARY_LIKELY_SUFFIXES = {
    ".jar", ".class", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".tar",
    ".so", ".dll", ".dylib", ".exe", ".pyc", ".woff", ".woff2", ".ttf", ".eot", ".pdf",
}


def _safe_join(workspace: Path, rel_path: str) -> Path | None:
    """Resolves rel_path against workspace, refusing anything that would
    escape the workspace root (e.g. '../../etc/passwd', an absolute path
    pointing elsewhere). Returns None if the path escapes."""
    candidate = (workspace / rel_path).resolve()
    try:
        candidate.relative_to(workspace.resolve())
    except ValueError:
        return None
    return candidate


def list_tree(workspace: Path, path: str = ".") -> tuple[str, RepoToolCall]:
    """Lists files under `path` (relative to the repo root), depth-bounded,
    skipping VCS/build noise directories. Directories are suffixed with '/'."""
    t0 = time.perf_counter()
    target = _safe_join(workspace, path)
    if target is None:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return "ERROR: path escapes repository root", RepoToolCall(
            tool_name="list_tree", args={"path": path}, result_summary="rejected: path escapes repository root",
            latency_ms=latency, error="path_escape",
        )
    if not target.exists():
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR: path not found: {path}", RepoToolCall(
            tool_name="list_tree", args={"path": path}, result_summary=f"not found: {path}",
            latency_ms=latency, error="not_found",
        )

    entries: list[str] = []
    root_depth = len(target.resolve().parts)

    def _walk(d: Path):
        if len(entries) >= MAX_TREE_ENTRIES:
            return
        try:
            children = sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError as exc:
            entries.append(f"ERROR reading {d}: {exc}")
            return
        for child in children:
            if len(entries) >= MAX_TREE_ENTRIES:
                entries.append("... (truncated, MAX_TREE_ENTRIES reached)")
                return
            depth = len(child.resolve().parts) - root_depth
            if child.is_dir():
                if child.name in _SKIP_DIR_NAMES:
                    continue
                rel = child.relative_to(workspace.resolve())
                entries.append(f"{rel.as_posix()}/")
                if depth < MAX_TREE_DEPTH:
                    _walk(child)
            else:
                rel = child.relative_to(workspace.resolve())
                entries.append(rel.as_posix())

    if target.is_file():
        entries.append(target.relative_to(workspace.resolve()).as_posix())
    else:
        _walk(target)

    result_text = "\n".join(entries) if entries else "(empty directory)"
    latency = round((time.perf_counter() - t0) * 1000, 2)
    call = RepoToolCall(
        tool_name="list_tree", args={"path": path}, result_summary=f"{len(entries)} entries listed",
        latency_ms=latency, error=None,
    )
    return result_text, call


def read_file(workspace: Path, path: str) -> tuple[str, RepoToolCall]:
    """Returns line-numbered file content (like a real editor view), capped
    at MAX_READ_BYTES with a clear truncation notice -- never silently cuts
    off content without saying so."""
    t0 = time.perf_counter()
    target = _safe_join(workspace, path)
    if target is None:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return "ERROR: path escapes repository root", RepoToolCall(
            tool_name="read_file", args={"path": path}, result_summary="rejected: path escapes repository root",
            latency_ms=latency, error="path_escape",
        )
    if not target.exists() or not target.is_file():
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR: file not found: {path}", RepoToolCall(
            tool_name="read_file", args={"path": path}, result_summary=f"not found: {path}",
            latency_ms=latency, error="not_found",
        )
    try:
        raw = target.read_bytes()
    except OSError as exc:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR reading file: {exc}", RepoToolCall(
            tool_name="read_file", args={"path": path}, result_summary=f"read error: {exc}",
            latency_ms=latency, error=str(exc),
        )

    truncated = len(raw) > MAX_READ_BYTES
    raw = raw[:MAX_READ_BYTES]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR: {path} does not look like a text file (binary/undecodable)", RepoToolCall(
            tool_name="read_file", args={"path": path}, result_summary="binary/undecodable file",
            latency_ms=latency, error="not_text",
        )

    lines = text.splitlines()
    numbered = "\n".join(f"{i + 1:>5}\t{line}" for i, line in enumerate(lines))
    if truncated:
        numbered += f"\n... (truncated at {MAX_READ_BYTES} bytes; file is larger)"
    latency = round((time.perf_counter() - t0) * 1000, 2)
    call = RepoToolCall(
        tool_name="read_file", args={"path": path, "_read_bytes": len(raw)},
        result_summary=f"read {len(lines)} lines{' (truncated)' if truncated else ''}",
        latency_ms=latency, error=None,
    )
    return numbered, call


def search_code(workspace: Path, query: str) -> tuple[str, RepoToolCall]:
    """Plain-text (not regex, to keep this predictable and never a source of
    ReDoS/crash from adversarial-looking model-issued patterns) case-sensitive
    substring search across text files in the repository, skipping the same
    VCS/build noise directories as list_tree. Returns up to MAX_SEARCH_RESULTS
    'path:line: text' matches."""
    t0 = time.perf_counter()
    if not query or not query.strip():
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return "ERROR: empty query", RepoToolCall(
            tool_name="search_code", args={"query": query}, result_summary="rejected: empty query",
            latency_ms=latency, error="empty_query",
        )

    matches: list[str] = []
    files_scanned = 0

    def _walk(d: Path):
        nonlocal files_scanned
        if len(matches) >= MAX_SEARCH_RESULTS or files_scanned >= MAX_SEARCH_FILES_SCANNED:
            return
        try:
            children = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for child in children:
            if len(matches) >= MAX_SEARCH_RESULTS or files_scanned >= MAX_SEARCH_FILES_SCANNED:
                return
            if child.is_dir():
                if child.name in _SKIP_DIR_NAMES:
                    continue
                _walk(child)
            elif child.is_file():
                if child.suffix.lower() in _BINARY_LIKELY_SUFFIXES:
                    continue
                files_scanned += 1
                try:
                    content = child.read_text(encoding="utf-8", errors="strict")
                except (UnicodeDecodeError, OSError):
                    continue
                rel = child.relative_to(workspace.resolve()).as_posix()
                for lineno, line in enumerate(content.splitlines(), start=1):
                    if query in line:
                        matches.append(f"{rel}:{lineno}: {line.strip()[:300]}")
                        if len(matches) >= MAX_SEARCH_RESULTS:
                            return

    _walk(workspace)
    result_text = "\n".join(matches) if matches else "(no matches)"
    if len(matches) >= MAX_SEARCH_RESULTS:
        result_text += f"\n... (truncated at {MAX_SEARCH_RESULTS} results)"
    latency = round((time.perf_counter() - t0) * 1000, 2)
    call = RepoToolCall(
        tool_name="search_code", args={"query": query},
        result_summary=f"{len(matches)} matches across {files_scanned} files scanned",
        latency_ms=latency, error=None,
    )
    return result_text, call


def replace_in_file(workspace: Path, path: str, old_text: str, new_text: str) -> tuple[str, RepoToolCall]:
    """Replaces the FIRST (and only permitted) exact, unique occurrence of
    `old_text` with `new_text` in the file at `path`. Deliberately rejects
    both zero and multiple matches -- zero means the model's mental model of
    the file's content is wrong (a guessed edit would silently do nothing
    useful or corrupt the wrong location); multiple means the edit's target
    is ambiguous (the model must supply more surrounding context to pin down
    exactly one location), never resolved by picking "the first" as a
    silent guess. `args` records only hashes/lengths of old_text/new_text,
    never the full bodies (same discipline as result_summary elsewhere in
    this module -- these can be large)."""
    t0 = time.perf_counter()
    args_meta = {
        "path": path,
        "old_text_sha256": hashlib.sha256(old_text.encode("utf-8")).hexdigest(),
        "old_text_len": len(old_text),
        "new_text_sha256": hashlib.sha256(new_text.encode("utf-8")).hexdigest(),
        "new_text_len": len(new_text),
    }
    target = _safe_join(workspace, path)
    if target is None:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return "ERROR: path escapes repository root", RepoToolCall(
            tool_name="replace_in_file", args=args_meta, result_summary="rejected: path escapes repository root",
            latency_ms=latency, error="path_escape",
        )
    if not target.exists() or not target.is_file():
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR: file not found: {path}", RepoToolCall(
            tool_name="replace_in_file", args=args_meta, result_summary=f"not found: {path}",
            latency_ms=latency, error="not_found",
        )
    try:
        raw = target.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR reading file: {exc}", RepoToolCall(
            tool_name="replace_in_file", args=args_meta, result_summary=f"read error: {exc}",
            latency_ms=latency, error=str(exc),
        )

    count = text.count(old_text)
    if count == 0:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return (
            f"ERROR: old_text not found in {path} -- re-read the file and supply the exact existing text",
            RepoToolCall(
                tool_name="replace_in_file", args=args_meta, result_summary="old_text not found (0 matches)",
                latency_ms=latency, error="no_match",
            ),
        )
    if count > 1:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return (
            f"ERROR: old_text matches {count} locations in {path} -- supply more surrounding context to make it unique",
            RepoToolCall(
                tool_name="replace_in_file", args=args_meta, result_summary=f"old_text ambiguous ({count} matches)",
                latency_ms=latency, error="ambiguous_match",
            ),
        )

    new_content = text.replace(old_text, new_text, 1)
    try:
        target.write_text(new_content, encoding="utf-8", newline="\n")
    except OSError as exc:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR writing file: {exc}", RepoToolCall(
            tool_name="replace_in_file", args=args_meta, result_summary=f"write error: {exc}",
            latency_ms=latency, error=str(exc),
        )

    file_sha256 = hashlib.sha256(new_content.encode("utf-8")).hexdigest()
    latency = round((time.perf_counter() - t0) * 1000, 2)
    call = RepoToolCall(
        tool_name="replace_in_file", args=args_meta, result_summary=f"replaced 1 occurrence in {path}",
        latency_ms=latency, error=None, file_sha256_after=file_sha256,
    )
    return f"OK: replaced text in {path}", call


def create_file(workspace: Path, path: str, content: str) -> tuple[str, RepoToolCall]:
    """Creates a NEW file at `path` with `content`. Deliberately refuses to
    overwrite an existing file -- use replace_in_file for that, so a
    create_file call can never silently destroy content the model didn't
    intend to touch."""
    t0 = time.perf_counter()
    args_meta = {
        "path": path,
        "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "content_len": len(content),
    }
    target = _safe_join(workspace, path)
    if target is None:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return "ERROR: path escapes repository root", RepoToolCall(
            tool_name="create_file", args=args_meta, result_summary="rejected: path escapes repository root",
            latency_ms=latency, error="path_escape",
        )
    if target.exists():
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return (
            f"ERROR: {path} already exists -- use replace_in_file to modify an existing file",
            RepoToolCall(
                tool_name="create_file", args=args_meta, result_summary=f"already exists: {path}",
                latency_ms=latency, error="already_exists",
            ),
        )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    except OSError as exc:
        latency = round((time.perf_counter() - t0) * 1000, 2)
        return f"ERROR creating file: {exc}", RepoToolCall(
            tool_name="create_file", args=args_meta, result_summary=f"write error: {exc}",
            latency_ms=latency, error=str(exc),
        )

    file_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    latency = round((time.perf_counter() - t0) * 1000, 2)
    call = RepoToolCall(
        tool_name="create_file", args=args_meta, result_summary=f"created {path} ({len(content)} bytes)",
        latency_ms=latency, error=None, file_sha256_after=file_sha256,
    )
    return f"OK: created {path}", call


# --------------------------------------------------------------------- tool schemas (Anthropic tool-use format)
TOOL_SCHEMAS = [
    {
        "name": "list_tree",
        "description": "List files and directories under a path in the repository (relative to repo root). Use '.' for the repository root.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path relative to repo root, e.g. '.' or 'src/main/java'."}},
            "required": ["path"],
        },
    },
    {
        "name": "read_file",
        "description": "Read a file's content (line-numbered) from the repository, relative to repo root.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "File path relative to repo root."}},
            "required": ["path"],
        },
    },
    {
        "name": "search_code",
        "description": "Search for a plain-text substring across all text files in the repository. Returns matching 'path:line: text' entries.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Substring to search for."}},
            "required": ["query"],
        },
    },
    {
        "name": "replace_in_file",
        "description": (
            "Replace an existing, EXACT, UNIQUE occurrence of old_text with new_text in a file. old_text must "
            "match the real file content exactly (read the file first) and must occur exactly once -- include "
            "enough surrounding lines to make it unique if needed. This is how you make code changes; there is "
            "no other way to modify an existing file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to repo root."},
                "old_text": {"type": "string", "description": "The exact existing text to replace (must match exactly, must be unique in the file)."},
                "new_text": {"type": "string", "description": "The text to replace it with."},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "create_file",
        "description": "Create a brand-new file with the given content. Fails if the file already exists -- use replace_in_file to modify an existing file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to repo root for the new file."},
                "content": {"type": "string", "description": "Full content of the new file."},
            },
            "required": ["path", "content"],
        },
    },
]

DISPATCH = {
    "list_tree": list_tree,
    "read_file": read_file,
    "search_code": search_code,
    "replace_in_file": replace_in_file,
    "create_file": create_file,
}

EDIT_TOOL_NAMES = {"replace_in_file", "create_file"}


def execute_tool(workspace: Path, tool_name: str, tool_args: dict) -> tuple[str, RepoToolCall]:
    """Single dispatch point every agentic loop call site uses -- guarantees
    every arm's coder/coder_revision routes through the SAME five functions
    with the SAME limits, never a bespoke per-arm variant."""
    fn = DISPATCH.get(tool_name)
    if fn is None:
        return f"ERROR: unknown tool {tool_name}", RepoToolCall(
            tool_name="list_tree", args=tool_args, result_summary=f"unknown tool requested: {tool_name}",
            latency_ms=0.0, error="unknown_tool",
        )
    if tool_name == "search_code":
        return fn(workspace, tool_args.get("query", ""))
    if tool_name == "replace_in_file":
        return fn(workspace, tool_args.get("path", ""), tool_args.get("old_text", ""), tool_args.get("new_text", ""))
    if tool_name == "create_file":
        return fn(workspace, tool_args.get("path", ""), tool_args.get("content", ""))
    return fn(workspace, tool_args.get("path", "."))


# --------------------------------------------------------------------- Phase 2F, Task 8 -- repository-interaction telemetry
def summarize_tool_calls(tool_calls: list[RepoToolCall]) -> dict:
    """Phase 2F, Task 8 -- non-scoring telemetry summarizing one stage's (or,
    if concatenated by the caller, one run's) repo-tool usage. Deliberately
    NEVER read by any scoring path (evaluators/requirement_recovery.py,
    evaluators/plan_coverage.py, evaluators/test_executor.py) -- exists so a
    later analysis pass can ask "did adding a stage reduce or increase
    repository-interaction cost" without re-deriving it from raw tool_calls
    each time."""
    files_inspected = {tc.args.get("path") for tc in tool_calls if tc.tool_name == "read_file" and tc.args.get("path")}
    files_edited = {
        tc.args.get("path") for tc in tool_calls
        if tc.tool_name in EDIT_TOOL_NAMES and tc.args.get("path") and tc.error is None
    }
    source_bytes_inspected = sum(
        tc.args.get("_read_bytes", 0) for tc in tool_calls if tc.tool_name == "read_file"
    )
    by_tool = {name: 0 for name in DISPATCH}
    latency_by_tool = {name: 0.0 for name in DISPATCH}
    for tc in tool_calls:
        by_tool[tc.tool_name] = by_tool.get(tc.tool_name, 0) + 1
        latency_by_tool[tc.tool_name] = round(latency_by_tool.get(tc.tool_name, 0.0) + tc.latency_ms, 2)
    return {
        "list_tree_calls": by_tool.get("list_tree", 0),
        "read_file_calls": by_tool.get("read_file", 0),
        "search_code_calls": by_tool.get("search_code", 0),
        "edit_calls": by_tool.get("replace_in_file", 0) + by_tool.get("create_file", 0),
        "replace_in_file_calls": by_tool.get("replace_in_file", 0),
        "create_file_calls": by_tool.get("create_file", 0),
        "files_inspected": sorted(files_inspected),
        "files_inspected_count": len(files_inspected),
        "files_edited": sorted(files_edited),
        "files_edited_count": len(files_edited),
        "source_bytes_inspected": source_bytes_inspected,
        "total_repo_tool_calls": len(tool_calls),
        "total_repo_tool_latency_ms": round(sum(tc.latency_ms for tc in tool_calls), 2),
        "latency_ms_by_tool": latency_by_tool,
    }
