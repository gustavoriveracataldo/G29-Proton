
/* Hardware-independent regression. SDL API types and all effect algorithms are
 * the actual source. Only time, locks, error reporting, and USB I/O are fake. */
#include <SDL3/SDL.h>
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#undef SDL_assert
#define SDL_assert assert
#define SDL_sin sin
#define SDL_atan2 atan2
#define SDL_memcpy memcpy
#define SDL_memcmp memcmp
#undef SDL_zeroa
#undef SDL_zero
#define SDL_zeroa(x) memset(x, 0, sizeof(x))
#define SDL_zero(x) memset(&(x), 0, sizeof(x))
static Uint64 fake_now;
static unsigned packets;
static unsigned errors;
static Uint8 latest_constant;
typedef struct SDL_HIDAPI_HapticDevice { void *ctx; } SDL_HIDAPI_HapticDevice;
static Uint64 get_time_ms(void) { return fake_now; }
void SDL_LockMutex(SDL_Mutex *mutex) { (void)mutex; }
void SDL_UnlockMutex(SDL_Mutex *mutex) { (void)mutex; }
bool SDL_SetError(const char *fmt, ...) { (void)fmt; ++errors; return false; }
bool SDL_SendJoystickEffect(SDL_Joystick *joy, const void *data, int size) {
    (void)joy;
    assert(size == 7);
    const Uint8 *cmd = data;
    if ((cmd[0] & 0xf0) == 0x10 && cmd[1] == 0) latest_constant = cmd[2];
    ++packets;
    return true;
}

/* @LG4FF_SOURCE@ */

static unsigned failures, checks;
#define CHECK(cond, msg) do { ++checks; if (!(cond)) { ++failures; printf("FAIL: %s\n", msg); } } while (0)
static void setup(lg4ff_device *ctx, Uint32 length) {
    memset(ctx, 0, sizeof(*ctx));
    fake_now = 1000;
    ctx->gain = ctx->app_gain = 65535;
    ctx->spring_level = ctx->damper_level = ctx->friction_level = 100;
    CHECK(lg4ff_init_slots(ctx) == 0, "initialize slots");
    SDL_HapticEffect effect;
    memset(&effect, 0, sizeof(effect));
    effect.constant.type = SDL_HAPTIC_CONSTANT;
    effect.constant.direction.type = SDL_HAPTIC_CARTESIAN;
    effect.constant.direction.dir[0] = 1;
    effect.constant.length = length;
    effect.constant.level = 8192;
    CHECK(lg4ff_upload_effect(ctx, &effect, 0) == 0, "upload constant");
    ctx->states[0].allocated = true;
    packets = 0;
}
int main(void) {
    lg4ff_device ctx;
    SDL_HIDAPI_HapticDevice dev = {&ctx};
    setup(&ctx, SDL_HAPTIC_INFINITY);
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 0, SDL_HAPTIC_INFINITY), "infinite run API accepted");
    CHECK(test_bit(FF_EFFECT_STARTED, &ctx.states[0].flags), "infinite run starts effect (regression)");
    CHECK(ctx.effects_used == 1 && ctx.states[0].count == SDL_HAPTIC_INFINITY, "infinite iteration count preserved");
    CHECK(lg4ff_timer(&ctx) == 0, "infinite force timer succeeds");
    CHECK(ctx.peak_ffb_level == 8192 && latest_constant == 160, "infinite run produces expected motor command");
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 0, SDL_HAPTIC_INFINITY), "restart infinite accepted");
    CHECK(ctx.effects_used == 1, "restart does not duplicate effects_used");
    fake_now += 1000000000000ULL;
    CHECK(lg4ff_timer(&ctx) == 0, "long-running infinite timer");
    CHECK(ctx.effects_used == 1 && ctx.states[0].count == SDL_HAPTIC_INFINITY, "infinite length remains active without count decrement");
    SDL_HapticEffect update = ctx.states[0].effect;
    update.constant.level = -8192;
    CHECK(lg4ff_upload_effect(&ctx, &update, 0) == 0, "update infinite effect accepted");
    CHECK(lg4ff_timer(&ctx) == 0 && latest_constant == 96, "streamed force update reverses motor command");
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_StopEffect(&dev, 0), "stop API accepted");
    CHECK(ctx.effects_used == 0 && ctx.states[0].flags == 0, "zero iteration count stops effect");
    CHECK(lg4ff_timer(&ctx) == 0 && latest_constant == 128, "stop returns motor command to neutral");
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_StopEffect(&dev, 0) && ctx.effects_used == 0, "repeated stop is idempotent");

    setup(&ctx, 100);
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 0, 1), "finite one iteration starts");
    CHECK(lg4ff_timer(&ctx) == 0 && ctx.peak_ffb_level == 8192, "finite force output");
    fake_now += 100;
    CHECK(lg4ff_timer(&ctx) == 0 && ctx.effects_used == 0, "finite one iteration ends at duration");
    setup(&ctx, 100);
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 0, 2), "finite two iterations starts");
    lg4ff_timer(&ctx);
    fake_now += 100;
    lg4ff_timer(&ctx);
    CHECK(ctx.effects_used == 1 && ctx.states[0].count == 1, "finite repeat decrements once");
    fake_now += 100;
    lg4ff_timer(&ctx);
    CHECK(ctx.effects_used == 0, "finite two iterations ends");
    setup(&ctx, SDL_HAPTIC_INFINITY);
    CHECK(SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 0, 0x80000000U), "high unsigned count accepted");
    CHECK(ctx.effects_used == 1 && ctx.states[0].count == 0x80000000U, "high unsigned count starts and is preserved");
    SDL_HIDAPI_HapticDriverLg4ff_StopEffect(&dev, 0);
    CHECK(!SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, -1, 1), "negative effect id rejected");
    CHECK(!SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, LG4FF_MAX_EFFECTS, 1), "out-of-range effect id rejected");
    CHECK(!SDL_HIDAPI_HapticDriverLg4ff_RunEffect(&dev, 1, 1), "unallocated effect id rejected");
    CHECK(errors == 3, "invalid IDs emit errors only");
    printf("%u checks, %u failures\n", checks, failures);
    return failures ? 1 : 0;
}
