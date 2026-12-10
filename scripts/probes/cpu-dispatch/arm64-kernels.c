#include <pthread.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/auxv.h>

uint64_t probe_classify(uint64_t hwcap);
uint64_t probe_snapshot(void);
void probe_encrypt(const uint8_t *schedule, const uint8_t *input, uint8_t *output);
unsigned long __real_getauxval(unsigned long type);

static atomic_uint observations;
static atomic_bool begin;
static unsigned long reported_hwcap;

unsigned long __wrap_getauxval(unsigned long type) {
    if (type == AT_HWCAP) {
        atomic_fetch_add_explicit(&observations, 1, memory_order_relaxed);
        return reported_hwcap;
    }
    return __real_getauxval(type);
}

static void *read_features(void *expected) {
    while (!atomic_load_explicit(&begin, memory_order_acquire)) {
    }
    for (unsigned i = 0; i < 32; ++i) {
        if (probe_snapshot() != *(const uint64_t *)expected) {
            return expected;
        }
    }
    return NULL;
}

static unsigned char byte(char high, char low) {
    unsigned char upper = high >= 'a' ? high - 'a' + 10 : high - '0';
    unsigned char lower = low >= 'a' ? low - 'a' + 10 : low - '0';
    return (upper << 4) | lower;
}

static void decode(const char *hex, unsigned char *output, unsigned length) {
    for (unsigned i = 0; i < length; ++i) {
        output[i] = byte(hex[2 * i], hex[2 * i + 1]);
    }
}

static bool aes_vectors(void) {
    /* FIPS 197 Appendix A.1 expansion, with one leading byte for unaligned loads. */
    const char *keys =
        "000102030405060708090a0b0c0d0e0f"
        "d6aa74fdd2af72fadaa678f1d6ab76fe"
        "b692cf0b643dbdf1be9bc5006830b3fe"
        "b6ff744ed2c2c9bf6c590cbf0469bf41"
        "47f7f7bc95353e03f96c32bcfd058dfd"
        "3caaa3e8a99f9deb50f3af57adf622aa"
        "5e390f7df7a69296a7553dc10aa31f6b"
        "14f9701ae35fe28c440adf4d4ea9c026"
        "47438735a41c65b9e016baf4aebf7ad2"
        "549932d1f08557681093ed9cbe2c974e"
        "13111d7fe3944a17f307a78b4d2b30c5";
    unsigned char schedule[177];
    unsigned char state[17];
    unsigned char expected[16];
    decode(keys, schedule + 1, 176);
    decode("00112233445566778899aabbccddeeff", state + 1, 16);
    decode("69c4e0d86a7b0430d8cdb78070b4c55a", expected, 16);
    probe_encrypt(schedule + 1, state + 1, state + 1);
    if (memcmp(state + 1, expected, 16) != 0) {
        return false;
    }
    memset(state + 1, 0, 16);
    decode("c6a13b37878f5b826f4f8162a1c8d879", expected, 16);
    probe_encrypt(schedule + 1, state + 1, state + 1);
    return memcmp(state + 1, expected, 16) == 0;
}

int main(int argc, char **argv) {
    bool mask_optional = argc == 2 && strcmp(argv[1], "baseline") == 0;
    if (argc != 1 && !mask_optional) {
        return 1;
    }
    const uint64_t neon = UINT64_C(1) << 16;
    const uint64_t aes = UINT64_C(1) << 3;
    const uint64_t pmull = UINT64_C(1) << 17;
    const uint64_t sha2 = UINT64_C(1) << 18;
    const uint64_t crc = UINT64_C(1) << 19;
    if (probe_classify(0) != 0 || probe_classify(2) != neon ||
        probe_classify(8) != aes || probe_classify(16) != pmull ||
        probe_classify(64) != sha2 || probe_classify(128) != crc ||
        probe_classify(UINT64_MAX) != (neon | aes | pmull | sha2 | crc)) {
        return 2;
    }
    unsigned long actual = __real_getauxval(AT_HWCAP);
    reported_hwcap = mask_optional ? actual & 2 : actual;
    uint64_t expected = (reported_hwcap & 2 ? neon : 0) |
        (reported_hwcap & 8 ? aes : 0) | (reported_hwcap & 16 ? pmull : 0) |
        (reported_hwcap & 64 ? sha2 : 0) | (reported_hwcap & 128 ? crc : 0);

    pthread_t threads[8];
    for (unsigned i = 0; i < 8; ++i) {
        if (pthread_create(&threads[i], NULL, read_features, &expected) != 0) {
            return 3;
        }
    }
    atomic_store_explicit(&begin, true, memory_order_release);
    for (unsigned i = 0; i < 8; ++i) {
        void *failure;
        if (pthread_join(threads[i], &failure) != 0 || failure != NULL) {
            return 4;
        }
    }
    if (atomic_load_explicit(&observations, memory_order_relaxed) != 1 ||
        probe_snapshot() != expected) {
        return 5;
    }
    if (!mask_optional && ((expected & (aes | neon)) != (aes | neon) || !aes_vectors())) {
        return 6;
    }
    printf("%s: mapped, once%s\n", mask_optional ? "baseline" : "runtime",
        mask_optional ? "" : ", two AES vectors");
    return 0;
}
