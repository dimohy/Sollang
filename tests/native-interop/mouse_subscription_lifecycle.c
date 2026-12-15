// Link the emitted mouse lifecycle with deterministic OS and worker boundaries.
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern void *sollang_mouse_event_stream_create(int capacity, int overflow);
extern void sollang_mouse_event_stream_drop(void *context, bool destroy);
extern bool sollang_mouse_event_next_raw(void *context, int *x, int *y, int *delta, int *button, int *kind);
extern void sollang_mouse_publish(int x, int y, int delta, int button, int kind);

#define REQUIRE(test) do { if (!(test)) exit(17); } while (0)
static int allocations, frees, starts, joins, opened, closed, signals, restores;
static bool fail_start, enabled;

void *sollang_alloc(uint64_t length) {
    ++allocations;
    return malloc((size_t)length);
}
void sollang_free(void *ptr) {
    REQUIRE(ptr != NULL);
    ++frees;
    free(ptr);
}

#ifdef MOUSE_WINDOWS
static int mode = 487;
static const int original = 487;
static int cancels, waits;

void *mock_GetStdHandle(int id) { REQUIRE(id == -10); return (void *)(uintptr_t)2; }
int mock_GetConsoleMode(void *input, int *out) { *out = mode; return 1; }
int mock_SetConsoleMode(void *input, int value) {
    REQUIRE(value == original || value == 439);
    enabled = value != original;
    if (!enabled) ++restores;
    mode = value;
    return 1;
}
void *mock_CreateEventA(void *attributes, int manual, int initial, void *name) {
    return (void *)(uintptr_t)(10 + ++opened);
}
int mock_SetEvent(void *handle) {
    REQUIRE((uintptr_t)handle > 10);
    ++signals;
    return 1;
}
void *mock_CreateThread(void *attributes, uint64_t size, void *fn, void *arg, int flags, void *id) {
    REQUIRE(enabled && fn && arg);
    ++starts;
    return fail_start ? NULL : (void *)(uintptr_t)3;
}
int mock_CancelSynchronousIo(void *handle) {
    REQUIRE((uintptr_t)handle == 3);
    ++cancels;
    return 1;
}
int mock_WaitForSingleObject(void *handle, int timeout) {
    REQUIRE((uintptr_t)handle == 3 && timeout == 1 && cancels > waits);
    // First wait races with a read entering the OS after cancellation.
    if (++waits == 1) return 258;
    ++joins;
    return 0;
}
int mock_CloseHandle(void *handle) {
    if ((uintptr_t)handle > 10) ++closed;
    else REQUIRE((uintptr_t)handle == 3 && joins == starts - 1);
    return 1;
}
void mock_Sleep(int ms) { exit(17); }  // No contention in this schedule.
#else
static int mode = 35387;
static const int original = 35387;

int mock_isatty(int fd) { return fd == 0; }
int mock_tcgetattr(int fd, void *buf) {
    memset(buf, 0, 64);
    memcpy((char *)buf + 12, &mode, sizeof(mode));
    return 0;
}
int mock_tcsetattr(int fd, int action, void *buf) {
    memcpy(&mode, (char *)buf + 12, sizeof(mode));
    REQUIRE(mode == original || mode == 35377);
    if (mode == original) ++restores;
    return 0;
}
int mock_eventfd(int value, int flags) { return 10 + ++opened; }
int mock_close(int fd) { REQUIRE(fd > 10); ++closed; return 0; }
int64_t mock_write(int fd, const void *data, uint64_t length) {
    if (fd == 1) {
        REQUIRE(length == 16 && mode != original);
        REQUIRE(!memcmp(data, enabled ? "\x1b[?1003l\x1b[?1006l" : "\x1b[?1003h\x1b[?1006h", 16));
        enabled = !enabled;
    } else {
        REQUIRE(fd > 10 && length == 8);
        ++signals;
    }
    return (int64_t)length;
}
int mock_pthread_create(uint64_t *out, void *attributes, void *fn, void *arg) {
    REQUIRE(enabled && fn);
    ++starts;
    *out = 3;
    return fail_start ? 1 : 0;
}
int mock_pthread_join(uint64_t thread, void *result) {
    REQUIRE(thread == 3 && enabled);
    ++joins;
    return 0;
}
int mock_poll(void *fds, uint64_t count, int timeout) { exit(17); }
int64_t mock_read(int fd, void *buf, uint64_t length) { exit(17); }
#endif

