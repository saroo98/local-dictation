"""Check the built bubble's alpha and compositing with Chrome Headless Shell.

Run npm run build:frontend in desktop/, then pass the shell executable as
the only argument. The built page uses the browser mock. The Windows region
and its DPI changes are tested separately in windows_native.rs.
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from math import hypot
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image


DIST = Path(__file__).resolve().parents[1] / "desktop" / "dist"


def render(shell, url, scale, background, directory):
    path = Path(directory) / f"{scale}-{background}.png"
    subprocess.run([
        shell, "--disable-gpu", "--disable-background-networking", "--hide-scrollbars",
        "--window-size=44,44", f"--force-device-scale-factor={scale}",
        f"--default-background-color={background}", "--virtual-time-budget=1200",
        f"--screenshot={path}", url,
    ], check=True, timeout=30, stderr=subprocess.PIPE)
    with Image.open(path) as image:
        return image.convert("RGBA")


def check(shell, url, scale, directory):
    transparent, light, dark = [
        render(shell, url, scale, bg, directory)
        for bg in ("00000000", "ffffffff", "203040ff")
    ]
    size = round(44 * scale)
    assert transparent.size == light.size == dark.size == (size, size)
    fill = transparent.getpixel((size // 2, 5))
    assert fill == (98, 80, 200, 255), (size, fill)
    alphas = set()
    for y in range(size):
        for x in range(size):
            depth = size / 2 - hypot(x + .5 - size / 2, y + .5 - size / 2)
            if depth > 3:
                continue
            alpha = transparent.getpixel((x, y))[3]
            alphas.add(alpha)
            point = (size, x, y, alpha)
            if depth <= 0:  # Pixels excluded by the native hit region.
                assert alpha == 0, point
            elif depth >= 2:
                assert alpha == 255, point
            assert abs(alpha - transparent.getpixel((size - 1 - x, y))[3]) <= 1, point
            assert abs(alpha - transparent.getpixel((y, x))[3]) <= 1, point
            for image, bg in ((light, (255, 255, 255)), (dark, (32, 48, 64))):
                for value, fg, behind in zip(image.getpixel((x, y)), fill, bg):
                    expected = behind + (fg - behind) * alpha / 255
                    assert abs(value - expected) <= 2, (point, value, expected)
    # A hard-edged disc also passes the compositing check. Require a gradient.
    assert len(alphas) >= 10, (size, alphas)
    print(f"{size}px bubble passed with {len(alphas)} alpha levels")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not (DIST / "index.html").is_file():
        sys.exit(__doc__)
    handler = partial(SimpleHTTPRequestHandler, directory=str(DIST))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, TemporaryDirectory() as tmp:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            for factor in (1, 1.2, 1.25, 1.5, 1.75, 2, 2.5, 3):
                check(sys.argv[1], f"http://127.0.0.1:{server.server_port}/?surface=bubble", factor, tmp)
        finally:
            server.shutdown()
