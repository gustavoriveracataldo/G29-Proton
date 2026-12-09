/* SPDX-License-Identifier: LGPL-2.1-or-later
 *
 * Read-only Windows/Wine HID probe (G29 by default). Build with MinGW:
 * x86_64-w64-mingw32-gcc -std=c99 -Wall -Wextra -Werror -O2 tools/g29_probe.c \
 *     -o g29_probe.exe -lhid -luser32
 *
 * Run g29_probe.exe [--device VVVV:PPPP] [--seconds 1..10] [--output FILE].
 * For Proton's console wrapper, --output Z:/path/to/probe.txt records stdout
 * directly in a file; the parent directory must already exist. Enumerates only
 * the requested VID/PID (default 046d:c24f) through Raw Input, prints HID caps,
 * reads an initial cached GET_INPUT_REPORT snapshot with bounded overlapped
 * I/O, then observes WM_INPUT reports for a bounded interval. WM_INPUT needs
 * a device event; no event sample is fabricated if the pedals stay still.
 * No output reports, feature reports, Force Feedback commands or device
 * configuration changes are sent. Raw Input registration is process-local
 * and explicitly removed before exit. Exit 0 means the requested device was enumerated;
 * report arrival and successful cap parsing are reported separately.
 */

#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0600
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winioctl.h>
#include <hidsdi.h>
#include <hidpi.h>
#include <hidclass.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct probe_device
{
    HANDLE raw_handle;
    PHIDP_PREPARSED_DATA preparsed;
    HIDP_CAPS caps;
    PHIDP_VALUE_CAPS value_caps;
    USHORT value_count;
    unsigned int event_samples;
    unsigned int snapshot_samples;
    ULONGLONG last_event_sample_tick;
    int caps_valid;
};

static struct probe_device *probe_devices;
static UINT probe_device_count;
static unsigned int requested_vendor = 0x046d;
static unsigned int requested_product = 0xc24f;
static const char *device_label = "G29";

static int parse_device_id(const char *text)
{
    unsigned int values[2] = {0, 0};
    size_t part, digit;

    if (strlen(text) != 9 || text[4] != ':') return 0;
    for (part = 0; part < 2; ++part)
        for (digit = 0; digit < 4; ++digit)
        {
            unsigned int value;
            char character = text[part * 5 + digit];
            if (character >= '0' && character <= '9') value = character - '0';
            else if (character >= 'a' && character <= 'f') value = character - 'a' + 10;
            else if (character >= 'A' && character <= 'F') value = character - 'A' + 10;
            else return 0;
            values[part] = (values[part] << 4) | value;
        }
    requested_vendor = values[0];
    requested_product = values[1];
    if (requested_vendor == 0x046d && requested_product == 0xc24f) device_label = "G29";
    else if (requested_vendor == 0x2341 && requested_product == 0x8036) device_label = "Arduino";
    else device_label = "HID";
    return 1;
}

static const HIDP_VALUE_CAPS *find_value_cap(const struct probe_device *device, USHORT usage)
{
    USHORT i;
    for (i = 0; i < device->value_count; ++i)
    {
        const HIDP_VALUE_CAPS *cap = &device->value_caps[i];
        if (cap->UsagePage != 0x01) continue;
        if (cap->IsRange && usage >= cap->Range.UsageMin && usage <= cap->Range.UsageMax) return cap;
        if (!cap->IsRange && cap->NotRange.Usage == usage) return cap;
    }
    return NULL;
}

static int64_t interpreted_value(ULONG value, const HIDP_VALUE_CAPS *cap)
{
    if (cap && cap->LogicalMin < 0 && cap->BitSize > 0 && cap->BitSize <= 32)
    {
        if (cap->BitSize == 32) return (int32_t)value;
        if (value & ((ULONG)1 << (cap->BitSize - 1)))
            return (int64_t)value - ((int64_t)1 << cap->BitSize);
    }
    return value;
}

