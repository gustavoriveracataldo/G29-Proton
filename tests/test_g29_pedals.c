/* SPDX-License-Identifier: LGPL-2.1-or-later */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

#include "g29_pedals.h"

#define CHECK(expression) do { \
    if (!(expression)) { \
        fprintf(stderr, "%s:%d: failed: %s\n", __FILE__, __LINE__, #expression); \
        exit(EXIT_FAILURE); \
    } \
} while (0)

static void test_parser(void)
{
    static const struct
    {
        const char *text;
        unsigned int mask;
        int valid;
    } cases[] =
    {
        {NULL, 0, 1}, {"", 0, 1}, {" \t\n\r\f\v", 0, 1}, {"off", 0, 1},
        {" \toff \r\n", 0, 1},
        {"throttle", G29_THROTTLE, 1}, {"brake", G29_BRAKE, 1},
        {"clutch", G29_CLUTCH, 1}, {"all", G29_ALL, 1},
        {"throttle,brake", G29_THROTTLE | G29_BRAKE, 1},
        {"brake,clutch", G29_BRAKE | G29_CLUTCH, 1},
        {"clutch,throttle", G29_CLUTCH | G29_THROTTLE, 1},
        {"clutch,brake,throttle", G29_ALL, 1},
        {" \tthrottle \n,\r brake\f,\v clutch ", G29_ALL, 1},
        {"throttle,throttle", G29_THROTTLE, 1},
        {"all,brake,all,clutch", G29_ALL, 1},
        {"throttle,all", G29_ALL, 1},
        {",", 0, 0}, {",throttle", 0, 0}, {"throttle,", 0, 0},
        {"throttle, ", 0, 0}, {"throttle,,brake", 0, 0},
        {"throttle, ,brake", 0, 0}, {"unknown", 0, 0},
        {"all,unknown", 0, 0}, {"throttle,unknown,brake", 0, 0},
        {"off,all", 0, 0}, {"all,off", 0, 0}, {"off,off", 0, 0},
        {"off,", 0, 0}, {"off,throttle", 0, 0}, {"clutch,off", 0, 0},
        {"ALL", 0, 0}, {"Throttle", 0, 0}, {"on", 0, 0}, {"0", 0, 0},
        {"throttle brake", 0, 0}, {"throttle;clutch", 0, 0},
        {"throttle\xc2\xa0", 0, 0}
    };
    size_t i;

    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        int valid = -1;
        unsigned int mask = g29_parse_pedals(cases[i].text, &valid);
        if (mask != cases[i].mask || valid != cases[i].valid)
        {
            fprintf(stderr, "Parser case %lu (%s): mask=%u valid=%d\n",
                    (unsigned long)i, cases[i].text ? cases[i].text : "NULL", mask, valid);
            exit(EXIT_FAILURE);
        }
        CHECK(g29_parse_pedals(cases[i].text, NULL) == cases[i].mask);
    }
}

static void test_device_scope_and_axis_slots(void)
{
    CHECK(g29_is_device(0x046d, 0xc24f));
    CHECK(!g29_is_device(0x046d, 0xc262)); /* G920 */
    CHECK(!g29_is_device(0x046d, 0xc24e));
    CHECK(!g29_is_device(0xffff, 0xc24f));
    CHECK(!g29_is_device(0, 0));
    CHECK(g29_sdl_axis_slot(0) == 0);
    CHECK(g29_sdl_axis_slot(1) == 1);
    CHECK(g29_sdl_axis_slot(2) == 3);
    CHECK(g29_sdl_axis_slot(3) == 2);
    CHECK(g29_sdl_axis_slot(4) == 4);
    CHECK(g29_sdl_axis_slot(UINT_MAX) == UINT_MAX);
}

static void test_exhaustive_axis_values(void)
{
    /* Every Sint16 input, every pedal selection and the steering/non-pedal
     * axes: bounds, midpoint continuity, strict monotonicity, mirroring and
     * reversibility are checked independently of an overflow-prone cast.
     */
    static const unsigned int pedal_by_axis[] = {0, G29_CLUTCH, G29_THROTTLE, G29_BRAKE, 0, 0};
    unsigned int mask, axis;
    int value;

    for (mask = 0; mask <= G29_ALL; ++mask)
    {
        for (axis = 0; axis < sizeof(pedal_by_axis) / sizeof(pedal_by_axis[0]); ++axis)
        {
            int inverted = !!(mask & pedal_by_axis[axis]);
            int previous = -1;
            CHECK(g29_sdl_axis_value(mask, axis, -32768) == (inverted ? 65535 : 0));
            CHECK(g29_sdl_axis_value(mask, axis, 32767) == (inverted ? 0 : 65535));
            for (value = -32768; value <= 32767; ++value)
            {
                int result = g29_sdl_axis_value(mask, axis, value);
                int original = g29_sdl_axis_value(0, axis, value);
                int restored = g29_sdl_axis_value(mask, axis, result - 32768);
                CHECK(result >= 0 && result <= 65535);
                CHECK(inverted ? result + original == 65535 : result == original);
                CHECK(restored == original);
                if (value != -32768) CHECK(result - previous == (inverted ? -1 : 1));
                previous = result;
            }
        }
    }
    CHECK(g29_sdl_axis_value(G29_ALL, UINT_MAX, -32768) == 0);
    CHECK(g29_sdl_axis_value(G29_ALL, UINT_MAX, 32767) == 65535);
    CHECK(g29_sdl_axis_value(8, 2, -32768) == 0); /* unknown mask bits do nothing */
}

int main(void)
{
    test_parser();
    test_device_scope_and_axis_slots();
    test_exhaustive_axis_values();
    puts("G29 C helpers: parser, device scope, axis mapping and exhaustive Sint16 tests passed.");
    return EXIT_SUCCESS;
}
