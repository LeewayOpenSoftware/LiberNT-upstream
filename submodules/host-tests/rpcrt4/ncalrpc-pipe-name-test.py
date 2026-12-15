# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that a local RPC endpoint maps to a pipe name WaitNamedPipe can find
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
transport = (Path(args.root) / 'dll/win32/rpcrt4/rpc_transport.c').read_text()

match = re.search(r'(?ms)^static char \*ncalrpc_pipe_name\(const char \*endpoint\)\n\{.*?^\}\n', transport)
if match is None:
    print('FAIL ncalrpc_pipe_name found')
    print('ncalrpc pipe name: FAIL')
    sys.exit(1)

program = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define I_RpcAllocate malloc
''' + match.group(0) + r'''
static int Failures;

static void Check(const char *Endpoint, const char *Expected, const char *What)
{
    char *Name = ncalrpc_pipe_name(Endpoint);
    if (strcmp(Name, Expected))
    {
        printf("FAIL %s: %s\n", What, Name);
        Failures++;
    }
    free(Name);
}

int main(void)
{
    Check("irpcss", "\\\\.\\pipe\\lrpc\\irpcss", "a plain endpoint keeps its name");
    Check("\\pipe\\OLE_00000210", "\\\\.\\pipe\\lrpc\\pipe\\OLE_00000210",
          "a COM apartment endpoint maps to a pipe name with no empty component");
    Check("a\\\\b", "\\\\.\\pipe\\lrpc\\a\\b", "repeated separators inside an endpoint collapse");
    printf("ncalrpc pipe name: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=c11', '-Wall', '-o', str(temp / 'test'), str(temp / 'test.c')],
                           capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        print('ncalrpc pipe name: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