static void print_report(struct probe_device *device, UINT index, BYTE *report, UINT length,
                         const char *source, unsigned int sample_number)
{
    static const struct { USHORT usage; const char *name; } axes[] =
    {
        {0x30, "X"}, {0x31, "Y"}, {0x32, "Z"}, {0x33, "Rx"},
        {0x34, "Ry"}, {0x35, "Rz"}, {0x36, "Slider"}, {0x37, "Dial"}
    };
    size_t i;
    UINT byte;

    printf("%s[%u] %s sample %u: length=%u bytes=", device_label, index, source, sample_number, length);
    for (byte = 0; byte < length && byte < 64; ++byte) printf("%02x", report[byte]);
    if (length > 64) printf("...");
    putchar('\n');
    for (i = 0; i < sizeof(axes) / sizeof(axes[0]); ++i)
    {
        ULONG value = 0;
        const HIDP_VALUE_CAPS *cap = find_value_cap(device, axes[i].usage);
        NTSTATUS status = HidP_GetUsageValue(HidP_Input, 0x01, cap ? cap->LinkCollection : 0,
                                             axes[i].usage, &value, device->preparsed,
                                             (PCHAR)report, length);
        if (status == HIDP_STATUS_SUCCESS)
            printf("  %-2s UsagePage=0x0001 Usage=0x%04x raw=%lu logical=%" PRId64 "\n",
                   axes[i].name, axes[i].usage, (unsigned long)value, interpreted_value(value, cap));
        else
            printf("  %-2s UsagePage=0x0001 Usage=0x%04x unavailable status=0x%08lx\n",
                   axes[i].name, axes[i].usage, (unsigned long)status);
    }
}

static void handle_raw_input(HRAWINPUT input)
{
    UINT size = 0, received, i;
    RAWINPUT *raw;
    size_t prefix = offsetof(RAWINPUT, data.hid.bRawData);

    if (GetRawInputData(input, RID_INPUT, NULL, &size, sizeof(RAWINPUTHEADER)) == (UINT)-1) return;
    if (size < sizeof(RAWINPUTHEADER)) return;
    raw = malloc(size);
    if (!raw) return;
    received = GetRawInputData(input, RID_INPUT, raw, &size, sizeof(RAWINPUTHEADER));
    if (received == (UINT)-1 || received < prefix || raw->header.dwType != RIM_TYPEHID) goto done;
    if (!raw->data.hid.dwCount || !raw->data.hid.dwSizeHid) goto done;
    if ((size_t)raw->data.hid.dwCount > (received - prefix) / raw->data.hid.dwSizeHid) goto done;
    for (i = 0; i < probe_device_count; ++i)
    {
        struct probe_device *device = &probe_devices[i];
        if (device->raw_handle != raw->header.hDevice || !device->caps_valid) continue;
        /* Sample throughout the interval instead of filling the log with the
         * first few milliseconds of one axis movement. */
        if (device->event_samples < 40 &&
            (!device->event_samples || GetTickCount64() - device->last_event_sample_tick >= 250))
        {
            device->last_event_sample_tick = GetTickCount64();
            print_report(device, i, raw->data.hid.bRawData, raw->data.hid.dwSizeHid,
                         "WM_INPUT", ++device->event_samples);
        }
        break;
    }
done:
    free(raw);
}

static LRESULT CALLBACK probe_window_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == WM_INPUT) handle_raw_input((HRAWINPUT)lparam);
    /* DefWindowProc also performs the required foreground WM_INPUT cleanup. */
    return DefWindowProcW(window, message, wparam, lparam);
}

struct snapshot_request
{
    OVERLAPPED overlapped;
    BYTE *report;
    DWORD transferred;
};

/* Return false only when cancellation has not completed. In that exceptional
 * case retain the HANDLE, OVERLAPPED, event and buffer until process exit:
 * freeing any of them while a driver can still complete would be unsafe.
 */
static int read_input_snapshot(HANDLE handle, struct probe_device *device, UINT index)
{
    struct snapshot_request *request;
    DWORD error, wait_result, length = device->caps.InputReportByteLength;
    BOOL complete;

    if (!device->caps_valid || !length) return 1;
    request = calloc(1, sizeof(*request));
    if (!request) return 1;
    request->report = calloc(length, 1);
    request->overlapped.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!request->report || !request->overlapped.hEvent) goto cleanup;
    /* Select the actual axis input ReportID; synthetic Wine G29 defaults to 1. */
    request->report[0] = device->value_count ? device->value_caps[0].ReportID : 1;
    complete = DeviceIoControl(handle, IOCTL_HID_GET_INPUT_REPORT, NULL, 0,
                               request->report, length, &request->transferred, &request->overlapped);
    if (!complete)
    {
        error = GetLastError();
        if (error != ERROR_IO_PENDING)
        {
            printf("%s[%u] GET_INPUT_REPORT failed: error=%lu\n", device_label, index, (unsigned long)error);
            goto cleanup;
        }
        wait_result = WaitForSingleObject(request->overlapped.hEvent, 1000);
        if (wait_result != WAIT_OBJECT_0)
        {
            printf("%s[%u] GET_INPUT_REPORT did not complete within 1000 ms; cancelling.\n", device_label, index);
            CancelIoEx(handle, &request->overlapped);
            if (WaitForSingleObject(request->overlapped.hEvent, 200) != WAIT_OBJECT_0)
            {
                printf("%s[%u] cancellation still pending; keeping request storage alive until process exit.\n", device_label, index);
                return 0;
            }
        }
    }
    complete = GetOverlappedResult(handle, &request->overlapped, &request->transferred, FALSE);
    if (!complete)
    {
        error = GetLastError();
        if (error == ERROR_IO_INCOMPLETE)
        {
            CancelIoEx(handle, &request->overlapped);
            printf("%s[%u] GET_INPUT_REPORT remains pending; keeping request storage alive until process exit.\n", device_label, index);
            return 0;
        }
        printf("%s[%u] GET_INPUT_REPORT completion failed: error=%lu\n", device_label, index, (unsigned long)error);
        goto cleanup;
    }
    if (!request->transferred || request->transferred > length)
    {
        printf("%s[%u] GET_INPUT_REPORT returned no valid report: bytes=%lu capacity=%lu\n", device_label, index, (unsigned long)request->transferred, (unsigned long)length);
        goto cleanup;
    }
    print_report(device, index, request->report, request->transferred,
                 "GET_INPUT_REPORT snapshot", ++device->snapshot_samples);
