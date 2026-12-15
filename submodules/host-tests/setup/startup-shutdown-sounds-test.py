#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     The startup and shutdown sounds name PCM wave files the build ships to Windows\media
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
import pathlib
import re
import struct
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
args = parser.parse_args()
root = pathlib.Path(args.root)
failures = 0


def check(condition, what):
    global failures
    if not condition:
        print('FAIL ' + what)
        failures += 1


sounds = root / 'media/sounds'
shipped = set(re.findall(r'add_cd_file\(FILE \$\{CMAKE_CURRENT_SOURCE_DIR\}/(\S+) DESTINATION reactos/media FOR all\)',
                         (sounds / 'CMakeLists.txt').read_text()))
hive = (root / 'image/data/hivedef.inf').read_text(errors='replace')
wizard = (root / 'dll/win32/syssetup/wizard.c').read_text(errors='replace')


def is_pcm_wave(path):
    data = path.read_bytes()[:36]
    if len(data) < 36 or data[0:4] != b'RIFF' or data[8:12] != b'WAVE' or data[12:16] != b'fmt ':
        return False
    return struct.unpack('<H', data[20:22])[0] == 1


def check_file(where, name):
    check(name in shipped, f'{where} names {name or "no file"}, which the build ships to Windows\\media')
    if name in shipped:
        check(is_pcm_wave(sounds / name), f'{where}: {name} is a PCM wave file')


for event in ('SystemStart', 'SystemExit'):
    for value in ('.Current', '.Default'):
        match = re.search(r'^HKCU,"AppEvents\\Schemes\\Apps\\\.Default\\' + event + r'\\' + re.escape(value) +
                          r'","",0x00020000,"([^"]*)"', hive, re.M)
        check(match is not None, f'the default user hive has {event}\\{value}')
        if match:
            path = match.group(1)
            name = path[len('%SystemRoot%\\media\\'):] if path.lower().startswith('%systemroot%\\media\\') else ''
            check_file(f'the default user hive {event}\\{value}', name)
    match = re.search(r'\{ L"' + event + r'", L"%SystemRoot%\\\\Media\\\\([^"]+)" \}', wizard)
    check(match is not None, f'setup sets {event}')
    if match:
        check_file(f'setup {event}', match.group(1))

print('startup shutdown sounds: ' + ('FAIL' if failures else 'PASS'))
sys.exit(1 if failures else 0)
