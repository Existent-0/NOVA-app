# PyInstaller runtime hook. faster-whisper imports PyAV (FFmpeg) at the top of its audio
# module, but only uses it to read sound files, and NOVA always hands it audio
# that's already in memory. The build leaves PyAV out (about 68 MB), so an empty stand-in
# lets that import succeed.
import sys
import types

sys.modules.setdefault("av", types.ModuleType("av"))