cleanup:
    if (request->overlapped.hEvent) CloseHandle(request->overlapped.hEvent);
    free(request->report);
    free(request);
    return 1;
}

static void check_shared_open(struct probe_device *device, UINT index)
{
    UINT characters = 0;
    WCHAR *name;
    HANDLE handle;

    if (GetRawInputDeviceInfoW(device->raw_handle, RIDI_DEVICENAME, NULL, &characters) == (UINT)-1 || !characters)
    {
        printf("%s[%u] device path query failed: error=%lu\n", device_label, index, (unsigned long)GetLastError());
        return;
    }
    name = calloc((size_t)characters + 1, sizeof(*name));
    if (!name) return;
    if (GetRawInputDeviceInfoW(device->raw_handle, RIDI_DEVICENAME, name, &characters) == (UINT)-1)
    {
        printf("%s[%u] device path read failed: error=%lu\n", device_label, index, (unsigned long)GetLastError());
        free(name);
        return;
    }
    handle = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                         OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
    if (handle == INVALID_HANDLE_VALUE)
        printf("%s[%u] shared overlapped read access failed: error=%lu\n", device_label, index, (unsigned long)GetLastError());
    else
    {
        printf("%s[%u] shared overlapped read access: OK\n", device_label, index);
        if (read_input_snapshot(handle, device, index)) CloseHandle(handle);
    }
    free(name);
}

static void inspect_caps(struct probe_device *device, UINT index)
{
    UINT size = 0;
    USHORT i;
    NTSTATUS status;

    if (GetRawInputDeviceInfoW(device->raw_handle, RIDI_PREPARSEDDATA, NULL, &size) == (UINT)-1 || !size)
    {
        printf("%s[%u] preparsed data size failed: error=%lu\n", device_label, index, (unsigned long)GetLastError());
        return;
    }
    device->preparsed = malloc(size);
    if (!device->preparsed) return;
    if (GetRawInputDeviceInfoW(device->raw_handle, RIDI_PREPARSEDDATA, device->preparsed, &size) == (UINT)-1)
    {
        printf("%s[%u] preparsed data read failed: error=%lu\n", device_label, index, (unsigned long)GetLastError());
        return;
    }
    status = HidP_GetCaps(device->preparsed, &device->caps);
    if (status != HIDP_STATUS_SUCCESS)
    {
        printf("%s[%u] HidP_GetCaps failed: status=0x%08lx\n", device_label, index, (unsigned long)status);
        return;
    }
    device->caps_valid = 1;
    printf("%s[%u] HidP_GetCaps: UsagePage=0x%04x Usage=0x%04x InputReportByteLength=%u "
           "OutputReportByteLength=%u FeatureReportByteLength=%u NumberInputValueCaps=%u\n",
           device_label, index, device->caps.UsagePage, device->caps.Usage, device->caps.InputReportByteLength,
           device->caps.OutputReportByteLength, device->caps.FeatureReportByteLength,
           device->caps.NumberInputValueCaps);
    device->value_count = device->caps.NumberInputValueCaps;
    if (!device->value_count) return;
    device->value_caps = calloc(device->value_count, sizeof(*device->value_caps));
    if (!device->value_caps)
    {
        device->value_count = 0;
        return;
    }
    status = HidP_GetValueCaps(HidP_Input, device->value_caps, &device->value_count, device->preparsed);
    if (status != HIDP_STATUS_SUCCESS)
    {
        printf("%s[%u] HidP_GetValueCaps failed: status=0x%08lx\n", device_label, index, (unsigned long)status);
        device->value_count = 0;
        return;
    }
    for (i = 0; i < device->value_count; ++i)
    {
        const HIDP_VALUE_CAPS *cap = &device->value_caps[i];
        printf("  ValueCap[%u]: UsagePage=0x%04x ", i, cap->UsagePage);
        if (cap->IsRange) printf("UsageMin=0x%04x UsageMax=0x%04x ", cap->Range.UsageMin, cap->Range.UsageMax);
        else printf("Usage=0x%04x ", cap->NotRange.Usage);
        printf("LogicalMin=%ld LogicalMax=%ld BitSize=%u ReportCount=%u ReportID=%u LinkCollection=%u\n",
               (long)cap->LogicalMin, (long)cap->LogicalMax, cap->BitSize,
               cap->ReportCount, cap->ReportID, cap->LinkCollection);
    }
}

