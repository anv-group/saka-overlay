# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

datas = [
    ("assets", "assets"),
    ("kamus_lengkap.txt", "."),
    ("kamus_kbbi.txt", "."),
    ("kamus_contek.txt", "."),
    ("config.default.json", "."),
]
datas += collect_data_files("rapidocr_onnxruntime")

excludes = [
    "PySide6.QtQuick",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtSql",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtDBus",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtPdf",
    "tkinter",
    "pytest",
    "unittest",
    "torch",
    "torchvision",
    "torchaudio",
    "IPython",
    "jedi",
    "parso",
    "pygments",
    "matplotlib",
    "pandas",
    "scipy",
    "botocore",
    "boto3",
    "lxml",
    "cryptography",
    "notebook",
    "jupyter",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "rapidocr_onnxruntime",
        "onnxruntime",
        "keyboard",
        "mss",
        "websockets",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Pangkas DLL FFmpeg OpenCV & plugin Qt yang tidak dipakai
_DROP_BIN_SUBSTRINGS = (
    "opencv_videoio_ffmpeg",
    "qt6quick",
    "qt6qml",
    "qt6designer",
    "qt6help",
    "qt6sql",
    "qt6opengl",
    "qt6printsupport",
    "qt6test",
    "qt6svg",
    "sqldrivers",
    "qmltooling",
    "pyside6/translations",
    "ch_ppocr_mobile_v2.0_cls_infer.onnx",
    "imageformats/qtiff",
    "imageformats/qwebp",
    "imageformats/qgif",
    "imageformats/qtga",
    "imageformats/qwbmp",
    "imageformats/qpdf",
    "imageformats/qsvg",
)

def _keep_entry(entry):
    name_low = entry[0].replace("\\", "/").lower()
    return not any(tok in name_low for tok in _DROP_BIN_SUBSTRINGS)

a.binaries = [b for b in a.binaries if _keep_entry(b)]
a.datas = [d for d in a.datas if _keep_entry(d)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SAKA-Overlay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/logo.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SAKA-Overlay",
)
