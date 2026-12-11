"""Frozen entry points must launch MCP workers, never recursively open windows."""
import sys

import pytest

from backend.agent.mcp_manager import _Connection
from desktop import frozen_entry


def test_frozen_python_placeholder_uses_sibling_worker(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Program Files\MailAgentHub\MailAgentHub.exe")
    connection = object.__new__(_Connection)
    assert connection._expand("${PYTHON}") == r"C:\Program Files\MailAgentHub\MailAgentWorker.exe"


def test_source_python_placeholder_preserves_interpreter(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert object.__new__(_Connection)._expand("${PYTHON}") == sys.executable


@pytest.mark.parametrize("module", ["file_archiver", "calendar_ics", "mail_tools"])
def test_worker_dispatch(monkeypatch, module):
    monkeypatch.setattr(sys, "argv", ["MailAgentWorker.exe", "-m", f"mcp_servers.{module}"])
    monkeypatch.setattr(frozen_entry.multiprocessing, "freeze_support", lambda: None)
    calls = []
    monkeypatch.setattr(frozen_entry.runpy, "run_module", lambda *a, **kw: calls.append((a, kw)))
    assert frozen_entry.main() == 0
    assert calls == [((f"mcp_servers.{module}",), {"run_name": "__main__"})]


@pytest.mark.parametrize("args", [["-m"], ["-m", "os"], ["-m", "mcp_servers.mail_tools", "extra"]])
def test_worker_rejects_unsupported_modules(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["MailAgentWorker.exe", *args])
    monkeypatch.setattr(frozen_entry.multiprocessing, "freeze_support", lambda: None)
    with pytest.raises(SystemExit, match="Only bundled MCP modules"):
        frozen_entry.main()
