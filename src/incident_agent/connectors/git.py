"""Fixed Git argv and read commands against an operator-selected repository."""

import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic

from ..gateway import Connector, GitInput, ReadOperation, ToolOutput


def git_history(repo: Path) -> Connector:
    """Expose read-only log, show, diff, blame, and fixed-string grep."""
    root = repo.resolve()
    executable = shutil.which("git")
    environment = {
        "PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1", "GIT_ATTR_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "", "GIT_PROTOCOL_FROM_USER": "0",
    }

    def read(params: GitInput, deadline: float) -> ToolOutput:
        if not executable:
            raise FileNotFoundError("Git is unavailable")
        if not ((root / ".git").exists() or ((root / "HEAD").is_file() and (root / "objects").is_dir())):
            raise ValueError("Configured Git path must identify a repository root")
        path = [params.path] if params.path else []
        diff_options = ["--no-ext-diff", "--no-textconv", "--no-renames"]
        if params.action == "log":
            command = ["log", "-n", "8", "--no-notes", "--no-show-signature",
                       "--format=%H%x1f%aI%x1f%B%x1e", params.revision, "--", *path]
        elif params.action == "show":
            command = ["show", "--no-notes", "--no-show-signature",
                       *diff_options, params.revision, "--", *path]
        elif params.action == "diff":
            command = ["diff", *diff_options, params.base, params.revision, "--", *path]
        elif params.action == "blame":
            command = ["blame", "--no-textconv", "--line-porcelain", params.revision, "--", *path]
        else:
            command = ["grep", "--no-textconv", "-n", "-F", "-I", "-e", params.query,
                       params.revision, "--", *path]
        argv = [
            executable, "--no-pager", "--literal-pathspecs", "-C", str(root),
            "-c", "protocol.allow=never", "-c", "core.fsmonitor=false",
            "-c", "core.hooksPath=/dev/null", "-c", "log.showSignature=false",
            "-c", "core.pager=cat", *command,
        ]
        result = subprocess.run(argv, env=environment, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=max(.001, deadline - monotonic()), check=False)
        if params.action == "grep" and result.returncode == 1:
            return ToolOutput(note="No commit content matched the search")
        result.check_returncode()
        output = result.stdout[:120_000].decode("utf-8", "ignore")
        if params.action == "log":
            records = []
            for item in output.split("\x1e"):
                parts = item.strip().split("\x1f", 2)
                if len(parts) == 3:
                    revision, timestamp, message = parts
                    records.append({"revision": revision, "timestamp": timestamp,
                                    "message": message[:5000], "event_kind": "change"})
        else:
            records = [{"message": output[start:start + 5000], "revision": params.revision}
                       for start in range(0, min(len(output), 50_000), 5000)]
        return ToolOutput(records=records)

    return Connector("git_history", "Read configured Git history using log, show, diff, blame, or grep",
                     "git", ReadOperation.GIT, read)
