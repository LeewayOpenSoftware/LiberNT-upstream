# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that a WaveRT half is refilled only once the hardware has left it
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
root = Path(args.root) / 'dll/win32/mmdevapi'
wdmaud = (root / 'libernt_wdmaud.c').read_text()
wavert = (root / 'reactos_wavert.h').read_text()


def fail(what):
    print('FAIL ' + what)
    print('wavert cyclic refill: FAIL')
    sys.exit(1)


def extract(text, pattern, what):
    match = re.search(pattern, text, re.S | re.M)
    if match is None:
        fail(what + ' found')
    return match.group(0) + '\n'


refill = extract(wdmaud, r'^static BOOL refill_cyclic_period\(.*?^\}\n', 'refill_cyclic_period')
helper = extract(wavert, r'^#define REACTOS_RT_NOTIFICATION_COUNT \d+\n', 'REACTOS_RT_NOTIFICATION_COUNT')
helper += extract(wavert, r'^struct reactos_wavert_position\n\{.*?^\};\n', 'struct reactos_wavert_position')
helper += extract(wavert, r'^static BOOL reactos_wavert_cyclic_position\(.*?^\}\n', 'reactos_wavert_cyclic_position')

program = r'''
#include <stdint.h>
#include <stdio.h>
typedef int BOOL;
typedef uint32_t UINT32, DWORD;
typedef uint64_t UINT64;
#define TRUE 1
#define FALSE 0
#define ERROR_NOT_ENOUGH_MEMORY 8
#define min(a, b) ((a) < (b) ? (a) : (b))
typedef struct { UINT64 PlayOffset, WriteOffset; } KSAUDIO_POSITION;
''' + helper + r'''
struct reactos_stream
{
    BOOL rt_enabled, rt_packet_mode, started, rt_client_writes, rt_refill_ready;
    UINT32 rt_period_frames, device_frame_size, rt_period_index, rt_period_queued_frames[REACTOS_RT_NOTIFICATION_COUNT];
    UINT32 padding, render_ring_frames;
    UINT64 position, completed_render_frames, position_qpc_100ns;
    DWORD render_error;
};

static KSAUDIO_POSITION Cursor;
static int Fills, FilledPeriod;

static BOOL query_wavert_position(struct reactos_stream *stream, KSAUDIO_POSITION *position)
{
    (void)stream;
    *position = Cursor;
    return TRUE;
}

static BOOL advance_client_periods(struct reactos_stream *stream, const KSAUDIO_POSITION *position, BOOL notified)
{
    (void)stream; (void)position; (void)notified;
    return FALSE;
}

static UINT64 query_performance_time_100ns(void) { return 1; }

static BOOL fill_wavert_period_at(struct reactos_stream *stream, UINT32 period, UINT32 offset)
{
    UINT32 frames = min(stream->rt_period_frames - offset, stream->render_ring_frames);
    Fills++;
    FilledPeriod = (int)period;
    stream->render_ring_frames -= frames;
    stream->rt_period_queued_frames[period] = offset + frames;
    return TRUE;
}

''' + refill + r'''
static int Failures;

static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}

static void Prepare(struct reactos_stream *Stream, UINT64 Play, UINT64 Write)
{
    struct reactos_stream Fresh = {0};
    Fresh.rt_enabled = Fresh.started = TRUE;
    Fresh.rt_period_frames = 480;
    Fresh.device_frame_size = 4;
    Fresh.rt_period_index = 1;
    Fresh.rt_period_queued_frames[0] = 480;
    Fresh.rt_period_queued_frames[1] = 480;
    Fresh.padding = 960;
    Fresh.render_ring_frames = 480;
    *Stream = Fresh;
    Cursor.PlayOffset = Play;
    Cursor.WriteOffset = Write;
    Fills = 0;
    FilledPeriod = -1;
}

int main(void)
{
    struct reactos_stream Stream;
    BOOL Advanced;

    Prepare(&Stream, 3776, 193);
    Advanced = refill_cyclic_period(&Stream, FALSE);
    Check(!Advanced && Stream.rt_period_index == 1,
          "a check without a notification does not end a half the link is still playing");
    Check(Fills == 0, "a check without a notification leaves the playing half's tail alone");
    Check(Stream.completed_render_frames == 0 && Stream.padding == 960,
          "a check without a notification completes nothing early");

    Prepare(&Stream, 3776, 193);
    Advanced = refill_cyclic_period(&Stream, TRUE);
    Check(Advanced && Stream.rt_period_index == 0, "the notification of a fetched half ends it");
    Check(Fills == 1 && FilledPeriod == 1, "the notification refills the fetched half");
    Check(Stream.completed_render_frames == 480, "the notification completes the fetched half");

    Prepare(&Stream, 64, 321);
    Advanced = refill_cyclic_period(&Stream, FALSE);
    Check(Advanced && Stream.rt_period_index == 0, "a check after the link left the half ends it");
    Check(Fills == 1 && FilledPeriod == 1, "a check after the link left the half refills it");

    Prepare(&Stream, 2900, 3157);
    Advanced = refill_cyclic_period(&Stream, FALSE);
    Check(!Advanced && Fills == 0, "a check in the middle of a half changes nothing");

    Prepare(&Stream, 1856, 2113);
    Advanced = refill_cyclic_period(&Stream, FALSE);
    Check(!Advanced && Stream.rt_period_index == 1 && Fills == 0,
          "a check after an early notification does not step back into the half the link is leaving");

    printf("wavert cyclic refill: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wno-unused-function', '-o', str(temp / 'test'),
                            str(temp / 'test.c')], capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        fail('the fixture builds')
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
