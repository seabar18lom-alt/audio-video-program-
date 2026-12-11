"""Read-only dependency checks; does not download models or run inference."""
import importlib.metadata
import shutil
import sys
print('Python:', sys.version)
for package in ('PySide6', 'stable-ts', 'torch', 'demucs'):
    try: print(package, importlib.metadata.version(package))
    except importlib.metadata.PackageNotFoundError: print(package, 'not installed')
print('FFmpeg:', shutil.which('ffmpeg') or 'not on PATH')
try:
    import torch
    print('CUDA available:', torch.cuda.is_available())
    if torch.cuda.is_available(): print('GPU:', torch.cuda.get_device_name(0))
except Exception as exc: print('Torch check:', exc)
print('This is a dependency check, NOT end-to-end alignment validation.')
