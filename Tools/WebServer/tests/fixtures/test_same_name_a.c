/* Two files that each define "static ... counter" (and a struct "state"
 * of different types), linked together: test_same_name.elf. */
#include <stdint.h>

static volatile int counter = 1;

struct a_state {
    uint32_t ticks;
    uint8_t mode;
};
static volatile struct a_state state = {100, 1};

int a_tick(void)
{
    state.ticks++;
    return ++counter;
}