static void check_next(void *context, int expected) {
    int x, y, delta, button, kind;
    bool has_value = sollang_mouse_event_next_raw(context, &x, &y, &delta, &button, &kind);
    REQUIRE(has_value == (expected != 0));
    if (has_value) REQUIRE(x == expected && y == 7 && kind == 0);
}

int main(void) {
    REQUIRE(!sollang_mouse_event_stream_create(1, 0));
    REQUIRE(!sollang_mouse_event_stream_create(2, 3));
    REQUIRE(!sollang_mouse_event_stream_create(65537, 2));
    REQUIRE(!sollang_mouse_event_stream_create(2, -1));
    REQUIRE(!allocations && !starts);
    fail_start = true;
    REQUIRE(!sollang_mouse_event_stream_create(2, 0));
    REQUIRE(starts == 1 && !joins && !enabled && restores == 1 && mode == original);
    REQUIRE(opened == 1 && closed == 1 && allocations == 2 && frees == 2);

    fail_start = false;
    void *first = sollang_mouse_event_stream_create(2, 0);
    void *second = sollang_mouse_event_stream_create(2, 1);
    REQUIRE(first && second && first != second && starts == 2 && enabled);
    REQUIRE(allocations == 6 && opened == 3);
    void *leaving = REVERSE_DROP ? second : first;
    void *remaining = REVERSE_DROP ? first : second;

    // Overflow is local. DropNewest retains 1,2 and DropOldest retains 2,3.
    for (int i = 1; i <= 3; ++i) sollang_mouse_publish(i, 7, 0, -1, 0);
    check_next(leaving, REVERSE_DROP ? 2 : 1);
    sollang_mouse_event_stream_drop(leaving, false);
    REQUIRE(enabled && !joins && frees == 2 && closed == 1);
    sollang_mouse_event_stream_drop(leaving, true);
    REQUIRE(enabled && !joins && frees == 4 && closed == 2 && mode != original);

    check_next(remaining, REVERSE_DROP ? 1 : 2);
    check_next(remaining, REVERSE_DROP ? 2 : 3);
    if (!RETIRE_AT_RETURN || INPUT_CLOSED) {
        sollang_mouse_publish(4, 7, 0, -1, 0);
        check_next(remaining, 4);
    }
    if (INPUT_CLOSED) {
        sollang_mouse_publish(0, 0, 0, 0, -1);
        check_next(remaining, 0);
        // Do not attach to a stopped worker before the last subscriber leaves.
        REQUIRE(!sollang_mouse_event_stream_create(2, 0));
        REQUIRE(starts == 2 && joins == 0 && opened == closed + 1);
    }
    REQUIRE(enabled && !joins && allocations == frees + 2);
    sollang_mouse_event_stream_drop(remaining, true);
    REQUIRE(!enabled && mode == original && restores == 2);
    REQUIRE(joins == 1 && closed == opened && frees == allocations && signals >= 3);

    // A new lifetime takes a fresh snapshot and can coalesce pending motion.
    void *fresh = sollang_mouse_event_stream_create(2, 2);
    REQUIRE(fresh && enabled && starts == 3);
    for (int i = 1; i <= 3; ++i) sollang_mouse_publish(i, 7, 0, -1, 0);
    check_next(fresh, 1);
    check_next(fresh, 3);
    sollang_mouse_event_stream_drop(fresh, true);
    REQUIRE(!enabled && mode == original && restores == 3 && joins == 2);
    REQUIRE(closed == opened && frees == allocations);
    return 0;
}
