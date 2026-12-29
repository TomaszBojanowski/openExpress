"""The fonts the Flatpak leaves out: web fonts of the system, which can keep WebKit busy forever."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

FLATPAK = Path(__file__).parents[1] / "packaging/flatpak"


def test_the_flatpak_has_the_rule_where_the_runtime_reads_it():
    manifest = (FLATPAK / "io.github.tomaszbojanowski.OpenExpress.yml").read_text()
    assert ("install -Dm644 packaging/flatpak/fonts.conf ${FLATPAK_DEST}/etc/fonts/local.conf"
            in manifest)


@pytest.mark.skipif(not (shutil.which("fc-list") and shutil.which("fc-match")),
                    reason="fontconfig's tools not installed")
def test_only_web_fonts_are_left_out(tmp_path):
    font = subprocess.run(["fc-match", "-f", "%{file}", "sans"], check=True, capture_output=True,
                          text=True).stdout
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    # Fontconfig knows a font by its content, so copies of one font will do.
    for name in ("Text.ttf", "Text.otf", "Web.woff", "Web.woff2"):
        shutil.copy(font, fonts / name)
    config = tmp_path / "fonts.conf"
    config.write_text(f"""<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir>{fonts}</dir>
  <cachedir>{tmp_path / "cache"}</cachedir>
  <include>{FLATPAK / "fonts.conf"}</include>
</fontconfig>
""")
    listed = subprocess.run(["fc-list", "-f", "%{file}\n"], check=True, capture_output=True,
                            text=True, env={**os.environ, "FONTCONFIG_FILE": str(config)})
    assert {Path(f).name for f in listed.stdout.split()} == {"Text.ttf", "Text.otf"}
    assert listed.stderr == ""
