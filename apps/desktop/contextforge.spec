# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building ContextForge macOS (.app/.dmg) and Windows (.exe) desktop installers."""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent.parent

datas = [
    (str(ROOT / "apps" / "web"), "apps/web"),
    (str(ROOT / "llms.txt"), "."),
]

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "fastapi",
    "starlette",
    "pydantic",
    "pypdf",
    "docx",
    "openpyxl",
    "pptx",
    "bs4",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "yaml",
    "PIL",
    "sqlite3",
]

a = Analysis(
    [str(ROOT / "apps" / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas"],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries if sys.platform == "win32" else [],
    a.zipfiles if sys.platform == "win32" else [],
    a.datas if sys.platform == "win32" else [],
    name="ContextForge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)

if sys.platform == "darwin":
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=True,
        name="ContextForge",
    )
    app = BUNDLE(
        coll,
        name="ContextForge.app",
        bundle_identifier="io.github.waterdolphinkiller.contextforge",
        info_plist={
            "CFBundleShortVersionString": "3.7.0",
            "CFBundleVersion": "3.7.0",
            "NSHighResolutionCapable": True,
        },
    )
