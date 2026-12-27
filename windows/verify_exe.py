"""Reject a one-file build lacking the native Windows UI or containing local settings."""
from pathlib import Path
import sys

from PyInstaller.archive.readers import CArchiveReader


DIAGNOSTIC_MODULES = {'skydive_agent.' + name for name in (
    'windows_calibration_report', 'windows_vision_verify', 'windows_vision_preview',
    'windows_vision_scenes', 'windows_vision_ocr', 'windows_vision_abc', 'windows_vision_lab',
    'windows_vision_review', 'windows_vision_real', 'windows_vision_candidates', 'windows_vision_snapshot',
)}


def verify(path, *, diagnostics=False):
    archive = CArchiveReader(str(path))
    files = {name.replace(chr(92), "/") for name in archive.toc}
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    required = {
        "assets/MiniSkydive.ico", "assets/MiniSkydive.png", "_tkinter.pyd",
        "_tcl_data/init.tcl", "_tk_data/tk.tcl", "UpdateMini.exe", "models/silero_vad.onnx",
    }
    missing = required - files
    missing.update({"tkinter", "skydive_agent.windows_quick", "skydive_agent.windows_tray"} - modules.keys())
    missing.update('skydive_agent.' + module for module in (
        'windows_adaptive', 'windows_app_profiles', 'windows_calibration_grid', 'windows_hardware_probe',
        'windows_image_probe', 'windows_action_probe', 'windows_mouse_probe', 'windows_distribution',
        'windows_shell_calibration', 'windows_shell_vision', 'windows_shell_samples', 'windows_shell_preview',
        'windows_calibration', 'windows_click_guard', 'windows_capture_probe', 'windows_pointer_test',
        'windows_model_probe', 'windows_vision_diagnostics', 'windows_uia_probe', 'windows_desktop', 'windows_compatibility', 'windows_theme',
    ) if 'skydive_agent.' + module not in modules)
    if diagnostics:
        missing.update(DIAGNOSTIC_MODULES - modules.keys())
    elif DIAGNOSTIC_MODULES.intersection(modules):
        raise SystemExit('Unexpected diagnostic modules in the production package')
    if missing:
        raise SystemExit("Missing Windows components: " + ", ".join(sorted(missing)))
    for name in files:
        base = Path(name).name.lower()
        if base.startswith(".env") or base in {"settings.json", "profile.dpapi", "config.local.toml"}:
            raise SystemExit("Unexpected local profile in the build")


if __name__ == "__main__":
    verify(sys.argv[1], diagnostics=sys.argv[2:] == ['--diagnostics'])
