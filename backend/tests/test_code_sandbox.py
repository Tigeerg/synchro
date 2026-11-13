from __future__ import annotations

from app.services.code_sandbox import SandboxLimits, run_python


def test_run_python_returns_stdout_and_ok() -> None:
    result = run_python("print('hello из песочницы')")
    assert result["status"] == "ok"
    assert result["exit_code"] == 0
    assert "hello из песочницы" in result["stdout"]


def test_run_python_reports_traceback_on_error() -> None:
    result = run_python("raise ValueError('boom')")
    assert result["status"] == "failed"
    assert result["exit_code"] != 0
    assert "ValueError" in result["stderr"]
    assert "boom" in result["stderr"]


def test_run_python_math_works() -> None:
    result = run_python("print(sum(range(10)))")
    assert result["status"] == "ok"
    assert result["stdout"].strip() == "45"


def test_run_python_timeout_kills_the_child() -> None:
    result = run_python("import time; time.sleep(5)", SandboxLimits(timeout_seconds=1))
    assert result["status"] == "timeout"
    assert result["timed_out"] is True


def test_run_python_does_not_inherit_secrets() -> None:
    # The sandbox scrubs SYNCHRO_/token env vars; a script cannot read them.
    code = (
        "import os\n"
        "print(os.environ.get('SYNCHRO_SECRETS_KEY', 'none'))\n"
        "print(os.environ.get('SYNCHRO_AI_API_KEY', 'none'))\n"
    )
    result = run_python(code)
    assert result["status"] == "ok"
    assert result["stdout"].split() == ["none", "none"]


def test_run_python_rejects_oversized_source() -> None:
    result = run_python("x = 1\n" * 10000)
    assert result["status"] == "failed"
    assert "лимит" in result["stderr"] or "размер" in result["stderr"]


def test_run_python_truncates_huge_output() -> None:
    result = run_python("print('A' * 100000)")
    assert result["status"] == "ok"
    assert result["truncated"] is True
    assert len(result["stdout"]) <= 16 * 1024


def test_run_python_uses_remote_runner_when_url_set() -> None:
    # When a runner URL is configured, code is sent there instead of run locally.
    from unittest.mock import patch

    payload = {
        "status": "ok",
        "exit_code": 0,
        "stdout": "from-runner\n",
        "stderr": "",
        "duration_ms": 3,
        "timed_out": False,
        "truncated": False,
    }

    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return payload

    with patch("httpx.post", return_value=_Resp()) as post:
        result = run_python("print('x')", runner_url="http://sandbox:8090")
    assert result["stdout"] == "from-runner\n"
    assert post.called
    args, kwargs = post.call_args
    assert args[0].endswith("/run")
    assert kwargs["json"]["code"] == "print('x')"


def test_run_python_remote_runner_failure_is_reported() -> None:
    from unittest.mock import patch

    import httpx

    with patch("httpx.post", side_effect=httpx.ConnectError("boom")):
        result = run_python("print('x')", runner_url="http://sandbox:8090")
    assert result["status"] == "failed"
    assert "недоступна" in result["stderr"]
