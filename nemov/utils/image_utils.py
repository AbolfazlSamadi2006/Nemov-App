from collections import OrderedDict
import os
from PyQt6.QtGui import QPixmap, QPainter, QPainterPath, QPen, QColor, QImageReader
from PyQt6.QtCore import Qt, QRectF, QSize

def get_circular_pixmap(source_pixmap: QPixmap, size: int, border_color: str = "#8B0000", border_width: int = 3) -> QPixmap:
    """
    Center-crops a QPixmap into a square and clips it into a perfect anti-aliased circle,
    with an optional elegant dark red border ring.
    """
    if source_pixmap.isNull():
        return source_pixmap

    w, h = source_pixmap.width(), source_pixmap.height()
    min_dim = min(w, h)
    crop_rect = QRectF((w - min_dim) / 2, (h - min_dim) / 2, min_dim, min_dim)
    cropped = source_pixmap.copy(crop_rect.toRect())
    scaled = cropped.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, scaled)
    
    # Draw high quality anti-aliased border ring
    painter.setClipping(False)
    if border_width > 0 and border_color:
        pen = QPen(QColor(border_color))
        pen.setWidth(border_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        offset = border_width / 2.0
        painter.drawEllipse(QRectF(offset, offset, size - border_width, size - border_width))

    painter.end()

    return out


def resolve_image_path(path_str: str) -> str:
    """
    Intelligently resolves an image path whether it is:
    1. A valid absolute path that exists on disk.
    2. A relative path to DATA_DIR, UPLOADS_DIR, or PROFILE_PHOTOS_DIR.
    3. A simple filename (e.g. 'trainer_3223e5d6.jpg') located in any candidate
       data/uploads folder (runtime DATA_DIR, APPDATA_DATA_DIR, installed Programs directory).
    Returns the resolved existing full path as a string, or None if not found.
    """
    if not path_str:
        return None

    path_str = str(path_str).strip()
    if not path_str:
        return None

    import os
    from pathlib import Path
    import config

    p = Path(path_str)
    if p.exists() and p.is_file():
        return str(p.resolve())

    filename = p.name
    candidate_dirs = [
        getattr(config, "BRANDING_DIR", config.DATA_DIR / "branding"),
        config.DATA_DIR / "branding",
        config.APPDATA_DATA_DIR / "branding",
        config.PROFILE_PHOTOS_DIR,
        config.EXERCISE_MEDIA_DIR,
        config.DATA_DIR / "uploads" / "exercise-media",
        config.DATA_DIR / "uploads" / "profile-photos",
        config.DATA_DIR / "uploads",
        config.APPDATA_DATA_DIR / "uploads" / "exercise-media",
        config.APPDATA_DATA_DIR / "uploads" / "profile-photos",
        config.APPDATA_DATA_DIR / "uploads",
        config.UPLOADS_DIR,
        config.BASE_DIR / "resources" / "images",
        config.BASE_DIR / "resources" / "images" / "exercise_thumbnails",
    ]

    import sys
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        candidate_dirs.append(Path(sys._MEIPASS) / "resources" / "images" / "exercise_thumbnails")
        candidate_dirs.append(Path(sys._MEIPASS) / "resources" / "images")

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        installed_nemov = Path(local_app_data) / "Programs" / "Nemov" / "data"
        candidate_dirs.append(installed_nemov / "branding")
        installed_data = installed_nemov / "uploads"
        candidate_dirs.append(installed_data / "exercise-media")
        candidate_dirs.append(installed_data / "profile-photos")
        candidate_dirs.append(installed_data)

    for d in candidate_dirs:
        try:
            cand = d / filename
            if cand.exists() and cand.is_file():
                return str(cand.resolve())
            cand_rel = d.parent / path_str
            if cand_rel.exists() and cand_rel.is_file():
                return str(cand_rel.resolve())
        except Exception:
            pass

    return None


_CIRCULAR_AVATAR_CACHE: OrderedDict = OrderedDict()
_CIRCULAR_AVATAR_CACHE_MAX = 256
_DEFAULT_GENDER_AVATAR_CACHE: dict[tuple[str, int, bool], QPixmap] = {}


def clear_circular_avatar_cache() -> None:
    """Clears the in-memory circular and default gendered avatar pixmap caches."""
    _CIRCULAR_AVATAR_CACHE.clear()
    _DEFAULT_GENDER_AVATAR_CACHE.clear()


def normalize_gender_key(gender: object) -> str:
    """Normalizes gender strings (Persian or English) to 'female' or 'male'."""
    val = str(gender or "").strip().lower()
    if val in {"female", "f", "woman", "خانم", "زن"}:
        return "female"
    return "male"


def get_gender_default_avatar_svg(gender: str = "male", is_dark: bool = True) -> str:
    """Returns Hybrid C+B (athletic portrait + sky-blue/rose-crimson palette) vector SVG markup."""
    g_key = normalize_gender_key(gender)
    if g_key == "female":
        bg_inner, bg_outer = ("#500724", "#1A0611") if is_dark else ("#FFF1F2", "#FECDD3")
        return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <defs>
    <radialGradient id="bg" cx="50%" cy="28%" r="76%">
      <stop offset="0%" stop-color="{bg_inner}"/>
      <stop offset="100%" stop-color="{bg_outer}"/>
    </radialGradient>
    <linearGradient id="suit" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FB7185"/>
      <stop offset="100%" stop-color="#BE123C"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="100" height="100" fill="url(#bg)"/>
  <path d="M62 28 C75 27 79 39 74 53 C71 61 65 64 60 64 C63 54 64 42 59 35 Z" fill="#231426"/>
  <path d="M35.5 41 C34.5 25 41 18.5 50 18.5 C59 18.5 65.5 25 64.5 41 C64.5 49 61.5 55 58 58 L42 58 C38.5 55 35.5 49 35.5 41 Z" fill="#231426"/>
  <rect x="44.5" y="51" width="11" height="18" rx="5" fill="#EABFA7"/>
  <path d="M44.5 53 Q50 59 55.5 53 L55.5 57 Q50 61 44.5 57 Z" fill="#D3A389" fill-opacity="0.5"/>
  <path d="M17 102 C19 77 30 67 43 65 L57 65 C70 67 81 77 83 102 Z" fill="url(#suit)"/>
  <path d="M41.5 65 Q50 77 58.5 65" fill="#EABFA7" stroke="#FECDD3" stroke-width="2.6" stroke-linecap="round"/>
  <path d="M37.5 40 C37.5 28 43 23 50 23 C57 23 62.5 28 62.5 40 C62.5 49.5 57 56 50 56 C43 56 37.5 49.5 37.5 40 Z" fill="#F7D5C0"/>
  <path d="M36.5 37 C38 25 44.5 20.5 51.5 21 C58.5 21.5 63 26.5 63.5 36.5 C59.5 30 54.5 27.5 48.5 28.5 C42.5 29.5 39 32.5 36.5 37 Z" fill="#231426"/>
  <circle cx="63.5" cy="29.5" r="3" fill="#FB7185"/>
</svg>"""

    bg_inner, bg_outer = ("#172554", "#0B1120") if is_dark else ("#EFF6FF", "#BFDBFE")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <defs>
    <radialGradient id="bg" cx="50%" cy="28%" r="76%">
      <stop offset="0%" stop-color="{bg_inner}"/>
      <stop offset="100%" stop-color="{bg_outer}"/>
    </radialGradient>
    <linearGradient id="suit" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="100%" stop-color="#1D4ED8"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="100" height="100" fill="url(#bg)"/>
  <rect x="44" y="53" width="12" height="14" rx="5" fill="#E2B498"/>
  <path d="M44 55 Q50 61 56 55 L56 59 Q50 63 44 59 Z" fill="#CFA083" fill-opacity="0.55"/>
  <path d="M12 102 C14 75 27 66 43 64 L50 75 L57 64 C73 66 86 75 88 102 Z" fill="url(#suit)"/>
  <path d="M39 64 L50 77 L61 64" fill="none" stroke="#BAE6FD" stroke-width="3.0" stroke-linecap="round" stroke-linejoin="round"/>
  <line x1="50" y1="77" x2="50" y2="100" stroke="#93C5FD" stroke-width="1.8" stroke-opacity="0.65"/>
  <path d="M36 40 C36 27 42 22 50 22 C58 22 64 27 64 40 C64 50 58 57 50 57 C42 57 36 50 36 40 Z" fill="#F1C7AD"/>
  <path d="M34.5 38 C33.5 23 41 16.5 51 17 C61 17.5 66 24 65.5 37 C63.5 31 59 27 51 27 C43 27 37.5 30 34.5 38 Z" fill="#172030"/>
  <path d="M37 44 C38 52 43 56.5 50 56.5 C57 56.5 62 52 63 44 C61 49.5 56 52 50 52 C44 52 39 49.5 37 44 Z" fill="#3F2D24" fill-opacity="0.32"/>
</svg>"""


def get_gender_default_avatar(gender: str = "male", size: int = 82, is_dark: bool = True) -> QPixmap:
    """Renders and caches a crisp circular Hybrid C+B default avatar QPixmap for 'male' or 'female'."""
    g_key = normalize_gender_key(gender)
    target_size = max(16, int(size))
    dark_flag = bool(is_dark)
    cache_key = (g_key, target_size, dark_flag)

    cached = _DEFAULT_GENDER_AVATAR_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached

    if g_key == "female":
        ring_color = "#FB7185" if dark_flag else "#E11D48"
        bg_fallback = "#500724" if dark_flag else "#FECDD3"
        suit_fallback = "#FB7185"
    else:
        ring_color = "#38BDF8" if dark_flag else "#2563EB"
        bg_fallback = "#172554" if dark_flag else "#BFDBFE"
        suit_fallback = "#38BDF8"
    border_w = 3 if target_size >= 64 else 2

    render_dim = max(target_size * 3, 192)
    raw = QPixmap(render_dim, render_dim)
    raw.fill(Qt.GlobalColor.transparent)

    rendered = False
    try:
        from PyQt6.QtSvg import QSvgRenderer

        svg_bytes = get_gender_default_avatar_svg(g_key, is_dark=dark_flag).encode("utf-8")
        renderer = QSvgRenderer(svg_bytes)
        if renderer.isValid():
            p = QPainter(raw)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            renderer.render(p, QRectF(0, 0, render_dim, render_dim))
            p.end()
            rendered = True
    except Exception:
        rendered = False

    if not rendered:
        p = QPainter(raw)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(0, 0, render_dim, render_dim, QColor(bg_fallback))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(suit_fallback))
        p.drawEllipse(int(render_dim * 0.2), int(render_dim * 0.65), int(render_dim * 0.6), int(render_dim * 0.45))
        p.setBrush(QColor("#F1C7AD"))
        p.drawEllipse(int(render_dim * 0.36), int(render_dim * 0.22), int(render_dim * 0.28), int(render_dim * 0.34))
        p.end()

    circ_pix = get_circular_pixmap(raw, target_size, border_color=ring_color, border_width=border_w)
    _DEFAULT_GENDER_AVATAR_CACHE[cache_key] = circ_pix
    return circ_pix


