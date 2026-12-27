"""Emit PyInstaller version metadata from the updater's release version."""
from pathlib import Path
import sys

from skydive_agent.windows_updates import VERSION


def version_info():
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
        VarStruct, VSVersionInfo,
    )

    version = tuple(map(int, VERSION.split("."))) + (0,)
    names = {
        "FileDescription": "MiniSkydive VN",
        "FileVersion": VERSION,
        "InternalName": "MiniSkydive",
        "OriginalFilename": "MiniSkydive.exe",
        "ProductName": "MiniSkydive VN",
        "ProductVersion": VERSION,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=version, prodvers=version, flags=0, fileType=1),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in names.items()])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(str(version_info()), encoding="utf-8")
