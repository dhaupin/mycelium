/**
 * ============================================================================
 * Clock guard
 * ============================================================================
 *
 * PURPOSE:
 * The half of clock safety that `createClock` cannot provide: whether a
 * **freshness** answer may be given at all.
 *
 * WHY DURATIONS ARE NOT FRESHNESS:
 * `createClock` keeps every duration on a monotonic source and clamps a
 * backwards step, which is right for a breaker window, a rate limit or a retry
 * delay: those measure how long something took, and time standing still is a
 * safe answer. Freshness is the opposite question. "Is this nonce still inside
 * its TTL" and "is this hold still live" compare a wall stamp to the wall clock,
 * and a step in that clock does not make time pass - it makes the comparison
 * wrong:
 *
 *   - a backwards step re-admits a replay: the window looks fresh again;
 *   - a forwards step voids a live hold or session at once.
 *
 * Both answers are silent, and both are worse than a refusal. So this module
 * refuses while the clock is untrusted, with `CLOCK_UNTRUSTED`.
 *
 * HOW A STEP IS SEEN:
 * Wall and monotonic time are sampled together. Ordinary time passing moves
 * both by the same amount, so `wallDelta - monoDelta` is zero. A step leaves the
 * difference behind, and a difference beyond `budgetMs` is a step. Trust returns
 * after `settleMs` of monotonic time with no further step, measured on the
 * monotonic clock so the wait cannot itself be shortened by the clock being
 * wrong.
 *
 * A DECISION SAMPLES:
 * `trusted()` samples before it answers, and every helper here samples first, so
 * a caller that never sampled cannot read a freshness answer through a step.
 * ============================================================================
 */
/** The wall clock moved further than the budget, so a freshness answer is refused. */
export class ClockUntrustedError extends Error {
    constructor(decision, jumpMs, direction, budgetMs) {
        super(`qos: refusing ${decision} - the wall clock moved ${jumpMs} ms ${direction ?? ''}, more than the ${budgetMs} ms budget`);
        this.decision = decision;
        this.jumpMs = jumpMs;
        this.direction = direction;
        this.budgetMs = budgetMs;
        this.code = 'CLOCK_UNTRUSTED';
        this.name = 'ClockUntrustedError';
    }
}
function defaultMono() {
    const perf = globalThis.performance;
    if (perf && typeof perf.now === 'function')
        return () => perf.now();
    return () => Date.now();
}
export function createClockGuard(options = {}) {
    const budgetMs = options.budgetMs ?? 1000;
    const settleMs = options.settleMs ?? 60000;
    const wall = options.wall ?? Date.now;
    const mono = options.mono ?? defaultMono();
    if (!Number.isFinite(budgetMs) || budgetMs < 0)
        throw new Error('qos: budgetMs must be >= 0');
    if (!Number.isFinite(settleMs) || settleMs < 0)
        throw new Error('qos: settleMs must be >= 0');
    let wallAt = null;
    let monoAt = 0;
    let untrustedAtMono = null;
    let steps = 0;
    let lastJumpMs = 0;
    let lastDirection = null;
    const isTrusted = (nowMono) => untrustedAtMono === null || nowMono - untrustedAtMono >= settleMs;
    const sample = () => {
        const nowWall = wall();
        const nowMono = mono();
        if (!Number.isFinite(nowWall) || !Number.isFinite(nowMono)) {
            throw new Error('qos: a clock guard source must return a finite number');
        }
        if (wallAt === null) {
            wallAt = nowWall;
            monoAt = nowMono;
            return { jumpMs: 0, direction: null, trusted: true, settled: false };
        }
        const skew = nowWall - wallAt - (nowMono - monoAt);
        wallAt = nowWall;
        monoAt = nowMono;
        if (Math.abs(skew) > budgetMs) {
            steps += 1;
            lastJumpMs = Math.round(skew);
            lastDirection = skew < 0 ? 'backward' : 'forward';
            untrustedAtMono = nowMono;
            return { jumpMs: lastJumpMs, direction: lastDirection, trusted: false, settled: false };
        }
        if (untrustedAtMono !== null && isTrusted(nowMono)) {
            untrustedAtMono = null;
            return { jumpMs: Math.round(skew), direction: null, trusted: true, settled: true };
        }
        return { jumpMs: Math.round(skew), direction: null, trusted: isTrusted(nowMono), settled: false };
    };
    const assertTrusted = (decision) => {
        // Sampling here is the point: a decision cannot read a freshness answer
        // through a step that no timer happened to notice.
        sample();
        if (untrustedAtMono === null)
            return;
        throw new ClockUntrustedError(decision, lastJumpMs, lastDirection, budgetMs);
    };
    return {
        sample,
        trusted() {
            return sample().trusted;
        },
        assertTrusted,
        withinWindow(atWall, maxAgeMs) {
            assertTrusted('a freshness check');
            if (!Number.isFinite(atWall))
                throw new Error('qos: withinWindow needs the wall stamp it is checking');
            if (!Number.isFinite(maxAgeMs) || maxAgeMs < 0) {
                throw new Error('qos: withinWindow needs a non-negative window');
            }
            const age = wall() - atWall;
            // A stamp from the future is a clock event, not a fresh envelope: reading
            // the negative age as "inside the window" is how a backwards step admits
            // a replay.
            if (age < -budgetMs)
                throw new ClockUntrustedError('a stamp in the future', -age, 'backward', budgetMs);
            return age <= maxAgeMs;
        },
        isBefore(timeoutWall) {
            assertTrusted('a liveness check');
            if (!Number.isFinite(timeoutWall))
                throw new Error('qos: isBefore needs the wall timeout it is checking');
            return wall() < timeoutWall;
        },
        stats() {
            return Object.freeze({
                budgetMs,
                settleMs,
                trusted: isTrusted(mono()),
                steps,
                lastJumpMs,
                lastDirection,
            });
        },
    };
}
