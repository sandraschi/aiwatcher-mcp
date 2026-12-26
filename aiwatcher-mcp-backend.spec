import sys, os
site_pkgs = os.path.abspath(".venv/Lib/site-packages")
if site_pkgs not in sys.path:
    sys.path.insert(0, site_pkgs)

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

pkg_name = "aiwatcher_mcp"

datas = [
    ("src/aiwatcher_mcp", "aiwatcher_mcp"),
    # Read by the help topics
    ("docs/FLEET_PIPELINE.md", "docs"),
    ("docs/IDE_HOST_SIGNAL_BUNDLE.md", "docs"),
]
datas += collect_data_files("prefab_ui")
for pkg in (
    "fastmcp",
    "mcp",
    "prefab-ui",
    "email-validator",
    "fastapi",
    "uvicorn",
    "pydantic",
    "starlette",
    "httpx",
):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

hiddenimports = [
    "_strptime",
    "_datetime",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "aiwatcher_mcp.server",
    "aiwatcher_mcp.api",
    # FastMCP chain + 3.4+ JWT + frozen-mcp bootstrap (TAURI_PRODUCTION_PITFALLS sec E)
    "cachetools",
    "joserfc",
    "joserfc.jwk",
    "joserfc.jwt",
    "mcp.types",
]
try:
    from PyInstaller.utils.hooks import collect_submodules

    hiddenimports += collect_submodules("key_value")
    hiddenimports += collect_submodules("aiwatcher_mcp")
except Exception:
    pass

a = Analysis(
    ["run_server.py"],
    pathex=["src", site_pkgs],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pandas", "scipy", "torch", "tensorflow"],
    noarchive=True,  # MANDATORY: PYZ importer breaks stdlib (difflib/statistics/pydoc) in onefile
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="aiwatcher-mcp-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
