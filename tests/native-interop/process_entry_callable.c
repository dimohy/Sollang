#include <stdio.h>

extern int sollang_start(void);

int main(void) {
    int result = sollang_start();
    printf("callable-returned:%d\n", result);
    return result;
}
