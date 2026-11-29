"""Check all language packs in the Release ZIPs and exercise the Windows runtime loader."""

import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile


PACK = "translations/SystemInformer.zh-CN.dll"
PLATFORMS = (
    ("win32", "i386", 0x014C),
    ("win64", "amd64", 0x8664),
    ("arm64", "arm64", 0xAA64),
)


def verify_pack(data: bytes, blob: bytes, machine: int) -> None:
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]

    if (
        data[:2] != b"MZ"
        or data[pe_offset:pe_offset + 4] != b"PE\0\0"
        or struct.unpack_from("<H", data, pe_offset + 4)[0] != machine
        or struct.unpack_from("<I", data, pe_offset + 40)[0] != 0
        or blob not in data
    ):
        raise ValueError(f"Invalid or outdated localization DLL for machine 0x{machine:04x}")


def read_entry(archive: ZipFile, name: str) -> bytes:
    for entry in archive.namelist():
        if entry.replace("\\", "/") == name:
            return archive.read(entry)

    raise KeyError(f"{archive.filename} is missing {name}")


def check_locale(executable: Path, settings: Path, language: int, expected: int) -> None:
    settings.write_text(json.dumps({"UiLanguage": str(language)}), encoding="utf-8")
    result = subprocess.run(
        [str(executable), "-settings", str(settings), "-checklocalization"],
        cwd=executable.parent, timeout=30,
    )

    if result.returncode != expected:
        raise RuntimeError(f"Language {language} returned {result.returncode}, expected {expected}")


def verify_release(output: Path) -> None:
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        blob_path = work / "zh-CN.bin"
        source = Path(__file__).resolve()
        subprocess.run(
            [sys.executable, "-I", str(source.with_name("compile.py")),
             str(source.parents[2] / "i18n" / "zh-CN.po"), "-o", str(blob_path)],
            check=True,
        )
        blob = blob_path.read_bytes()

        with ZipFile(output / "systeminformer-build-bin.zip") as combined:
            for suffix, folder, machine in PLATFORMS:
                with ZipFile(output / f"systeminformer-build-{suffix}-bin.zip") as archive:
                    pack = read_entry(archive, PACK)
                    verify_pack(pack, blob, machine)

                    if read_entry(combined, f"{folder}/{PACK}") != pack:
                        raise ValueError(f"{folder} pack differs between the portable and combined ZIPs")

        install = work / "portable"
        with ZipFile(output / "systeminformer-build-win64-bin.zip") as archive:
            archive.extractall(install)

        executable = install / "SystemInformer.exe"
        pack_path = install / PACK
        settings = work / "test.settings.json"
        check_locale(executable, settings, language=2, expected=0)
        check_locale(executable, settings, language=1, expected=2)

        pack = pack_path.read_bytes()
        changed_blob = blob[:-4] + bytes([blob[-4] ^ 1]) + blob[-3:]
        pack_path.write_bytes(pack.replace(blob, changed_blob, 1))
        check_locale(executable, settings, language=2, expected=2)

        pack_path.unlink()
        check_locale(executable, settings, language=2, expected=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    verify_release(parser.parse_args().output)
