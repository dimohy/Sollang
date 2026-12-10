#ifdef _WIN32
#include <windows.h>
static SRWLOCK audit_lock = SRWLOCK_INIT;
static void lock_audit(void) { AcquireSRWLockExclusive(&audit_lock); }
static void unlock_audit(void) { ReleaseSRWLockExclusive(&audit_lock); }
#else
#include <pthread.h>
static pthread_mutex_t audit_lock = PTHREAD_MUTEX_INITIALIZER;
static void lock_audit(void) { pthread_mutex_lock(&audit_lock); }
static void unlock_audit(void) { pthread_mutex_unlock(&audit_lock); }
#endif

/* The runtime can allocate or release task state on different threads. */
#include "c437_allocation_audit.c"

void *audit_malloc(size_t size) {
    lock_audit();
    void *result = c437_audit_malloc(size);
    unlock_audit();
    return result;
}

void audit_free(void *value) {
    lock_audit();
    c437_audit_free(value);
    unlock_audit();
}

void *audit_realloc(void *value, size_t size) {
    lock_audit();
    void *result = c437_audit_realloc(value, size);
    unlock_audit();
    return result;
}
