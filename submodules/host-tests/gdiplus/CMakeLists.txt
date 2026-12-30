# PROJECT:     LiberNT host tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check HBITMAP header queries, pixel copies and cleanup in GDI+
# COPYRIGHT:   Copyright 2026 LiberNT
host_extract(${CMAKE_CURRENT_BINARY_DIR}/bitmap_read.h
    SOURCE ${LIBERNT_HOST_SOURCE_ROOT}/dll/win32/gdiplus/image.c
    BLOCKS "            hdc = CreateCompatibleDC(NULL)" "            GdipBitmapUnlockBits(*bitmap, &lockeddata)")
add_executable(gdiplus_bitmap_read t_bitmap_read.c ${CMAKE_CURRENT_BINARY_DIR}/bitmap_read.h)
target_include_directories(gdiplus_bitmap_read PRIVATE ${CMAKE_CURRENT_BINARY_DIR})
add_test(NAME gdiplus.bitmap_read COMMAND gdiplus_bitmap_read)

host_c_test(NAME gdiplus.metafile_counts SOURCE t_metafile_counts.c
    INCLUDES ${LIBERNT_HOST_SOURCE_ROOT}/dll/win32/gdiplus ${LIBERNT_HOST_SOURCE_ROOT}/sdk/include/wine
    DEFINES __WINESRC__ _USE_MATH_DEFINES _WINSOCK2API_ _WINSOCKAPI_)

host_c_test(NAME gdiplus.blank_line SOURCE t_blank_line.c
    INCLUDES ${LIBERNT_HOST_SOURCE_ROOT}/dll/win32/gdiplus ${LIBERNT_HOST_SOURCE_ROOT}/sdk/include/wine
    DEFINES __WINESRC__ _USE_MATH_DEFINES _WINSOCK2API_ _WINSOCKAPI_ LIBS m)
