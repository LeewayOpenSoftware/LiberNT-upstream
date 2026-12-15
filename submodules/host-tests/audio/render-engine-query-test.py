# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that client queries of the shared render engine never take the lock its mixer waits on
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
source = (Path(args.root) / 'dll/win32/mmdevapi/reactos_render_engine.c').read_text()

STUBBED = {'lock_endpoint', 'unlock_endpoint', 'query_performance_time_100ns'}
ENTRY = ['reactos_shared_render_get_padding', 'reactos_shared_render_get_position', 'reactos_shared_render_reset']


def fail(what):
    print('FAIL ' + what)
    print('render engine query: FAIL')
    sys.exit(1)


functions = {}
for match in re.finditer(r'(?m)^(\w+)\(', source):
    name = match.group(1)
    start = source.rfind('\n', 0, source.rfind('\n', 0, match.start())) + 1
    end = source.find('\n}\n', match.start())
    if end < 0 or name in functions:
        continue
    text = source[start:end + 3]
    if '{' in text and not text.lstrip().startswith('#'):
        functions[name] = text

wanted, queue = [], list(ENTRY)
while queue:
    name = queue.pop()
    if name in wanted or name in STUBBED:
        continue
    if name not in functions:
        fail(name + ' found in reactos_render_engine.c')
    wanted.append(name)
    for called in re.findall(r'\b(\w+)\s*\(', functions[name]):
        if called in functions and called not in wanted:
            queue.append(called)

structs = ''
for name in ('shared_render_slot', 'shared_render_region', 'reactos_shared_render_client'):
    match = re.search(r'(?ms)^struct ' + name + r'\n\{.*?^\};\n', source)
    if match is None:
        fail('struct ' + name + ' found')
    structs += match.group(0) + '\n'
defines = ''.join(line + '\n' for line in source.splitlines() if line.startswith('#define RENDER_'))
prototypes = ''.join(re.sub(r'\n\{.*', ';\n', functions[name], flags=re.S) for name in wanted)
bodies = ''.join(functions[name] + '\n' for name in reversed(wanted))
sequence = re.search(r'(?m)^\s+LONG (\w*sequence\w*);', structs)
abandoned = r'''
    Slot->started = FALSE;
    Slot->''' + sequence.group(1) + r''' = 41;
    reactos_shared_render_reset(&Client);
    ReaderLocks = 0;
    hr = reactos_shared_render_get_position(&Client, &Position, &Qpc);
    Check(hr == S_OK && Position == 0 && Qpc == 4242 && ReaderLocks == 0,
          "after an update abandoned by a dead writer, the next update lets GetPosition read without the lock");
''' if sequence else r'''
    Check(0, "after an update abandoned by a dead writer, the next update lets GetPosition read without the lock");
'''

program = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef int BOOL;
typedef int32_t LONG, HRESULT;
typedef uint32_t DWORD, UINT32;
typedef uint64_t UINT64;
typedef uint16_t WORD;
typedef uint8_t BYTE;
typedef void *HANDLE;
typedef struct { DWORD dwLowDateTime, dwHighDateTime; } FILETIME;
typedef struct { DWORD Data1; WORD Data2, Data3; BYTE Data4[8]; } GUID;
typedef struct { WORD wFormatTag, nChannels; DWORD nSamplesPerSec, nAvgBytesPerSec; WORD nBlockAlign, wBitsPerSample, cbSize; } WAVEFORMATEX;
typedef struct { WAVEFORMATEX Format; union { WORD wValidBitsPerSample; } Samples; DWORD dwChannelMask; GUID SubFormat; } WAVEFORMATEXTENSIBLE;
#define TRUE 1
#define FALSE 0
#define S_OK ((HRESULT)0)
#define S_FALSE ((HRESULT)1)
#define E_INVALIDARG ((HRESULT)0x80070057)
#define AUDCLNT_E_NOT_STOPPED ((HRESULT)0x88890005)
#define AUDCLNT_E_DEVICE_INVALIDATED ((HRESULT)0x88890004)
#define SUCCEEDED(hr) ((HRESULT)(hr) >= 0)
#define FAILED(hr) ((HRESULT)(hr) < 0)
#define ZeroMemory(p, n) memset((p), 0, (n))
#define CopyMemory(d, s, n) memcpy((d), (s), (n))
#define MemoryBarrier() __atomic_thread_fence(__ATOMIC_SEQ_CST)
#define YieldProcessor() ((void)0)
#define min(a, b) ((a) < (b) ? (a) : (b))
static LONG InterlockedIncrement(volatile LONG *p) { return __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST); }
static LONG InterlockedDecrement(volatile LONG *p) { return __atomic_sub_fetch(p, 1, __ATOMIC_SEQ_CST); }
static LONG InterlockedExchange(volatile LONG *p, LONG v) { return __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST); }
static LONG InterlockedExchangeAdd(volatile LONG *p, LONG v) { return __atomic_fetch_add(p, v, __ATOMIC_SEQ_CST); }
static LONG InterlockedCompareExchange(volatile LONG *p, LONG v, LONG c) { __atomic_compare_exchange_n(p, &c, v, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST); return c; }
static BOOL SetEvent(HANDLE h) { (void)h; return TRUE; }