def get_cached_circular_avatar(
    path_str: str,
    size: int = 34,
    border_color: str = "#8B0000",
    border_width: int = 2,
):
    """
    Resolves, decodes at scaled thumbnail resolution (via QImageReader), clips into
    a circular QPixmap, and caches the result by resolved path, mtime, size, and style.
    Returns (resolved_path, circular_pixmap_or_None).
    """
    if not path_str or not str(path_str).strip():
        return (None, None)

    resolved = resolve_image_path(path_str)
    if not resolved:
        return (None, None)

    try:
        st = os.stat(resolved)
    except OSError:
        return (None, None)

    target_size = int(size)
    b_color = str(border_color or "")
    b_width = int(border_width)
    cache_key = (resolved, st.st_mtime_ns, st.st_size, target_size, b_color, b_width)

    cached = _CIRCULAR_AVATAR_CACHE.get(cache_key)
    if cached is not None:
        _CIRCULAR_AVATAR_CACHE.move_to_end(cache_key)
        return (resolved, cached)

    reader = QImageReader(resolved)
    reader.setAutoTransform(True)
    orig_size = reader.size()
    if orig_size.isValid() and orig_size.width() > 0 and orig_size.height() > 0:
        min_dim = min(orig_size.width(), orig_size.height())
        target_min = max(target_size * 2, 64)
        if min_dim > target_min:
            scale = target_min / float(min_dim)
            scaled_w = max(target_size, int(round(orig_size.width() * scale)))
            scaled_h = max(target_size, int(round(orig_size.height() * scale)))
            reader.setScaledSize(QSize(scaled_w, scaled_h))

    img = reader.read()
    pix = QPixmap.fromImage(img) if not img.isNull() else QPixmap(resolved)
    if pix.isNull():
        return (resolved, None)

    circ_pix = get_circular_pixmap(pix, target_size, border_color=b_color, border_width=b_width)
    if circ_pix.isNull():
        return (resolved, None)

    _CIRCULAR_AVATAR_CACHE[cache_key] = circ_pix
    while len(_CIRCULAR_AVATAR_CACHE) > _CIRCULAR_AVATAR_CACHE_MAX:
        _CIRCULAR_AVATAR_CACHE.popitem(last=False)

    return (resolved, circ_pix)


