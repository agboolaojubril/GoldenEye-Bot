from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).resolve().parent
entry = root / "desktop" / "launcher.py"
dist = root / "frontend" / "dist"

datas = []
if (root / ".env.example").is_file():
    datas.append((str(root / ".env.example"), "."))
if dist.is_dir():
    datas.append((str(dist), "frontend/dist"))

numpy_datas, numpy_binaries, numpy_hidden = collect_all("numpy")
datas += numpy_datas
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.lifespan.on",
    "backend.api.app",
    "fastapi.staticfiles",
    "sqlalchemy.dialects.sqlite.pysqlite",
    "MetaTrader5",
    "httpx",
    "numpy._core.multiarray",
    "numpy.core.multiarray",
] + numpy_hidden

analysis = Analysis(
    [str(entry)],
    pathex=[str(root)],
    binaries=numpy_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="GoldenEye",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GoldenEye",
)
