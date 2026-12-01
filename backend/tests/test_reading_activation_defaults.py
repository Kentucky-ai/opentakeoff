"""The activation candidate enables all eight modes through the shared manifest."""
import json
import subprocess
from pathlib import Path

from reading.settings import ENGINE_VARIABLES, ReadingSettings

ROOT = Path(__file__).resolve().parents[2]


def test_activation_release_defaults_file_enables_all_eight_modes():
    manifest = json.loads((ROOT / "backend/reading/defaults.json").read_text())
    assert manifest["version"] == 9
    modes = manifest["modes"]
    assert set(modes) == set(ENGINE_VARIABLES) and set(modes.values()) == {"on"}


def test_python_runtime_with_a_bare_environment_enables_all_eight_modes():
    assert set(ReadingSettings.from_env({}).modes.values()) == {"on"}


def test_node_runtime_with_a_bare_environment_enables_all_eight_modes():
    code = ("import {readingSettings} from './frontend/src/lib/reading/settings.mjs';"
            "console.log(JSON.stringify(readingSettings({}).modes))")
    out = subprocess.run(["node", "--input-type=module", "-e", code], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert set(json.loads(out.stdout).values()) == {"on"}


def test_reader_mode_origin_distinguishes_image_defaults_from_explicit_overrides():
    defaults = ReadingSettings.from_env({})
    assert set(defaults.modes) == set(ENGINE_VARIABLES)
    assert set(defaults.mode_sources.values()) == {'default'}
    override = ReadingSettings.from_env({'OTP_ROOMS_ENGINE': 'off'})
    assert override.modes['rooms'] == 'off'
    assert override.mode_sources['rooms'] == 'OTP_ROOMS_ENGINE'
    assert override.mode_sources['vectorgrid'] == 'default'
