/* SPDX-License-Identifier: LGPL-2.1-or-later */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

#include "handbrake_axis.h"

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
        unsigned int vendor, product, axis;
        int enabled, invert, valid;
    } cases[] =
    {
        {NULL, 0, 0, 0, 0, 0, 1}, {"", 0, 0, 0, 0, 0, 1},
        {" \t\n\r\v\f", 0, 0, 0, 0, 0, 1}, {"off", 0, 0, 0, 0, 0, 1},
        {" \t off \n", 0, 0, 0, 0, 0, 1},
        {"1234:abcd:0", 0x1234, 0xabcd, 0, 1, 0, 1},
        {"1234:ABCD:255", 0x1234, 0xabcd, 255, 1, 0, 1},
        {"aBcD:Ef09:12:normal", 0xabcd, 0xef09, 12, 1, 0, 1},
        {"FFFF:ffff:255:invert", 0xffff, 0xffff, 255, 1, 1, 1},
        {"0000:0000:000", 0, 0, 0, 1, 0, 1},
        {"1234:abcd:000255:invert", 0x1234, 0xabcd, 255, 1, 1, 1},
        {" \t\r1234:abcd:2:invert\n\v\f ", 0x1234, 0xabcd, 2, 1, 1, 1},
        /* Configuring G29 parses, but it must never match the device. */
        {"046d:c24f:2:invert", 0x046d, 0xc24f, 2, 1, 1, 1},
        {"Off", 0, 0, 0, 0, 0, 0}, {"off:invert", 0, 0, 0, 0, 0, 0},
        {"off,1234:abcd:0", 0, 0, 0, 0, 0, 0},
        {"1234:abcd", 0, 0, 0, 0, 0, 0}, {"1234:abcd:", 0, 0, 0, 0, 0, 0},
        {"1234::1", 0, 0, 0, 0, 0, 0}, {":abcd:1", 0, 0, 0, 0, 0, 0},
        {"123:abcd:1", 0, 0, 0, 0, 0, 0}, {"12345:abcd:1", 0, 0, 0, 0, 0, 0},
        {"1234:abc:1", 0, 0, 0, 0, 0, 0}, {"1234:abcde:1", 0, 0, 0, 0, 0, 0},
        {"0x12:abcd:1", 0, 0, 0, 0, 0, 0}, {"1234:abcz:1", 0, 0, 0, 0, 0, 0},
        {"gggg:abcd:1", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:256", 0, 0, 0, 0, 0, 0}, {"1234:abcd:000256", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:4294967296", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:9999999999999999999999999999999999999999999999", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:-1", 0, 0, 0, 0, 0, 0}, {"1234:abcd:+1", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1.0", 0, 0, 0, 0, 0, 0}, {"1234:abcd:0x01", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1:", 0, 0, 0, 0, 0, 0}, {"1234:abcd::invert", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1:reverse", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1:Normal", 0, 0, 0, 0, 0, 0}, {"1234:abcd:1:INVERT", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1:invert:normal", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1:normal:", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1,1234:abcd:2", 0, 0, 0, 0, 0, 0},
        {"1234 :abcd:1", 0, 0, 0, 0, 0, 0}, {"1234: abcd:1", 0, 0, 0, 0, 0, 0},
        {"1234:abcd: 1", 0, 0, 0, 0, 0, 0}, {"1234:abcd:1 :invert", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1: invert", 0, 0, 0, 0, 0, 0},
        {"1234:abcd:1\xc2\xa0", 0, 0, 0, 0, 0, 0}
    };
    size_t i;

    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        struct handbrake_axis_config config;
        int valid = -1;
        config = handbrake_parse_axis(cases[i].text, &valid);
        if (config.vendor != cases[i].vendor || config.product != cases[i].product ||
            config.axis != cases[i].axis || config.enabled != cases[i].enabled ||
            config.invert != cases[i].invert || valid != cases[i].valid)
        {
            fprintf(stderr, "Parser case %lu failed (%s): %04x:%04x:%u enabled=%d invert=%d valid=%d\n",
                    (unsigned long)i, cases[i].text ? cases[i].text : "NULL",
                    config.vendor, config.product, config.axis, config.enabled, config.invert, valid);
            exit(EXIT_FAILURE);
        }
        config = handbrake_parse_axis(cases[i].text, NULL);
        CHECK(config.vendor == cases[i].vendor);
        CHECK(config.product == cases[i].product);
        CHECK(config.axis == cases[i].axis);
        CHECK(config.enabled == cases[i].enabled);
        CHECK(config.invert == cases[i].invert);
    }
}

