# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     A system installed from the media starts with the debug settings of the build's own boot entry
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import csv
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BOOTMGR = "{9dea862c-5cdd-4e70-acc1-f32b344d4795}"
failures = 0


def check(condition, what):
    global failures
    if not condition:
        print("FAIL " + what)
        failures += 1


def read_objects(path):
    objects = {}
    for line in path.read_text().splitlines():
        if not line.startswith("BCD,"):
            continue
        fields = next(csv.reader([line]))
        match = re.search(r"\\Objects\\(\{[^}]+\})\\Elements\\([0-9a-f]+)$", fields[1], re.IGNORECASE)
        if match:
            objects.setdefault(match[1], {})[match[2].lower()] = fields[4:]
    return objects


def default_entry(objects):
    entry = objects[BOOTMGR]["23000003"][0]
    return objects[entry]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--cmake", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory)
        (source / "CMakeLists.txt").write_text(
            'cmake_minimum_required(VERSION 3.16)\n'
            'project(install_template NONE)\n'
            f'set(REACTOS_SOURCE_DIR "{args.root.as_posix()}")\n'
            'set(REACTOS_BINARY_DIR "${CMAKE_BINARY_DIR}")\n'
            'function(add_cd_file)\n'
            'endfunction()\n'
            'foreach(_target bootmgfw winload native-wimage)\n'
            '    add_executable(${_target} IMPORTED GLOBAL)\n'
            '    set_property(TARGET ${_target} PROPERTY IMPORTED_LOCATION "${CMAKE_COMMAND}")\n'
            'endforeach()\n'
            'add_custom_target(livecd_files)\n'
            'add_custom_target(livecd_hives)\n'
            f'add_subdirectory("{args.root.as_posix()}/image/bcd" bcd)\n'
        )
        for arch, debug in (("arm64", "ON"), ("amd64", "ON"), ("i386", "ON"), ("arm64", "OFF"), ("amd64", "OFF")):
            build = source / f"{arch}-{debug}"
            result = subprocess.run([args.cmake, "-S", str(source), "-B", str(build), f"-DARCH={arch}", f"-DDBG={debug}"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if result.returncode:
                print(result.stdout, end="")
                print("install template debug: FAIL")
                sys.exit(1)
            image = read_objects(build / "bcd" / "bcd.inf")
            template = read_objects(build / "bcd" / "template" / "bcd.inf")
            image_entry, template_entry = default_entry(image), default_entry(template)
            expected = ["01"] if debug == "ON" else ["00"]
            check(template_entry.get("260000a0") == expected,
                  f"{arch} DBG={debug}: the installed system has the kernel debugger {'on' if debug == 'ON' else 'off'}")
            check(template_entry.get("260000a0") == image_entry.get("260000a0"),
                  f"{arch} DBG={debug}: the installed system has the debugger setting of the build's boot entry")
            check(template_entry.get("26000091") == image_entry.get("26000091"),
                  f"{arch} DBG={debug}: the installed system lists loaded drivers like the build's boot entry")
            check(template[BOOTMGR].get("16000010") == image[BOOTMGR].get("16000010"),
                  f"{arch} DBG={debug}: the installed boot manager logs like the build's boot manager")
            check(template_entry.get("12000030") == image_entry.get("12000030"),
                  f"{arch} DBG={debug}: the installed system starts with the load options of the build's boot entry")
    print("install template debug: " + ("FAIL" if failures else "PASS"))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
