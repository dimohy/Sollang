#include <windows.h>

static HANDLE worker;
static HANDLE stop_event;
static HANDLE ready_event;

static DWORD WINAPI wait_for_stop(void *unused) {
    (void)unused;
    SetEvent(ready_event);
    return WaitForSingleObject(stop_event, INFINITE) == WAIT_OBJECT_0 ? 0 : 1;
}

__declspec(dllexport) unsigned long StartWorker(void) {
    if (worker) return 0;
    /* Model a process-lifetime DLL, not a worker executing unloaded code. */
    HMODULE module;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS
            | GET_MODULE_HANDLE_EX_FLAG_PIN,
            (LPCWSTR)(const void *)&wait_for_stop, &module)) return 0;
    stop_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    ready_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!stop_event || !ready_event) return 0;
    worker = CreateThread(NULL, 0, wait_for_stop, NULL, 0, NULL);
    return worker && WaitForSingleObject(ready_event, 2000) == WAIT_OBJECT_0;
}

__declspec(dllexport) unsigned long StopWorker(void) {
    if (!worker || !SetEvent(stop_event)
        || WaitForSingleObject(worker, 2000) != WAIT_OBJECT_0) return 0;
    CloseHandle(worker);
    CloseHandle(stop_event);
    CloseHandle(ready_event);
    worker = stop_event = ready_event = NULL;
    return 1;
}