static void test_identity_and_axis_scope(void)
{
    struct handbrake_axis_config config = handbrake_parse_axis("1234:abcd:255:invert", NULL);
    CHECK(handbrake_axis_matches(&config, 0x1234, 0xabcd, 255));
    CHECK(!handbrake_axis_matches(&config, 0x1235, 0xabcd, 255));
    CHECK(!handbrake_axis_matches(&config, 0x1234, 0xabce, 255));
    CHECK(!handbrake_axis_matches(&config, 0x1234, 0xabcd, 254));
    CHECK(!handbrake_axis_matches(&config, 0x1234, 0xabcd, 256));
    CHECK(!handbrake_axis_matches(&config, 0x1234, 0xabcd, UINT_MAX));
    CHECK(!handbrake_axis_matches(NULL, 0x1234, 0xabcd, 255));
    config.enabled = 0;
    CHECK(!handbrake_axis_matches(&config, 0x1234, 0xabcd, 255));
    config = handbrake_parse_axis("046d:c24f:2:invert", NULL);
    CHECK(!handbrake_axis_matches(&config, 0x046d, 0xc24f, 2));
    config.axis = 0;
    CHECK(!handbrake_axis_matches(&config, 0x046d, 0xc24f, 0));
    config = handbrake_parse_axis("046d:c262:2", NULL);
    CHECK(handbrake_axis_matches(&config, 0x046d, 0xc262, 2)); /* separate from G29 */
    config = handbrake_parse_axis("off", NULL);
    CHECK(!handbrake_axis_matches(&config, 0, 0, 0));
}

static void test_exhaustive_signed_input(void)
{
    struct handbrake_axis_config normal = handbrake_parse_axis("1234:abcd:0:normal", NULL);
    struct handbrake_axis_config invert = handbrake_parse_axis("1234:abcd:0:invert", NULL);
    struct handbrake_axis_config disabled = handbrake_parse_axis("off", NULL);
    int value, previous_normal = -1, previous_inverted = -1;

    CHECK(handbrake_axis_value(&normal, -32768) == 0);
    CHECK(handbrake_axis_value(&normal, 32767) == 65535);
    CHECK(handbrake_axis_value(&invert, -32768) == 65535);
    CHECK(handbrake_axis_value(&invert, 32767) == 0);
    for (value = -32768; value <= 32767; ++value)
    {
        int normalized = handbrake_axis_value(&normal, value);
        int inverted = handbrake_axis_value(&invert, value);
        CHECK(normalized >= 0 && normalized <= 65535);
        CHECK(inverted >= 0 && inverted <= 65535);
        CHECK(normalized + inverted == 65535);
        CHECK(handbrake_axis_value(&invert, inverted - 32768) == normalized);
        CHECK(handbrake_axis_value(&disabled, value) == value);
        CHECK(handbrake_axis_value(NULL, value) == value);
        if (value != -32768)
        {
            CHECK(normalized - previous_normal == 1);
            CHECK(inverted - previous_inverted == -1);
        }
        previous_normal = normalized;
        previous_inverted = inverted;
    }
}

int main(void)
{
    test_parser();
    test_identity_and_axis_scope();
    test_exhaustive_signed_input();
    puts("Handbrake C helpers: parser, device/axis scope, G29 exclusion and exhaustive Sint16 tests passed.");
    return EXIT_SUCCESS;
}
