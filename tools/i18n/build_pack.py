"""Build the Simplified Chinese resource DLL and the matching embedded catalogue digest."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def build_pack(args: argparse.Namespace) -> None:
    locale = args.locale.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()

    if args.tools_path:
        environment["PATH"] = args.tools_path + os.pathsep + environment["PATH"]

    resource_compiler = shutil.which(args.rc, path=environment["PATH"])
    linker = shutil.which(args.link, path=environment["PATH"])

    if not resource_compiler or not linker:
        raise FileNotFoundError(f"Could not find {args.rc} and {args.link} in the build environment")

    with tempfile.TemporaryDirectory(dir=output) as workspace:
        work = Path(workspace)
        blob = work / "catalog.bin"
        dll = work / f"SystemInformer.{locale.stem}.dll"
        header = work / "localization-data.h"

        subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("compile.py")),
             str(locale), "-o", str(blob)],
            check=True,
        )
        (work / "catalog.rc").write_text('1 RCDATA "catalog.bin"\n', encoding="ascii")
        subprocess.run(
            [resource_compiler, "/nologo", "/fo", "catalog.res", "catalog.rc"],
            cwd=work, env=environment, check=True,
        )
        subprocess.run(
            [linker, "/nologo", "/dll", "/noentry", "/brepro",
             f"/machine:{args.machine}", f"/out:{dll.name}", "catalog.res"],
            cwd=work, env=environment, check=True,
        )

        data = blob.read_bytes()
        digest = ", ".join(f"0x{byte:02x}" for byte in hashlib.sha256(data).digest())
        header.write_text(
            f"#define PHAPP_ZH_CN_BLOB_SIZE {len(data)}ul\n"
            f"static const UCHAR LocalizationZhCNDigest[] = {{ {digest} }};\n",
            encoding="ascii",
        )

        dll.replace(output / dll.name)
        header.replace(output / header.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("locale", type=Path, help="the zh-CN PO catalogue")
    parser.add_argument("output", type=Path)
    parser.add_argument("machine", choices=("X86", "X64", "ARM64"))
    parser.add_argument("--tools-path")
    parser.add_argument("--rc", default="rc.exe")
    parser.add_argument("--link", default="link.exe")
    args = parser.parse_args()

    if args.locale.stem != "zh-CN":
        parser.error("the built-in language pack uses the zh-CN catalogue")

    try:
        build_pack(args)
    except (OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
