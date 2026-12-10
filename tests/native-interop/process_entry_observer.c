#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

/* The original primary-thread handle distinguishes a returned PE entry from
   process termination. Only this observer's owned child may be terminated. */
int main(void) {
    int argc;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv || argc != 3) return 200;
    int expected_alive = wcscmp(argv[2], L"1") == 0;
    size_t length = wcslen(argv[1]);
    wchar_t *command = HeapAlloc(GetProcessHeap(), 0, (length + 3) * sizeof(wchar_t));
    if (!command) return 201;
    command[0] = L'"';
    memcpy(command + 1, argv[1], length * sizeof(wchar_t));
    command[length + 1] = L'"';
    command[length + 2] = 0;
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    startup.dwFlags = STARTF_USESTDHANDLES;
    startup.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    startup.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
    startup.hStdError = GetStdHandle(STD_ERROR_HANDLE);
    BOOL created = CreateProcessW(argv[1], command, NULL, NULL, TRUE,
        CREATE_NO_WINDOW, NULL, NULL, &startup, &process);
    HeapFree(GetProcessHeap(), 0, command);
    LocalFree(argv);
    if (!created) return 202;
    DWORD primary_wait = WaitForSingleObject(process.hThread, 5000);
    DWORD primary_exit = STILL_ACTIVE;
    DWORD process_exit = STILL_ACTIVE;
    GetExitCodeThread(process.hThread, &primary_exit);
    DWORD process_wait = WaitForSingleObject(process.hProcess, 0);
    GetExitCodeProcess(process.hProcess, &process_exit);
    int alive = process_wait == WAIT_TIMEOUT;
    fprintf(stderr, "primaryWait=%lu primaryExit=%lu processAlive=%d processExit=%lu\n",
        primary_wait, primary_exit, alive, process_exit);
    int correct = primary_wait == WAIT_OBJECT_0 && primary_exit == 0
        && alive == expected_alive && (alive || process_exit == 0);
    if (alive) {
        if (!TerminateProcess(process.hProcess, 203)
            || WaitForSingleObject(process.hProcess, 5000) != WAIT_OBJECT_0) correct = 0;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return correct ? 0 : 204;
}
