/**
 * ============================================================================
 * Clock
 * ============================================================================
 *
 * PURPOSE:
 * A monotonic clock for the things that measure *duration*.
 *
 * WHY:
 * `Date.now()` is a wall clock. NTP steps it, containers resync it, a laptop
 * resumes from sleep and it moves by hours in either direction. Every duration
 * measured against it inherits that jump:
 *
 *   - a circuit breaker that opens for 30 s stays open for three hours after a
 *     backwards step, because `now` never reaches `openedAt + 30s`;
 *   - a rate limiter that counts calls in a 1 s window counts calls from ten
 *     minutes ago as current, so the limiter locks out;
 *   - a forwards step does the opposite and opens the window early.
 *
 * `performance.now()` is monotonic: it advances at one rate and never jumps,
 * whatever the wall clock does. It is the default source here. A supplied
 * source is clamped so it cannot move backwards either, and the total clamped
 * movement is reported as `skew()`.
 *
 * WHAT IT DOES NOT FIX:
 * A forwards jump in a custom wall-clock source. Clamping can hold time still
 * but cannot un-spend it. Use the default source.
 * ============================================================================
 */
/**
 * Wrap a clock source so it cannot go backwards.
 * @param source milliseconds; defaults to `performance.now()` when available
 */
export function createClock(source) {
    const read = source ?? defaultSource();
    let lastSeen = Number.NEGATIVE_INFINITY;
    let lastRaw = Number.NEGATIVE_INFINITY;
    let skewTotal = 0;
    return {
        now() {
            const value = read();
            if (!Number.isFinite(value)) {
                throw new Error('qos: a clock source must return a finite number');
            }
            // Count the movement once per step back, not once per read while behind.
            if (value < lastRaw)
                skewTotal += lastRaw - value;
            lastRaw = value;
            if (value < lastSeen)
                return lastSeen;
            lastSeen = value;
            return value;
        },
        skew: () => skewTotal,
    };
}
function defaultSource() {
    const perf = globalThis.performance;
    if (perf && typeof perf.now === 'function')
        return () => perf.now();
    return () => Date.now();
}
// The guard belongs to the same question - what may I believe about the wall
// clock - so a sibling imports time from one subpath: `@creadev.org/qos/clock`.
export { createClockGuard, ClockUntrustedError } from './clock-guard.js';
