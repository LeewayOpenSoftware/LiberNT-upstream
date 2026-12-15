# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The monitor PDO of the video port does not fail a device set-power request
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The rule comes from the Microsoft Learn page "IRP_MN_SET_POWER": function and
# filter drivers must not fail a request to set a device power state, and the
# bus driver can fail only a device power-up request when the device is removed
# or in the process of being removed. The monitor PDO is the bus driver for the
# monitor.

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    match = re.search(r"\n" + name + r"\(\n", source)
    start = source.rindex("\n\n", 0, match.start()) + 2
    return source[start:source.index("\n}\n", match.start()) + 3]


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
dispatch = (args.root / "subsystems/win/win32k/drivers/videoprt/dispatch.c").read_text()

fixture = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define IN
#define NTAPI
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN, UCHAR;
typedef uint32_t ULONG;
typedef int32_t NTSTATUS;
typedef enum { PowerSystemUnspecified, PowerSystemWorking, PowerSystemSleeping1, PowerSystemSleeping2, PowerSystemSleeping3 } SYSTEM_POWER_STATE;
typedef enum { PowerDeviceUnspecified, PowerDeviceD0, PowerDeviceD1, PowerDeviceD2, PowerDeviceD3, PowerDeviceMaximum } DEVICE_POWER_STATE;
typedef union { SYSTEM_POWER_STATE SystemState; DEVICE_POWER_STATE DeviceState; } POWER_STATE;
typedef enum { SystemPowerState, DevicePowerState } POWER_STATE_TYPE;
typedef enum { VideoPowerUnspecified, VideoPowerOn, VideoPowerStandBy, VideoPowerSuspend, VideoPowerOff, VideoPowerHibernate, VideoPowerShutdown } VIDEO_POWER_STATE, *PVIDEO_POWER_STATE;
typedef struct { ULONG Length; ULONG DPMSVersion; ULONG PowerState; } VIDEO_POWER_MANAGEMENT, *PVIDEO_POWER_MANAGEMENT;
typedef struct { UCHAR MinorFunction; struct { struct { POWER_STATE_TYPE Type; POWER_STATE State; } Power; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct { struct { NTSTATUS Status; } IoStatus; IO_STACK_LOCATION Stack; } IRP, *PIRP;
typedef struct { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { BOOLEAN Fdo; } VIDEO_PORT_COMMON_EXTENSION, *PVIDEO_PORT_COMMON_EXTENSION;
typedef struct { struct { PVOID HwGetPowerState, HwSetPowerState; } CallbackSnapshot; } VIDEO_PORT_DRIVER_EXTENSION;
typedef struct { VIDEO_PORT_COMMON_EXTENSION Common; VIDEO_PORT_DRIVER_EXTENSION *DriverExtension; PDEVICE_OBJECT NextDeviceObject;
                 VIDEO_POWER_STATE CurrentPowerState; ULONG DpmsVersion; } VIDEO_PORT_DEVICE_EXTENSION, *PVIDEO_PORT_DEVICE_EXTENSION;
typedef struct { VIDEO_PORT_COMMON_EXTENSION Common; ULONG ChildId; PVIDEO_PORT_DEVICE_EXTENSION ParentDeviceExtension;
                 VIDEO_POWER_STATE CurrentPowerState; ULONG DpmsVersion; } VIDEO_PORT_CHILD_EXTENSION, *PVIDEO_PORT_CHILD_EXTENSION;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_NOT_SUPPORTED ((NTSTATUS)0xC00000BB)
#define IRP_MN_WAIT_WAKE 0
#define IRP_MN_SET_POWER 2
#define IRP_MN_QUERY_POWER 3
#define IO_NO_INCREMENT 0
#define DISPLAY_ADAPTER_HW_ID 0xFFFFFFFF
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define WARN_(...) ((void)0)
#define TRACE_(...) ((void)0)
#define DPRINT(...) ((void)0)
#define DPRINT1(...) ((void)0)

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static NTSTATUS MiniportStatus;
static int MiniportCalls, Forwarded, Completed, PowerStateSet;
static NTSTATUS CompletedStatus;
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP Irp) { return &Irp->Stack; }
static NTSTATUS VpMiniportPowerOperation(PVIDEO_PORT_DEVICE_EXTENSION Extension, ULONG HwId, BOOLEAN Set, PVIDEO_POWER_MANAGEMENT Request)
{
    (void)Extension; (void)HwId; (void)Set; (void)Request;
    MiniportCalls++;
    return MiniportStatus;
}
static VOID PoSetPowerState(PDEVICE_OBJECT Device, POWER_STATE_TYPE Type, POWER_STATE State) { (void)Device; (void)Type; (void)State; PowerStateSet++; }
static VOID PoStartNextPowerIrp(PIRP Irp) { (void)Irp; }
static VOID IoCompleteRequest(PIRP Irp, int Boost) { (void)Boost; Completed++; CompletedStatus = Irp->IoStatus.Status; }
static VOID IoSkipCurrentIrpStackLocation(PIRP Irp) { (void)Irp; }
static NTSTATUS PoCallDriver(PDEVICE_OBJECT Device, PIRP Irp) { (void)Device; (void)Irp; Forwarded++; return STATUS_SUCCESS; }
"""
fixture += function(dispatch, "VpTranslateDevicePowerState") + function(dispatch, "IntVideoPortDispatchPower")
fixture += r"""
static VIDEO_PORT_DRIVER_EXTENSION Driver;
static DEVICE_OBJECT Lower;
static VIDEO_PORT_DEVICE_EXTENSION Adapter;
static VIDEO_PORT_CHILD_EXTENSION Monitor;
static DEVICE_OBJECT MonitorDevice = { &Monitor };

static NTSTATUS Send(PDEVICE_OBJECT Device, UCHAR Minor, POWER_STATE_TYPE Type, int State, NTSTATUS Miniport)
{
    IRP Irp;
    memset(&Irp, 0, sizeof(Irp));
    Irp.IoStatus.Status = STATUS_NOT_SUPPORTED;
    Irp.Stack.MinorFunction = Minor;
    Irp.Stack.Parameters.Power.Type = Type;
    if (Type == DevicePowerState)
        Irp.Stack.Parameters.Power.State.DeviceState = (DEVICE_POWER_STATE)State;
    else
        Irp.Stack.Parameters.Power.State.SystemState = (SYSTEM_POWER_STATE)State;
    MiniportStatus = Miniport;
    MiniportCalls = Forwarded = Completed = PowerStateSet = 0;
    CompletedStatus = 0;
    return IntVideoPortDispatchPower(Device, &Irp);
}

int main(void)
{
    static int GetPower, SetPower;

    Driver.CallbackSnapshot.HwGetPowerState = &GetPower;
    Driver.CallbackSnapshot.HwSetPowerState = &SetPower;
    Adapter.Common.Fdo = TRUE;
    Adapter.DriverExtension = &Driver;
    Adapter.NextDeviceObject = &Lower;
    Adapter.CurrentPowerState = VideoPowerOn;
    Monitor.Common.Fdo = FALSE;
    Monitor.ParentDeviceExtension = &Adapter;
    Monitor.CurrentPowerState = VideoPowerOn;

    Case = "monitor set to D3 and the miniport fails";
    CHECK(Send(&MonitorDevice, IRP_MN_SET_POWER, DevicePowerState, PowerDeviceD3, STATUS_UNSUCCESSFUL) == STATUS_SUCCESS);
    CHECK(MiniportCalls == 1 && Completed == 1);
    CHECK(CompletedStatus == STATUS_SUCCESS);
    CHECK(Monitor.CurrentPowerState == VideoPowerOn);

    Case = "monitor set to D3 and the miniport succeeds";
    CHECK(Send(&MonitorDevice, IRP_MN_SET_POWER, DevicePowerState, PowerDeviceD3, STATUS_SUCCESS) == STATUS_SUCCESS);
    CHECK(Completed == 1 && CompletedStatus == STATUS_SUCCESS && Monitor.CurrentPowerState == VideoPowerOff);

    printf("videoprt monitor power: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
