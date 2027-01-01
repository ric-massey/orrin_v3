# think/sandbox_runner.py
from __future__ import annotations
from brain.core.runtime_log import get_logger
import subprocess, tempfile, os, shutil
from typing import Dict, Any
from brain.utils.failure_counter import record_failure
_log = get_logger(__name__)

def run_python(code: str, timeout: float = 5.0, cwd: str | None = None) -> Dict[str, Any]:
    """
    Execute untrusted Python in a *separate* process with -I (isolated) & -S (no site),
    returning {"ok": bool, "stdout": str, "stderr": str, "returncode": int}.

    The script file always lives in a scratch folder, never in `cwd`: during a life
    scripts/orrin_run_lock.sh makes the source tree read-only. `cwd` only sets where
    the script runs, and defaults to that same scratch folder.
    """
    if not isinstance(code, str):
        return {"ok": False, "stdout": "", "stderr": "code must be str", "returncode": -1}

    # Embedded CPython when frozen (§10.2 / I1); sys.executable in a dev checkout.
    from brain.utils.runtime_python import interpreter as _interp
    py = _interp()
    env = {"PYTHONIOENCODING": "utf-8"}  # no secrets

    _tmp_dir = tempfile.mkdtemp(prefix="orrin_sbx_")
    work = cwd or _tmp_dir

    # Write code to a temp file to avoid shell quoting issues
    with tempfile.NamedTemporaryFile("w", suffix=".py", dir=_tmp_dir, delete=False) as f:
        f.write(code)
        path = f.name

    try:
        proc = subprocess.run(
            [py, "-I", "-S", path],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": proc.returncode == 0,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "stderr": "timeout", "returncode": -9}
    except (OSError, ValueError) as e:  # intentional: subprocess launch failed → error result
        return {"ok": False, "stdout": "", "stderr": str(e), "returncode": -2}
    finally:
        try:
            os.unlink(path)
        except Exception as _e:
            record_failure("sandbox_runner.run_python", _e)
        try:
            shutil.rmtree(_tmp_dir, ignore_errors=True)
        except Exception as _e:
            record_failure("sandbox_runner.run_python.2", _e)
