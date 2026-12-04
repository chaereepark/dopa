"""Headless `claude -p` runs that call claude.ai connector tools.

The model only issues the calls; we keep the raw tool results from the stream-json event log, so nothing the
model writes is used as data.
"""
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class ClaudeError(RuntimeError):
    pass


@dataclass
class Run:
    calls: list = field(default_factory=list)   # [(tool_name, input, result (dict or text), is_error)]
    text: str = ""                              # final assistant text
    cost_usd: float = 0.0
    session_id: str | None = None
    error: str | None = None


def binary(cfg: dict) -> list[str]:
    """argv prefix for the claude CLI. An npm `claude.cmd` shim on Windows is bypassed (cmd.exe would mangle
    quotes and <> in arguments) by running its node script directly."""
    b = cfg.get("claude_bin") or shutil.which("claude")
    if not b:
        raise ClaudeError("claude CLI not found on PATH")
    if b.lower().endswith((".cmd", ".bat")):
        js = Path(b).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
        node = shutil.which("node")
        if js.exists() and node:
            return [node, str(js)]
    return [b]


def _env(cfg: dict) -> dict:
    """Environment for a run: the mode's own Claude login when it has one (personal account at home)."""
    env = {**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    if cfg.get("claude_config_dir"):
        env["CLAUDE_CONFIG_DIR"] = cfg["claude_config_dir"]
    return env


def _run(cmd: list[str], prompt: str, timeout: int, **kw) -> subprocess.CompletedProcess:
    """The prompt goes on stdin: no argv length limit (Windows ~32k) and no shell quoting."""
    try:
        return subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              timeout=timeout, check=False, **kw)
    except subprocess.TimeoutExpired as e:
        raise ClaudeError(f"timed out after {timeout}s") from e


def _content_text(c) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


def parse_stream(lines, strict: bool = True) -> Run:
    run, names = Run(), {}
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        msg = ev.get("message") or {}
        if t == "assistant":
            for c in msg.get("content") or []:
                if c.get("type") == "tool_use":
                    names[c["id"]] = (c.get("name", ""), c.get("input") or {})
                elif c.get("type") == "text":
                    run.text = c.get("text", "")
        elif t == "user":
            content = msg.get("content") if isinstance(msg.get("content"), list) else []
            tur = ev.get("tool_use_result")
            for c in content:
                if c.get("type") == "tool_result" and c.get("tool_use_id") in names:
                    name, inp = names[c["tool_use_id"]]
                    # Large results reach the model only as a pointer to a spill file; the full data is in
                    # structuredContent, which stream-json carries even then.
                    data = tur.get("structuredContent") if isinstance(tur, dict) else None
                    if data is None:
                        data = _content_text(c.get("content"))
                    run.calls.append((name, inp, data, bool(c.get("is_error"))))
        elif t == "result":
            run.cost_usd = float(ev.get("total_cost_usd") or 0)
            run.session_id = ev.get("session_id")
            if ev.get("is_error"):
                run.error = str(ev.get("result") or ev.get("subtype") or "claude run failed")[:300]
                if strict:
                    raise ClaudeError(run.error)
            if ev.get("result"):
                run.text = ev["result"]
    return run


BUILTINS = "Read,Bash,Grep,Glob,Edit,Write,NotebookEdit,WebFetch,WebSearch,Agent,Task,TodoWrite,Skill"
SPILL = re.compile(r"Output has been saved to (\S+?\.txt)")
NO_FILES = ("\nDo not read any file, even when a result says it was saved to one; the caller reads it. "
            "Do not summarise results.")


def _unspill(run: Run, keep: list, projects: Path | None = None):
    """Results too big for the model's context are saved to a file and the model sees a pointer; read the file.
    Only files of this run's own session count: the phrase may also appear inside a fetched message."""
    for i, (name, inp, data, err) in enumerate(run.calls):
        if isinstance(data, str) and (m := SPILL.search(data)):
            p = Path(m.group(1))
            if projects is not None and not (run.session_id and run.session_id in p.parts
                                             and p.resolve().is_relative_to(projects.resolve())):
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except OSError as e:
                raise ClaudeError(f"{name}: spilled result missing ({p})") from e
            keep.append(p)
            run.calls[i] = (name, inp, text, err)


def _cleanup(run: Run, spilled: list, projects: Path):
    """Delete the transcript and spill files of our own headless run (they only exist so spills can be read)."""
    if not run.session_id:
        return
    for jl in projects.glob(f"*/{run.session_id}.jsonl"):
        jl.unlink(missing_ok=True)
        shutil.rmtree(jl.with_suffix(""), ignore_errors=True)


def run_dir() -> Path:
    from . import config  # noqa: PLC0415
    d = config.state_dir() / "claude-run"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_tools(cfg: dict, prompt: str, tools: list[str], model: str | None = None, timeout: int = 300) -> Run:
    """One headless run allowed only `tools`. Raises ClaudeError on failure.

    Results above a small token cap are spilled to a file (only with session persistence, hence a dedicated cwd
    whose transcripts we delete): the model's context stays small and we read the full result ourselves.
    """
    cmd = [*binary(cfg), "-p", "--model", model or cfg["models"]["fetch"], "--output-format", "stream-json",
           "--verbose", "--setting-sources", "", "--allowedTools", ",".join(tools), "--disallowedTools", BUILTINS]
    env = {**_env(cfg), "MAX_MCP_OUTPUT_TOKENS": "2000"}
    projects = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    p = _run(cmd, prompt + NO_FILES, timeout, env=env, cwd=run_dir())
    run = parse_stream(p.stdout.splitlines(), strict=False)
    spilled: list = []
    try:
        _unspill(run, spilled, projects)
    finally:
        _cleanup(run, spilled, projects)
    if run.error and not run.calls:
        raise ClaudeError(run.error)
    if p.returncode != 0 and not run.calls:
        raise ClaudeError((p.stderr or p.stdout).strip()[-300:] or f"exit {p.returncode}")
    return run


def results(run: Run, tool: str) -> list[dict]:
    """[(input, parsed result)] of every call to `tool` (suffix match on the MCP name); any failed call raises."""
    out = []
    for name, inp, data, err in run.calls:
        if not name.endswith(tool):
            continue
        if err:
            raise ClaudeError(f"{tool} failed: {str(data)[:200]}")
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                raise ClaudeError(f"{tool} returned non-JSON: {data[:200]}") from e
        out.append((inp, data))
    return out


def run_text(cfg: dict, prompt: str, model: str | None = None, timeout: int = 300) -> Run:
    """A run with no tools at all; the answer is in Run.text."""
    cmd = [*binary(cfg), "-p", "--model", model or cfg["models"]["suggest"], "--output-format", "stream-json",
           "--verbose", "--no-session-persistence", "--setting-sources", "", "--tools", ""]
    p = _run(cmd, prompt, timeout, cwd=run_dir(), env=_env(cfg))
    run = parse_stream(p.stdout.splitlines())
    if p.returncode != 0:
        raise ClaudeError((p.stderr or p.stdout).strip()[-300:] or f"exit {p.returncode}")
    return run


def json_block(text: str):
    """The first JSON array/object in a model answer (it may wrap it in a code fence)."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m.group(1) if m else text
    start = min((i for i in (body.find("["), body.find("{")) if i >= 0), default=-1)
    if start < 0:
        raise ClaudeError("no JSON in answer")
    return json.JSONDecoder().raw_decode(body[start:])[0]