static int enumerate_devices(void)
{
    RAWINPUTDEVICELIST *list;
    UINT count = 0, read_count, i;

    if (GetRawInputDeviceList(NULL, &count, sizeof(*list)) == (UINT)-1)
    {
        printf("Raw Input enumeration failed: error=%lu\n", (unsigned long)GetLastError());
        return 0;
    }
    if (!count) return 0;
    list = calloc(count, sizeof(*list));
    probe_devices = calloc(count, sizeof(*probe_devices));
    if (!list || !probe_devices)
    {
        free(list);
        return 0;
    }
    read_count = GetRawInputDeviceList(list, &count, sizeof(*list));
    if (read_count == (UINT)-1)
    {
        printf("Raw Input list read failed: error=%lu\n", (unsigned long)GetLastError());
        free(list);
        return 0;
    }
    for (i = 0; i < read_count; ++i)
    {
        RID_DEVICE_INFO info;
        UINT info_size = sizeof(info);
        struct probe_device *device;
        memset(&info, 0, sizeof(info));
        info.cbSize = sizeof(info);
        if (list[i].dwType != RIM_TYPEHID) continue;
        if (GetRawInputDeviceInfoW(list[i].hDevice, RIDI_DEVICEINFO, &info, &info_size) == (UINT)-1) continue;
        if (info.dwType != RIM_TYPEHID || info.hid.dwVendorId != requested_vendor || info.hid.dwProductId != requested_product) continue;
        device = &probe_devices[probe_device_count];
        device->raw_handle = list[i].hDevice;
        printf("%s[%u] Raw Input detected: VID=0x%04lx PID=0x%04lx UsagePage=0x%04x Usage=0x%04x\n", device_label, probe_device_count, (unsigned long)info.hid.dwVendorId, (unsigned long)info.hid.dwProductId,
               info.hid.usUsagePage, info.hid.usUsage);
        inspect_caps(device, probe_device_count);
        check_shared_open(device, probe_device_count);
        ++probe_device_count;
    }
    free(list);
    return probe_device_count != 0;
}

static void observe_input(unsigned int seconds)
{
    WNDCLASSW window_class;
    HWND window;
    RAWINPUTDEVICE *registrations;
    UINT registration_count = 0, i, j;
    ULONGLONG deadline;

    memset(&window_class, 0, sizeof(window_class));
    window_class.lpfnWndProc = probe_window_proc;
    window_class.hInstance = GetModuleHandleW(NULL);
    window_class.lpszClassName = L"G29ReadOnlyProbeWindow";
    if (!RegisterClassW(&window_class))
    {
        printf("Message window registration failed: error=%lu\n", (unsigned long)GetLastError());
        return;
    }
    window = CreateWindowExW(0, window_class.lpszClassName, L"G29 probe", 0, 0, 0, 0, 0,
                             HWND_MESSAGE, NULL, window_class.hInstance, NULL);
    if (!window)
    {
        printf("Message window creation failed: error=%lu\n", (unsigned long)GetLastError());
        UnregisterClassW(window_class.lpszClassName, window_class.hInstance);
        return;
    }
    registrations = calloc(probe_device_count, sizeof(*registrations));
    if (!registrations) goto destroy_window;
    for (i = 0; i < probe_device_count; ++i)
    {
        struct probe_device *device = &probe_devices[i];
        if (!device->caps_valid) continue;
        for (j = 0; j < registration_count; ++j)
            if (registrations[j].usUsagePage == device->caps.UsagePage && registrations[j].usUsage == device->caps.Usage) break;
        if (j != registration_count) continue;
        registrations[j].usUsagePage = device->caps.UsagePage;
        registrations[j].usUsage = device->caps.Usage;
        registrations[j].dwFlags = RIDEV_INPUTSINK;
        registrations[j].hwndTarget = window;
        ++registration_count;
    }
    if (!registration_count) printf("No valid %s top-level usage available for Raw Input observation.\n", device_label);
    else if (!RegisterRawInputDevices(registrations, registration_count, sizeof(*registrations)))
        printf("Raw Input registration failed: error=%lu\n", (unsigned long)GetLastError());
    else printf("Observing WM_INPUT for %u seconds; move the wheel or one pedal to produce a sample.\n", seconds);

    deadline = GetTickCount64() + (ULONGLONG)seconds * 1000;
    while (GetTickCount64() < deadline)
    {
        MSG message;
        ULONGLONG now, remaining;
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE))
        {
            if (message.message == WM_QUIT) goto unregister_input;
            TranslateMessage(&message);
            DispatchMessageW(&message);
            if (GetTickCount64() >= deadline) goto unregister_input;
        }
        now = GetTickCount64();
        remaining = deadline > now ? deadline - now : 0;
        MsgWaitForMultipleObjects(0, NULL, FALSE, (DWORD)(remaining < 100 ? remaining : 100), QS_ALLINPUT);
    }

