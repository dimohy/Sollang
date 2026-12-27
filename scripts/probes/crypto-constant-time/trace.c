/* Runtime of the traced program. run.py calls trace_hook with a value in %rax
   before each instruction that could reveal a secret. The program prints the
   number of events, a hash over all events and the address of the last one.
   TRACE_LIMIT ends the count early, which lets run.py find the first difference. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static uint64_t count, hash, limit = UINT64_MAX, last;

__asm__(".globl trace_hook\ntrace_hook:\n pushfq\n pushq %rcx\n pushq %rdx\n pushq %rsi\n pushq %rdi\n pushq %r8\n pushq %r9\n pushq %r10\n pushq %r11\n"
        " movq 72(%rsp), %rdi\n movq %rax, %rsi\n cld\n callq trace_event\n"
        " popq %r11\n popq %r10\n popq %r9\n popq %r8\n popq %rdi\n popq %rsi\n popq %rdx\n popq %rcx\n popfq\n retq\n");

__attribute__((target("general-regs-only"), used, noinline)) void trace_event(uint64_t at, uint64_t value) {
    if (count == limit) return;
    count++;
    last = at;
    hash = (hash ^ at) * 0x9E3779B97F4A7C15u;
    hash = (hash ^ hash >> 32 ^ value) * 0xD6E8FEB86659FD93u;
}

__attribute__((constructor)) static void start(void) {
    char *text = getenv("TRACE_LIMIT");
    if (text) limit = strtoull(text, 0, 10);
}

__attribute__((destructor)) static void stop(void) {
    uint64_t events = count, value = hash, at = last;
    fprintf(stderr, "%llu %016llx %llx\n", (unsigned long long)events, (unsigned long long)value, (unsigned long long)at);
}
