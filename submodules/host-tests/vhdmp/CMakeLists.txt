# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Virtual hard disk driver host regression tests
# COPYRIGHT:   Copyright 2026 LiberNT

host_extract(${CMAKE_CURRENT_BINARY_DIR}/vhdmp_flush_code.h
    SOURCE ${LIBERNT_HOST_SOURCE_ROOT}/drivers/storage/vhdmp/vhdmp.c
    FUNCTIONS VhdmpCompleteIrp VhdmpQueueSrb VhdmpWorker VhdmpDispatch)
host_c_test(NAME vhdmp.flush_ordering SOURCE t_flush_ordering.c COMPONENT vhdmp
    SOURCES ${CMAKE_CURRENT_BINARY_DIR}/vhdmp_flush_code.h
    INCLUDES ${CMAKE_CURRENT_BINARY_DIR})
host_c_test(NAME vhdmp.port_count SOURCE t_port_count.c COMPONENT vhdmp)
host_c_test(NAME vhdmp.volume_owner SOURCE t_volume_owner.c COMPONENT vhdmp LIBS $<TARGET_OBJECTS:ke_rtl_tables>
    SOURCES ${LIBERNT_HOST_SOURCE_ROOT}/sdk/lib/rtl/sd.c ${LIBERNT_HOST_SOURCE_ROOT}/sdk/lib/rtl/acl.c
    INCLUDES ${LIBERNT_HOST_SOURCE_ROOT}/sdk/lib/rtl)
