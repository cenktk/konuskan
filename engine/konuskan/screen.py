"""Screen vision (P1 step 5, DECISIONS 23, 32): one frame of the main display as JPEG bytes, kept in memory only."""
import ctypes
import io
import sys

MAX_SIDE = 1568  # larger images are downscaled by the API anyway


def permitted() -> bool:
    """macOS without Screen Recording permission returns only the wallpaper, silently; check first.
    Asking also registers the app in System Settings (one system prompt the first time)."""
    if sys.platform != "darwin":
        return True
    cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    return bool(cg.CGPreflightScreenCaptureAccess()) or bool(cg.CGRequestScreenCaptureAccess())


def grab_jpeg() -> bytes:
    import mss
    from PIL import Image
    with mss.MSS() as s:
        shot = s.grab(s.monitors[1])  # shortcut: main display only; add a picker if users ask for others
    im = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return buf.getvalue()
