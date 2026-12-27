from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import render_readme_assets as kit  # noqa: E402


MCP_README = """<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/banner-light.svg" />
  <img alt="mcp-app-debug" src=".github/assets/banner-light.svg" width="100%" />
</picture>

<p align="center">
  <a href="#quick-start"><picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/btn-1-dark.svg" />
    <img alt="INSTALL VIA NPX" src=".github/assets/btn-1-light.svg" height="34" />
  </picture></a>&nbsp;&nbsp;
  <a href="https://github.com/Booyaka101/mcp-app-debug/releases/tag/v0.11.0"><picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/btn-3-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/btn-3-light.svg" />
    <img alt="RELEASE v0.11.0" src=".github/assets/btn-3-light.svg" height="34" />
  </picture></a>&nbsp;&nbsp;
  <a href="https://github.com/other/repo/releases/tag/v0.11.0"><picture>
    <img alt="Release v0.11.0" src=".github/assets/btn-2-light.svg" height="34" />
  </picture></a>
</p>

## Replay, fault injection & bisection (v0.11.0)

Historical note: see <a href="https://github.com/Booyaka101/mcp-app-debug/releases/tag/v0.10.0">v0.10.0</a>.

```yaml
- uses: Booyaka101/mcp-app-debug@v0.11.0
```
"""

HASS_README = """<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <img alt="Breakage Radar" src=".github/assets/banner-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://booyaka101.github.io/hass-breakage-radar/">
    <picture>
      <img alt="Open Live Board" src=".github/assets/btn-1-light.svg" height="34">
    </picture>
  </a>&nbsp;
  <a href="https://github.com/Booyaka101/hass-breakage-radar/releases/latest">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset=".github/assets/btn-3-dark.svg">
      <img alt="Release v1.30.0" src=".github/assets/btn-3-light.svg" height="34">
    </picture>
  </a>
</p>

```yaml
- uses: Booyaka101/hass-breakage-radar@v1.30.1
```
"""

IMMICH_README = """<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
  <img alt="immich-moments" src=".github/assets/banner-dark.svg" width="100%">
</picture>

<p align="center">
  <a href="https://github.com/Booyaka101/immich-moments/releases/latest"><picture><img alt="Release V1.6.0" src=".github/assets/btn-3-dark.svg" height="34"></picture></a>
</p>

<p align="center">
  <img alt="Immich tested v3.2.2 / v4.0.1" src="https://img.shields.io/badge/immich-v3.2.2_%7C_v4.0.1-1f6f4a">
</p>

Immich v3.2.2 and v4.0.1 are supported.
"""


class TestSyncReadmeHeaderRelease(unittest.TestCase):
    def test_updates_tag_href_and_alt_skips_body_and_other_repo(self) -> None:
        once = kit.sync_readme_header_release(MCP_README, "Booyaka101/mcp-app-debug", "v0.11.1")
        self.assertIn("https://github.com/Booyaka101/mcp-app-debug/releases/tag/v0.11.1", once)
        self.assertIn('alt="RELEASE v0.11.1"', once)
        # Other repo link inside the same button block stays untouched.
        self.assertIn("https://github.com/other/repo/releases/tag/v0.11.0", once)
        self.assertIn('alt="Release v0.11.0"', once)
        # Heading, historical link, and code block stay untouched.
        self.assertIn("## Replay, fault injection & bisection (v0.11.0)", once)
        self.assertIn("https://github.com/Booyaka101/mcp-app-debug/releases/tag/v0.10.0", once)
        self.assertIn("- uses: Booyaka101/mcp-app-debug@v0.11.0", once)
        # Idempotent.
        self.assertEqual(once, kit.sync_readme_header_release(once, "Booyaka101/mcp-app-debug", "v0.11.1"))

    def test_updates_alt_on_releases_latest_without_rewriting_href(self) -> None:
        once = kit.sync_readme_header_release(HASS_README, "Booyaka101/hass-breakage-radar", "v1.31.0")
        self.assertIn('href="https://github.com/Booyaka101/hass-breakage-radar/releases/latest"', once)
        self.assertIn('alt="Release v1.31.0"', once)
        self.assertIn("- uses: Booyaka101/hass-breakage-radar@v1.30.1", once)
        self.assertEqual(once, kit.sync_readme_header_release(once, "Booyaka101/hass-breakage-radar", "v1.31.0"))

    def test_preserves_uppercase_v_and_skips_immich_badge_row(self) -> None:
        once = kit.sync_readme_header_release(IMMICH_README, "Booyaka101/immich-moments", "v1.6.1")
        self.assertIn('alt="Release V1.6.1"', once)
        self.assertIn('alt="Immich tested v3.2.2 / v4.0.1"', once)
        self.assertIn("Immich v3.2.2 and v4.0.1 are supported.", once)
        self.assertEqual(once, kit.sync_readme_header_release(once, "Booyaka101/immich-moments", "v1.6.1"))

    def test_leaves_non_booyaka_or_non_kit_readmes_untouched(self) -> None:
        other_owner = kit.sync_readme_header_release(MCP_README, "someone-else/mcp-app-debug", "v0.11.1")
        self.assertEqual(other_owner, MCP_README)

        no_kit = (
            "<p align=\"center\">\n"
            '  <a href="https://github.com/Booyaka101/plain/releases/tag/v1.0.0">Release v1.0.0</a>\n'
            "</p>\n"
        )
        self.assertEqual(kit.sync_readme_header_release(no_kit, "Booyaka101/plain", "v1.0.1"), no_kit)

    def test_preserves_crlf_and_custom_assets_dir(self) -> None:
        crlf = (
            '<p align="center">\r\n'
            '  <a href="https://github.com/Booyaka101/tool/releases/tag/v1.0.0">'
            '<img alt="Release v1.0.0" src="docs/kit/btn-1-dark.svg"></a>\r\n'
            "</p>\r\n"
        )
        updated = kit.sync_readme_header_release(crlf, "Booyaka101/tool", "v1.0.1", assets_dir="./docs/kit/")
        self.assertIn("\r\n", updated)
        self.assertIn("/releases/tag/v1.0.1", updated)
        self.assertIn('alt="Release v1.0.1"', updated)