def extract_video_thumbnail(video_path: str, output_thumb_path: str = None) -> str:
    """
    Extracts the first frame (frame 0) of a video file and saves it as a high quality JPEG image.
    Returns the path to the saved thumbnail, or None if extraction fails.
    """
    import cv2
    from pathlib import Path
    import os
    
    if not video_path or not os.path.exists(video_path):
        return None
        
    if not output_thumb_path:
        p = Path(video_path)
        output_thumb_path = str(p.parent / f"thumb_{p.stem}.jpg")
        
    try:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return None
            
        success, frame = cap.read()
        cap.release()
        
        if success and frame is not None:
            Path(output_thumb_path).parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(output_thumb_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
            return str(output_thumb_path)
    except Exception:
        pass

    return None


def get_app_icon_path() -> str:
    """Finds the absolute path to nemov.ico across all runtime and frozen environments."""
    import sys
    from pathlib import Path
    import config

    candidates = []

    # 1. sys._MEIPASS (PyInstaller frozen bundle internal)
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            candidates.append(Path(sys._MEIPASS) / "resources" / "icons" / "nemov.ico")
            candidates.append(Path(sys._MEIPASS) / "nemov.ico")
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "resources" / "icons" / "nemov.ico")
        candidates.append(exe_dir / "resources" / "icons" / "nemov.ico")
        candidates.append(exe_dir / "nemov.ico")

    # 2. config.BASE_DIR
    if hasattr(config, "BASE_DIR"):
        candidates.append(config.BASE_DIR / "resources" / "icons" / "nemov.ico")
        candidates.append(config.BASE_DIR / "_internal" / "resources" / "icons" / "nemov.ico")
        candidates.append(config.BASE_DIR / "nemov.ico")

    # 3. Current source directory
    source_dir = Path(__file__).resolve().parent.parent.parent
    candidates.append(source_dir / "resources" / "icons" / "nemov.ico")
    candidates.append(Path.cwd() / "resources" / "icons" / "nemov.ico")
    candidates.append(Path.cwd() / "nemov.ico")

    for c in candidates:
        try:
            if c and c.exists() and c.is_file():
                return str(c.resolve())
        except Exception:
            pass
    return None


