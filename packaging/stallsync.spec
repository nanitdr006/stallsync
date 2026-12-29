# PyInstaller recipe for DearMoments.exe (run through packaging/build.ps1).
# -*- mode: python -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("pyftpdlib")
    + collect_submodules("pystray")
    + ["win32timezone", "PIL._tkinter_finder", "stallsync.tls", "stallsync.designs", "stallsync.poster", "stallsync.internet", "stallsync.pdfsheet", "stallsync.portrait", "stallsync.remote"]
)
datas = [(str(ROOT / "web"), "web"), (str(ROOT / "templates"), "templates"),
         (str(ROOT / "config.example.yaml"), "."), (str(ROOT / "models"), "models")]
datas += collect_data_files("cv2", subdir="data")
try:
    datas += collect_data_files("pillow_heif")
    hidden += collect_submodules("pillow_heif")
except Exception:
    pass

a = Analysis([str(ROOT / "run_stallsync.py")], pathex=[str(ROOT)], datas=datas,
             hiddenimports=hidden, excludes=["tkinter", "matplotlib", "pytest"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="DearMoments",
          console=False, icon=str(ROOT / "build" / "stallsync.ico"),
          version=str(ROOT / "build" / "version_info.txt"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="DearMoments")
