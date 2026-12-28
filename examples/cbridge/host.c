#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "bridge.h"

int main(void) {
    if (ba_app_add(20, 22) != 42) {
        return 1;
    }
    uint8_t out[64];
    int64_t n = ba_app_trim_text((const uint8_t *)"  hi  ", 6, out, sizeof out);
    if (n != 2 || memcmp(out, "hi", 2) != 0) {
        return 2;
    }
    puts("c-host-ok");
    return 0;
}