unregister_input:
    for (i = 0; i < registration_count; ++i)
    {
        registrations[i].dwFlags = RIDEV_REMOVE;
        registrations[i].hwndTarget = NULL;
    }
    if (registration_count) RegisterRawInputDevices(registrations, registration_count, sizeof(*registrations));
    free(registrations);
destroy_window:
    DestroyWindow(window);
    UnregisterClassW(window_class.lpszClassName, window_class.hInstance);
}

int main(int argc, char **argv)
{
    unsigned int seconds = 3;
    const char *output = NULL;
    UINT i;
    int detected, argument, seconds_set = 0, device_set = 0;

    for (argument = 1; argument < argc; ++argument)
    {
        if (!strcmp(argv[argument], "--help") || !strcmp(argv[argument], "-h"))
        {
            puts("Usage: g29_probe.exe [--device VVVV:PPPP] [--seconds 1..10] [--output FILE]\n"
                 "Default duration: 3 seconds. Default device: 046d:c24f (G29).\n"
                 "--output writes stdout directly to FILE (e.g. Z:/path/to/probe.txt).");
            return 0;
        }
        if (!strcmp(argv[argument], "--device"))
        {
            if (device_set || ++argument >= argc || !parse_device_id(argv[argument]))
                goto invalid_arguments;
            device_set = 1;
        }
        else if (!strcmp(argv[argument], "--seconds"))
        {
            char *end;
            long parsed;
            if (seconds_set || ++argument >= argc) goto invalid_arguments;
            parsed = strtol(argv[argument], &end, 10);
            if (!*argv[argument] || *end || parsed < 1 || parsed > 10) goto invalid_arguments;
            seconds = (unsigned int)parsed;
            seconds_set = 1;
        }
        else if (!strcmp(argv[argument], "--output"))
        {
            if (output || ++argument >= argc || !*argv[argument] || !strncmp(argv[argument], "--", 2))
                goto invalid_arguments;
            output = argv[argument];
        }
        else goto invalid_arguments;
    }
    if (output && !freopen(output, "w", stdout))
    {
        fprintf(stderr, "Could not open output file: %s\n", output);
        return 2;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("Read-only %s probe: Raw Input VID/PID enumeration, HID caps and bounded input observation.\n", device_label);
    puts("GET_INPUT_REPORT returns Wine's cached report; it can be uninitialized until a real input event.\n"
         "Use WM_INPUT event samples to validate physical pedal values.");
    detected = enumerate_devices();
    if (detected)
    {
        observe_input(seconds);
        for (i = 0; i < probe_device_count; ++i)
        {
            puts("Final cached report after observation:");
            check_shared_open(&probe_devices[i], i);
            if (!probe_devices[i].event_samples)
                printf("%s[%u]: no WM_INPUT event sample arrived.\n", device_label, i);
            if (!probe_devices[i].snapshot_samples)
                printf("%s[%u]: no GET_INPUT_REPORT snapshot read; no pedal position inferred.\n", device_label, i);
            free(probe_devices[i].value_caps);
            free(probe_devices[i].preparsed);
        }
    }
    else printf("No %s %04x:%04x was enumerated by Raw Input.\n",
                device_label, requested_vendor, requested_product);
    free(probe_devices);
    return detected ? 0 : 1;

invalid_arguments:
    fputs("Usage: g29_probe.exe [--device VVVV:PPPP] [--seconds 1..10] [--output FILE]\n", stderr);
    return 2;
}
