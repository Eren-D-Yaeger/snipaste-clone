# 浮帧 PinFrame (PinFrame)

A lightweight, native Windows desktop screenshot, floating pin-to-screen, and local RapidOCR region translator built with **Python 3.12**, **PySide6**, and **RapidOCR (ONNX Runtime)**.

## Features
- **`F1` Region Screenshot**: Fast multi-monitor capture with precision selection and 8 annotation tools.
- **`F3` Floating Pin**: Pin any captured region or clipboard image on top of all windows with scroll zoom, rotation/flip, and opacity controls.
- **`Ctrl + G` Local OCR & Region Translation**: Local ONNX-based RapidOCR text detection with region translation overlay.
- **Single-Instance Tray App**: Starts minimized to system tray (`--minimized`) with zero background bloat and automatic legacy config migration.

## Tech Stack
- Python 3.12 · PySide6 6.12 · RapidOCR (ONNX Runtime) · OpenCV · Pillow · PyInstaller

## Run from Source
```bash
pip install -r requirements.txt
python app/main.py
```

## Build Portable Package
```bat
cd app
build-trim.bat
```
