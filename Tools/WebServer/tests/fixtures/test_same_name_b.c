/* The second file of test_same_name.elf: see test_same_name_a.c. */
#include <stdint.h>

static volatile int counter = 2;

struct b_state {
    uint16_t level;
    uint16_t flags[2];
};
static volatile struct b_state state = {7, {8, 9}};

int b_tick(void)
{
    state.level++;
    return ++counter;
}

int main(void)
{
    extern int a_tick(void);
    return a_tick() + b_tick();
}
