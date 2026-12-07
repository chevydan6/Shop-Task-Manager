# Build this on each target operating system.
from PyInstaller.utils.hooks import collect_data_files

analysis = Analysis(
    ["launcher.py"],
    pathex=["."],
    datas=collect_data_files("tzdata"),
    hiddenimports=["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"],
    excludes=["PySide6.QtNetwork"],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="ShopTaskManager",
    console=False,
)
coll = COLLECT(exe, analysis.binaries, analysis.datas, name="ShopTaskManager")
