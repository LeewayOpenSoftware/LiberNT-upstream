# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Process manager tests
# COPYRIGHT:   Copyright 2026 LiberNT

host_extract("${CMAKE_CURRENT_BINARY_DIR}/thread_stack.h" SOURCE "${LIBERNT_HOST_SOURCE_ROOT}/ntos/ps/psprocess.c"
    FUNCTIONS PspReserveUserStack PspAllocateUserStack)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/thread_create.h" SOURCE "${LIBERNT_HOST_SOURCE_ROOT}/ntos/ps/psthread.c"
    FUNCTIONS PspOpenThreadTarget? PspCreateWow64ThreadFromContext PspCreateWow64ThreadState PspCreateThreadOnNewStack?
              NtCreateThreadEx)
host_c_test(NAME ps.thread_target SOURCE t_thread_target.c COMPONENT ntoskrnl INCLUDES "${CMAKE_CURRENT_BINARY_DIR}"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/thread_stack.h" "${CMAKE_CURRENT_BINARY_DIR}/thread_create.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/thread_outputs.h" SOURCE "${LIBERNT_HOST_SOURCE_ROOT}/ntos/ps/psthread.c"
    FUNCTIONS PspUserThreadStartup PspReportThreadCreation PspStartTerminatedThread? PspCreateThread PspOpenThreadTarget?
              PspCreateWow64ThreadState PspCreateThreadOnNewStack? NtCreateThreadEx)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/thread_attributes.h" SOURCE "${LIBERNT_HOST_SOURCE_ROOT}/ntos/ps/psuserprocess.c"
    FUNCTIONS PspCheckThreadAttributes? PspApplyThreadAttributes)
host_c_test(NAME ps.thread_outputs SOURCE t_thread_outputs.c COMPONENT ntoskrnl INCLUDES "${CMAKE_CURRENT_BINARY_DIR}"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/thread_outputs.h" "${CMAKE_CURRENT_BINARY_DIR}/thread_attributes.h")
