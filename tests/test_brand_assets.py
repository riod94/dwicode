"""Keep the shipped icon, theme lockups and generated desktop artwork in sync, without image dependencies."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from dwicode import server

ROOT = Path(__file__).resolve().parents[1]
NS = "{http://www.w3.org/2000/svg}"
PALETTE = ("#FFC42E", "#FF8A2A", "#22C3F3", "#3A78FF", "#FF8A2A",
           "#FF4A4A", "#FF4D8D", "#7A4DFF", "#3A78FF")


def svg(name):
    return ET.parse(ROOT / name).getroot()


def colors(root):
    return tuple(g.find(NS + "stop").get("stop-color") for g in root.iter(NS + "radialGradient"))


def test_signature_and_original_spectrum_match_in_both_themes_and_readme():
    paths = []
    for theme in ("light", "dark"):
        logo = svg(f"src/dwicode/web/logo-on-{theme}.svg")
        header = svg(f"docs/assets/readme-header-{theme}.svg")
        assert colors(logo) == colors(header) == PALETTE
        logo_paths = list(logo.iter(NS + "path"))
        header_paths = list(header.iter(NS + "path"))
        mark = logo_paths[0].get("d")
        assert all(p.get("d") == mark for p in logo_paths[:10] + header_paths[:10])
        assert len(logo_paths) == 11 and len(header_paths) == 12
        assert logo_paths[10].get("d") == header_paths[10].get("d")
        for wordmark in (logo_paths[10], header_paths[10]):
            assert wordmark.get("stroke") == wordmark.get("fill")
            assert wordmark.get("stroke-width") == "4"
            assert wordmark.get("stroke-linejoin") == "round"
        paths.append((mark, logo_paths[10].get("d"), logo.get("viewBox")))
    assert paths[0] == paths[1]
    icon = svg("src/dwicode/web/favicon.svg")
    assert colors(icon) == PALETTE
    assert icon.find(NS + "path").get("fill") == "#FFFFFF"
    assert all(rect.get("rx") == "115.2" for rect in icon.findall(NS + "rect"))


def test_desktop_rasters_are_current_and_have_the_expected_canvas():
    manifest = json.loads((ROOT / "desktop/build/icons.json").read_text())
    outputs = {"desktop/build/icon.png", "desktop/build/icon-mac.png"}
    assert set(manifest["sha256"]) == outputs | {"src/dwicode/web/favicon.svg"}
    assert manifest["size"] == 1024 and manifest["mac_tile"] == 824
    for name, digest in manifest["sha256"].items():
        data = (ROOT / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, f"Regenerate desktop icons: {name} has changed"
        if name in outputs:
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            assert data[12:16] == b"IHDR"
            assert struct.unpack(">IIBB", data[16:26]) == (1024, 1024, 8, 6)


def test_desktop_packages_use_the_current_icons():
    build = json.loads((ROOT / "desktop/package.json").read_text())["build"]
    assert build["mac"]["icon"] == "build/icon-mac.png"
    assert build["linux"]["icon"] == "build/icon.png"
    assert {"build/icon.png", "build/icon-mac.png"} <= set(build["files"])


def test_web_serves_the_same_brand_assets_that_ship_on_disk():
    for name in ("favicon.svg", "logo-on-light.svg", "logo-on-dark.svg"):
        data, content_type = server.STATIC["/" + name]
        assert content_type == "image/svg+xml"
        assert data == (ROOT / "src/dwicode/web" / name).read_bytes()


def test_readme_references_both_updated_headers_with_a_shared_cache_version():
    readme = (ROOT / "README.md").read_text()
    urls = re.findall(r'(?:srcset|src)="(docs/assets/readme-header-(?:light|dark)\.svg\?v=[^"]+)"', readme)
    assert len(urls) == 2
    assert {url.split("?")[0] for url in urls} == {
        "docs/assets/readme-header-light.svg", "docs/assets/readme-header-dark.svg",
    }
    assert len({url.split("?v=")[1] for url in urls}) == 1
    assert all((ROOT / url.split("?")[0]).is_file() for url in urls)

def test_no_upstream_name_or_urls_outside_history_and_attribution():
    # The rename must not creep back into what people and agents read. History (CHANGELOG, docs/releases), the
    # licence and the attribution lines that name the upstream project on purpose are the only exceptions.
    import subprocess

    allowed = ("microsoft/FreeHand", "Microsoft Research", "Microsoft Foundry", "Microsoft YaHei",
               "Microsoft Corporation", "Microsoft's Trademark", "Microsoft trademarks", "Microsoft sponsorship",
               "by Microsoft", "Microsoft, OpenAI", "Microsoft open-source", "describe FreeHand", "cite the upstream paper",
               "The Bitter Lesson Comes to Agent Harnesses")
    # Upstream's own README media: unreferenced since the README was rewritten, kept as upstream figures.
    upstream_media = ("docs/assets/src/readme-header-benchmarks.html", "docs/assets/src/render-readme-header-benchmarks.sh")
    binary = (".png", ".webp", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".zip", ".so", ".pyc")
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    problems = []
    for rel in tracked.split("\0"):
        path = ROOT / rel
        if (not rel or not path.is_file() or rel.startswith("docs/releases/") or rel in upstream_media
                or rel in ("CHANGELOG.md", "LICENSE", "uv.lock", "AGENTS.md") or path.suffix.lower() in binary):
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if not any(word in line for word in ("free" + "hand", "Free" + "Hand", "FREE" + "HAND")):
                continue
            if any(ok in line for ok in allowed) or "2612.02442" in line or "zeng2026" + "freehand" in line \
                    or "Give the model a free" + "hand" in line:
                continue
            problems.append(f"{rel}:{number}: {line.strip()[:120]}")
    assert not problems, "Upstream name outside history and attribution:\n" + "\n".join(problems[:20])
