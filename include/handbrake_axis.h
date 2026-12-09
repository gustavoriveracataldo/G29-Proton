/* SPDX-License-Identifier: LGPL-2.1-or-later
 *
 * Optional per-device, per-axis SDL input normalization for a handbrake.
 * Setting syntax: HANDBRAKE_AXIS=vvvv:pppp:N[:normal|:invert].
 * The caller must use handbrake_axis_matches() with the original SDL axis
 * index before changing a value. Logitech G29 axes are always excluded.
 * Raw SDL values must be Sint16 values promoted to int.
 */
#ifndef HANDBRAKE_AXIS_H
#define HANDBRAKE_AXIS_H

#include <stddef.h>
#include <string.h>

struct handbrake_axis_config
{
    unsigned int vendor, product, axis;
    int enabled, invert;
};

static inline int handbrake_ascii_space(char ch)
{
    return ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r' || ch == '\f' || ch == '\v';
}

static inline int handbrake_hex_digit(char ch)
{
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

/* Outer ASCII whitespace is allowed; internal whitespace is not. Parsing
 * consumes the complete setting and rejects malformed input without keeping
 * partially parsed IDs or axis values. valid may be NULL.
 */
static inline struct handbrake_axis_config handbrake_parse_axis(const char *value, int *valid)
{
    const struct handbrake_axis_config disabled = {0, 0, 0, 0, 0};
    struct handbrake_axis_config result = {0, 0, 0, 0, 0};
    const char *start = value, *end, *cursor;
    unsigned int i;

    if (valid) *valid = 1;
    if (!start) return disabled;
    end = start + strlen(start);
    while (start < end && handbrake_ascii_space(*start)) ++start;
    while (end > start && handbrake_ascii_space(end[-1])) --end;
    if (start == end || ((end - start) == 3 && !memcmp(start, "off", 3))) return disabled;

    if ((end - start) < 11 || start[4] != ':' || start[9] != ':') goto invalid;
    for (i = 0; i < 4; ++i)
    {
        int vendor_digit = handbrake_hex_digit(start[i]);
        int product_digit = handbrake_hex_digit(start[i + 5]);
        if (vendor_digit < 0 || product_digit < 0) goto invalid;
        result.vendor = result.vendor * 16 + (unsigned int)vendor_digit;
        result.product = result.product * 16 + (unsigned int)product_digit;
    }

    cursor = start + 10;
    if (*cursor < '0' || *cursor > '9') goto invalid;
    while (cursor < end && *cursor != ':')
    {
        if (*cursor < '0' || *cursor > '9') goto invalid;
        /* Previous iterations keep axis <= 255, so this multiplication
         * cannot overflow even for arbitrarily long decimal strings. */
        result.axis = result.axis * 10 + (unsigned int)(*cursor - '0');
        if (result.axis > 255) goto invalid;
        ++cursor;
    }
    if (cursor < end)
    {
        ++cursor;
        if ((end - cursor) != 6) goto invalid;
        if (!memcmp(cursor, "invert", 6)) result.invert = 1;
        else if (memcmp(cursor, "normal", 6)) goto invalid;
    }
    result.enabled = 1;
    return result;

invalid:
    if (valid) *valid = 0;
    return disabled;
}

static inline int handbrake_axis_matches(const struct handbrake_axis_config *config,
                                         unsigned int vendor, unsigned int product,
                                         unsigned int original_axis)
{
    /* Preserve the G29's independent pedal mapping and inversion policy. */
    if (vendor == 0x046d && product == 0xc24f) return 0;
    return config && config->enabled && config->vendor == vendor &&
           config->product == product && config->axis == original_axis;
}

/* Call for an axis selected by handbrake_axis_matches(). Disabled/NULL
 * settings leave the raw signed value unchanged as an additional safeguard.
 * All enabled conversions produce the exact unsigned range [0,65535].
 */
static inline int handbrake_axis_value(const struct handbrake_axis_config *config, int value)
{
    if (!config || !config->enabled) return value;
    return config->invert ? 32767 - value : value + 32768;
}

#endif /* HANDBRAKE_AXIS_H */