class TestSyncReadmeSpecText(unittest.TestCase):
    def test_immich_moments_never_replaces_server_versions(self) -> None:
        raw = json.dumps(
            {
                "title": "immich-moments",
                "meta_right": "v1.6.0 · PYTHON 3.12+ · AGPL-3.0",
                "metrics": [
                    ["RELEASE", "v1.6.0 (PyPI + GHCR)"],
                    ["TESTED IMMICH", "v3.2.2 / v4.0.1"],
                    ["CPU WHISPER", "28m in 40s (small)"],
                    ["INDEX STORE", "SQLite + FTS5 + f32"],
                ],
                "buttons": [
                    {"label": "QUICK START", "primary": True},
                    {"label": "SEARCH & UI"},
                    {"label": "RELEASE V1.6.0"},
                ],
                "demo": {
                    "lines": [
                        {"kind": "ok", "text": "OK  Immich API http://localhost:2283 (v3.2.2)"},
                    ]
                },
                "telemetry": {"github_release": True, "pypi": "immich-moments"},
            },
            indent=2,
            ensure_ascii=False,
        ) + "\n"
        updated = kit.sync_readme_spec_text(raw, "v1.6.1")
        parsed = json.loads(updated)
        self.assertEqual(parsed["meta_right"], "v1.6.1 · PYTHON 3.12+ · AGPL-3.0")
        self.assertEqual(parsed["metrics"][0], ["RELEASE", "v1.6.1 (PyPI + GHCR)"])
        self.assertEqual(parsed["metrics"][1], ["TESTED IMMICH", "v3.2.2 / v4.0.1"])
        self.assertEqual(parsed["buttons"][2]["label"], "RELEASE V1.6.1")
        self.assertIn("(v3.2.2)", parsed["demo"]["lines"][0]["text"])
        self.assertEqual(updated, kit.sync_readme_spec_text(updated, "v1.6.1"))

    def test_comfy_import_guard_preserves_historical_demo_tags(self) -> None:
        raw = (
            "{\n"
            '  "meta_right": "v1.6.1 \\u00b7 PYTHON 3.10+ \\u00b7 MIT",\n'
            '  "metrics": [\n'
            '    ["VERSION", "v1.6.1"],\n'
            '    ["DEPENDENCIES", "0 third-party"]\n'
            "  ],\n"
            '  "buttons": [\n'
            '    {"label": "INSTALL / PYPI", "primary": true},\n'
            '    {"label": "RELEASE NOTES"},\n'
            '    {"label": "RELEASE v1.6.1", "primary": false}\n'
            "  ],\n"
            '  "telemetry_chart": {"subtitle": "V0.11.0 / VERIFIED COVERAGE"},\n'
            '  "demo": {"lines": [{"kind": "dim", "text": "removed (v0.7.0 -> v0.8.0)"}]},\n'
            '  "telemetry": {"github_release": true}\n'
            "}\n"
        )
        updated = kit.sync_readme_spec_text(raw, "v1.6.2")
        # Preserves inline object formatting and \u00b7 escaping.
        self.assertIn('"meta_right": "v1.6.2 \\u00b7 PYTHON 3.10+ \\u00b7 MIT"', updated)
        self.assertIn('{"label": "RELEASE NOTES"}', updated)
        self.assertIn('{"label": "RELEASE v1.6.2", "primary": false}', updated)
        self.assertIn('["VERSION", "v1.6.2"]', updated)
        self.assertIn('"subtitle": "V0.11.0 / VERIFIED COVERAGE"', updated)
        self.assertIn("removed (v0.7.0 -> v0.8.0)", updated)
        self.assertEqual(updated, kit.sync_readme_spec_text(updated, "v1.6.2"))

    def test_preserves_beta_suffix_and_skips_non_version_meta_or_disabled_telemetry(self) -> None:
        beta = json.dumps(
            {
                "meta_right": "v1.0.0 BETA · PYTHON · MIT",
                "buttons": [{"label": "RELEASE v1.0.0"}],
                "telemetry": {"github_release": True},
            }
        )
        self.assertEqual(json.loads(kit.sync_readme_spec_text(beta, "v1.0.1"))["meta_right"], "v1.0.1 BETA · PYTHON · MIT")

        no_ver = json.dumps(
            {
                "meta_right": "PYTHON 3.12+ · MIT",
                "buttons": [{"label": "RELEASE v1.0.0"}],
                "telemetry": {"github_release": True},
            }
        )
        parsed = json.loads(kit.sync_readme_spec_text(no_ver, "v1.0.1"))
        self.assertEqual(parsed["meta_right"], "PYTHON 3.12+ · MIT")
        self.assertEqual(parsed["buttons"][0]["label"], "RELEASE v1.0.1")

        disabled = json.dumps(
            {
                "meta_right": "v1.0.0 · MIT",
                "buttons": [{"label": "RELEASE v1.0.0"}],
                "telemetry": {"github_release": False},
            }
        )
        self.assertEqual(kit.sync_readme_spec_text(disabled, "v1.0.1"), disabled)