def get_app_icon():
    """Returns a high-resolution QIcon for Nemov, populated with multi-resolution .ico and fallback .png."""
    import sys
    from pathlib import Path
    from PyQt6.QtGui import QIcon
    import config

    icon = QIcon()
    ico_path = get_app_icon_path()
    if ico_path:
        icon.addFile(ico_path)

    # Also add PNG candidates for crisp multi-resolution rendering
    png_candidates = []
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            png_candidates.append(Path(sys._MEIPASS) / "resources" / "images" / "nemov_logo.png")
        exe_dir = Path(sys.executable).resolve().parent
        png_candidates.append(exe_dir / "_internal" / "resources" / "images" / "nemov_logo.png")
        png_candidates.append(exe_dir / "resources" / "images" / "nemov_logo.png")

    if hasattr(config, "BASE_DIR"):
        png_candidates.append(config.BASE_DIR / "resources" / "images" / "nemov_logo.png")

    source_dir = Path(__file__).resolve().parent.parent.parent
    png_candidates.append(source_dir / "resources" / "images" / "nemov_logo.png")

    for png in png_candidates:
        try:
            if png and png.exists() and png.is_file():
                icon.addFile(str(png.resolve()))
                break
        except Exception:
            pass

    return icon


def apply_windows_taskbar_icon(window):
    """
    Applies the native Win32 window icon (WM_SETICON for ICON_BIG & ICON_SMALL, and SetClassLongPtr)
    directly to the HWND. This guarantees that regardless of whether the process was launched directly,
    via desktop shortcut, or from the NSIS installer finish page ("Run Nemov"), the Windows Taskbar,
    Alt-Tab switcher, and window titlebar reliably display the custom Nemov icon.
    """
    import sys
    if not sys.platform.startswith("win"):
        return

    try:
        ico_path = get_app_icon_path()
        if not ico_path:
            return

        hwnd = int(window.winId()) if hasattr(window, "winId") else None
        if not hwnd:
            return

        import ctypes
        user32 = ctypes.windll.user32
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010

        # Load standard 32x32 icon for Taskbar / Alt-Tab and 16x16 icon for Titlebar
        h_icon_big = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        h_icon_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)

        if h_icon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_icon_big)
        if h_icon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_icon_small)

        GCLP_HICON = -14
        GCLP_HICONSM = -34
        if hasattr(user32, "SetClassLongPtrW"):
            if h_icon_big:
                user32.SetClassLongPtrW(hwnd, GCLP_HICON, h_icon_big)
            if h_icon_small:
                user32.SetClassLongPtrW(hwnd, GCLP_HICONSM, h_icon_small)
        elif hasattr(user32, "SetClassLongA"):
            if h_icon_big:
                user32.SetClassLongA(hwnd, GCLP_HICON, h_icon_big)
            if h_icon_small:
                user32.SetClassLongA(hwnd, GCLP_HICONSM, h_icon_small)
    except Exception:
        pass
