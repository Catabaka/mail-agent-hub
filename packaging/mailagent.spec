from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

root = Path(SPECPATH).parent
datas = [
    (str(root / "frontend/dist"), "frontend/dist"),
    (str(root / "fixtures/demo"), "fixtures/demo"),
    (str(root / "contracts/mcp_config.example.json"), "contracts"),
    (str(root / "contracts/schema.sql"), "contracts"),
]
for package in ("mcp", "pywebview"):
    datas += copy_metadata(package)
a = Analysis(
    [str(root / "desktop/frozen_entry.py")], pathex=[str(root)],
    datas=datas, binaries=[],
    hiddenimports=collect_submodules("backend") + collect_submodules("mcp_servers")
    + ["uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on"],
    excludes=["pytest", "hypothesis", "tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
desktop = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="MailAgentHub",
    console=False, upx=False, icon=str(root / "packaging/mailagent.ico"),
)
worker = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MailAgentWorker", console=True, upx=False)
coll = COLLECT(desktop, worker, a.binaries, a.datas, name="MailAgentHub", upx=False)
