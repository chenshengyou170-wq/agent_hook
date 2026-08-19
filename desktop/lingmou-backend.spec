from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


root = Path(SPECPATH).resolve().parent
datas = [
    (source, destination)
    for source, destination in collect_data_files("codexscope")
    if not source.endswith(".bak")
]
hiddenimports = sorted(
    set(
        [
            "codexscope.monitor",
            "codexscope.workbench_cmd",
            "codexscope.workbench_controller",
            "codexscope.workbench_server",
            "codexscope.workbench_store",
        ]
        + collect_submodules("uvicorn")
        + collect_submodules("websockets")
    )
)

a = Analysis(
    [str(root / "desktop" / "backend_entry.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "codexscope.hidden_token_estimator",
        "codexscope.palace_lite",
        "codexscope.palace_rt",
        "joblib",
        "numpy",
        "regex",
        "scipy",
        "sklearn",
        "tiktoken",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="lingmou-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="lingmou-backend",
)