class TestMainIntegration(unittest.TestCase):
    def test_main_syncs_assets_spec_and_readme_and_noops_on_api_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            spec_path = root / ".github" / "readme-spec.json"
            out_dir = root / ".github" / "assets"
            readme_path = root / "README.md"
            spec_path.parent.mkdir(parents=True)
            spec_path.write_text(
                json.dumps(
                    {
                        "title": "mcp-app-debug",
                        "category": "MCP",
                        "meta_right": "v0.11.0 · TYPESCRIPT · MIT",
                        "tagline": "Local debug host.",
                        "schematic": "web",
                        "metrics": [["A", "1"], ["B", "2"], ["C", "3"], ["D", "4"]],
                        "buttons": [{"label": "RELEASE v0.11.0"}],
                        "telemetry": {"github_release": True},
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            readme_path.write_text(MCP_README, encoding="utf-8")

            argv = [
                "render_readme_assets.py",
                "--spec",
                str(spec_path),
                "--out-dir",
                str(out_dir),
                "--live",
                "--repo",
                "Booyaka101/mcp-app-debug",
                "--sync-spec",
                "--readme",
                str(readme_path),
            ]
            with mock.patch.object(sys, "argv", argv):
                with mock.patch.object(kit, "_http_json", return_value=None):
                    kit.main()
            self.assertIn("v0.11.0", spec_path.read_text(encoding="utf-8"))
            self.assertIn("releases/tag/v0.11.0", readme_path.read_text(encoding="utf-8"))

            with mock.patch.object(sys, "argv", argv):
                with mock.patch.object(kit, "_http_json", return_value={"tag_name": "v0.11.1"}):
                    kit.main()
            self.assertIn("v0.11.1", spec_path.read_text(encoding="utf-8"))
            self.assertIn("releases/tag/v0.11.1", readme_path.read_text(encoding="utf-8"))
            self.assertIn('alt="RELEASE v0.11.1"', readme_path.read_text(encoding="utf-8"))
            self.assertIn("v0.11.1", (out_dir / "banner-light.svg").read_text(encoding="utf-8"))
            self.assertIn("RELEASE V0.11.1", (out_dir / "btn-1-light.svg").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