''' + defines + structs + r'''
struct local_render_endpoint
{
    struct shared_render_region *region;
    HANDLE mutex;
    HANDLE wake_event;
};

static pthread_mutex_t EngineLock = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t SignalLock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t SignalCond = PTHREAD_COND_INITIALIZER;
static pthread_t Writer;
static volatile int WriterRunning, MidUpdate, ReaderWaiting;
static int ReaderLocks;

static void Raise(volatile int *Flag)
{
    pthread_mutex_lock(&SignalLock);
    *Flag = 1;
    pthread_cond_broadcast(&SignalCond);
    pthread_mutex_unlock(&SignalLock);
}

static void Await(volatile int *Flag)
{
    pthread_mutex_lock(&SignalLock);
    while (!*Flag)
        pthread_cond_wait(&SignalCond, &SignalLock);
    pthread_mutex_unlock(&SignalLock);
}

static BOOL lock_endpoint(struct local_render_endpoint *endpoint)
{
    (void)endpoint;
    if (!WriterRunning || !pthread_equal(pthread_self(), Writer))
    {
        ReaderLocks++;
        Raise(&ReaderWaiting);
    }
    pthread_mutex_lock(&EngineLock);
    return TRUE;
}

static void unlock_endpoint(struct local_render_endpoint *endpoint)
{
    (void)endpoint;
    pthread_mutex_unlock(&EngineLock);
}

static UINT64 query_performance_time_100ns(void)
{
    if (WriterRunning && pthread_equal(pthread_self(), Writer))
    {
        Raise(&MidUpdate);
        Await(&ReaderWaiting);
        return 999;
    }
    return 4242;
}

''' + prototypes + bodies + r'''
static struct shared_render_region Region;
static struct local_render_endpoint Endpoint = {&Region};
static struct reactos_shared_render_client Client = {&Endpoint, 3, 77, 5, NULL};
static int Failures;

static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}

static void *RunReset(void *Parameter)
{
    (void)Parameter;
    reactos_shared_render_reset(&Client);
    return NULL;
}

int main(void)
{
    struct shared_render_slot *Slot = &Region.clients[3];
    UINT32 Padding = 0;
    UINT64 Position = 0, Qpc = 0;
    HRESULT hr;

    Region.exclusive_generation = 5;
    Region.token_seed = 77;
    Slot->occupied = TRUE;
    Slot->token = 77;
    Slot->started = TRUE;
    Slot->capacity_frames = 4096;
    Slot->queued_frames = 321;
    Slot->position = 12345;
    Slot->qpc_time = 555;

    ReaderLocks = 0;
    hr = reactos_shared_render_get_padding(&Client, &Padding);
    Check(hr == S_OK && Padding == 321, "GetCurrentPadding returns the frames the client has queued");
    Check(ReaderLocks == 0, "GetCurrentPadding does not take the lock the mixer waits on");

    ReaderLocks = 0;
    hr = reactos_shared_render_get_position(&Client, &Position, &Qpc);
    Check(hr == S_OK && Position == 12345 && Qpc == 555, "GetPosition returns the position and its time");
    Check(ReaderLocks == 0, "GetPosition does not take the lock the mixer waits on");

    Region.exclusive_generation = 6;
    hr = reactos_shared_render_get_padding(&Client, &Padding);
    Check(hr == AUDCLNT_E_DEVICE_INVALIDATED, "a client preempted by an exclusive stream is invalidated");
    hr = reactos_shared_render_get_position(&Client, &Position, &Qpc);
    Check(hr == AUDCLNT_E_DEVICE_INVALIDATED, "GetPosition of a preempted client is invalidated");
    Region.exclusive_generation = 5;

    Slot->started = FALSE;
    Position = Qpc = 0;
    WriterRunning = 1;
    pthread_create(&Writer, NULL, RunReset, NULL);
    Await(&MidUpdate);
    hr = reactos_shared_render_get_position(&Client, &Position, &Qpc);
    Raise(&ReaderWaiting);
    pthread_join(Writer, NULL);
    WriterRunning = 0;
    Check(hr == S_OK, "GetPosition during a reset succeeds");
    Check((Position == 12345 && Qpc == 555) || (Position == 0 && Qpc == 999),
          "GetPosition during a reset returns a position and the time of that same position");
    Check(Slot->position == 0 && Slot->qpc_time == 999, "the reset itself completes");
''' + abandoned + r'''

    printf("render engine query: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wno-unused-function', '-pthread', '-o', str(temp / 'test'),
                            str(temp / 'test.c')], capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        fail('the fixture builds')
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
