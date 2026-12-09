/* SPDX-License-Identifier: LGPL-2.1-or-later
 *
 * Optional G29 pedal inversion helpers for Wine's SDL joystick backend.
 * The caller MUST restrict use to the Logitech G29 (046d:c24f), and pass
 * original SDL axis indices before remapping them to HID slots.
 * SDL axis values must be Sint16 values, promoted to int.
 */
#ifndef G29_PEDALS_H
#define G29_PEDALS_H

#include <stddef.h>
#include <string.h>

enum
{
    G29_THROTTLE = 1,
    G29_BRAKE = 2,
    G29_CLUTCH = 4,
    G29_ALL = G29_THROTTLE | G29_BRAKE | G29_CLUTCH
};

static inline int g29_ascii_space(char ch)
{
    return ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r' || ch == '\f' || ch == '\v';
}

static inline int g29_token_equals(const char *start, const char *end, const char *token)
{
    size_t length = (size_t)(end - start);
    return length == strlen(token) && !memcmp(start, token, length);
}

/* Unknown tokens, empty comma-separated tokens, and combinations with off
 * reject the complete setting. NULL, empty and whitespace-only strings are
 * valid disabled settings. valid may be NULL.
 */
static inline unsigned int g29_parse_pedals(const char *value, int *valid)
{
    const char *cursor = value, *start, *end;
    unsigned int mask = 0;

    if (valid) *valid = 1;
    if (!cursor) return 0;
    while (g29_ascii_space(*cursor)) ++cursor;
    if (!*cursor) return 0;

    for (;;)
    {
        start = cursor;
        while (*cursor && *cursor != ',') ++cursor;
        end = cursor;
        while (start < end && g29_ascii_space(*start)) ++start;
        while (end > start && g29_ascii_space(end[-1])) --end;

        if (start == end) break;
        if (g29_token_equals(start, end, "off"))
        {
            if (!mask && !*cursor) return 0;
            break;
        }
        if (g29_token_equals(start, end, "throttle")) mask |= G29_THROTTLE;
        else if (g29_token_equals(start, end, "brake")) mask |= G29_BRAKE;
        else if (g29_token_equals(start, end, "clutch")) mask |= G29_CLUTCH;
        else if (g29_token_equals(start, end, "all")) mask |= G29_ALL;
        else break;

        if (!*cursor) return mask;
        ++cursor;
    }

    if (valid) *valid = 0;
    return 0;
}

static inline int g29_is_device(unsigned int vendor, unsigned int product)
{
    return vendor == 0x046d && product == 0xc24f;
}

/* Linux's G29 SDL/evdev order is X,Y,Z,Rz: steering,clutch,throttle,brake.
 * Convert to the corrected G29 HID slot order X,Y,Rz,Z:
 * steering,clutch,brake,throttle. Non-G29 callers must not use this mapping.
 */
static inline unsigned int g29_sdl_axis_slot(unsigned int axis)
{
    if (axis == 2) return 3;
    if (axis == 3) return 2;
    return axis;
}

/* Normalize signed SDL input to Wine's unsigned HID range [0,65535].
 * Reverse only selected pedals. -value-1 preserves both asymmetric signed
 * endpoints exactly; negating Sint16 directly would overflow at -32768.
 */
static inline int g29_sdl_axis_value(unsigned int mask, unsigned int axis, int value)
{
    unsigned int pedal = 0;

    if (axis == 1) pedal = G29_CLUTCH;
    else if (axis == 2) pedal = G29_THROTTLE;
    else if (axis == 3) pedal = G29_BRAKE;
    if (mask & pedal) value = -value - 1;
    return value + 32768;
}

#endif /* G29_PEDALS_H */
