# SnipasteClone

A lightweight, native Windows desktop screenshot, floating pin-to-screen, and local offline OCR region translator built with **Python 3.12**, **PySide6**, and **RapidOCR (ONNX Runtime)**.

## Features
- **`F1` Region Screenshot**: Fast multi-monitor capture with precision selection.
- **`F3` Floating Pin**: Pin any captured region or clipboard image on top of all windows with scroll zoom and opacity controls.
- **`Ctrl + G` Offline OCR & Region Translation**: Local ONNX-based OCR inference without uploading screenshots to third-party servers.
- **Single-Instance Tray App**: Starts minimized to system tray with zero background bloat.

## Tech Stack
- Python 3.12 · PySide6 6.12 · RapidOCR (ONNX Runtime) · OpenCV · Pillow · PyInstaller

## Run from Source
```bash
pip install -r requirements.txt
python app/main.py
```
