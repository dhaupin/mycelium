'use strict';

/**
 * T56: small JSON payload predicates for the Node CLI.
 *
 * This mirrors `mycelium/filters.py`: scalar equality, `$eq`, `$ne`, `$in`,
 * `$nin`, `$gt`, `$gte`, `$lt`, `$lte`, `$exists`, and top-level
 * `$and`/`$or`. Comparisons are strict for equality and only compare numbers
 * with numbers or strings with strings.
 */

const MISSING = Symbol('missing');
const COMPARISONS = new Set(['$eq', '$ne', '$gt', '$gte', '$lt', '$lte']);
const MEMBERSHIP = new Set(['$in', '$nin']);
const COMBINATORS = new Set(['$and', '$or']);

function isObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function validateField(expected) {
    if (!isObject(expected)) return;
    const operators = Object.keys(expected).filter((key) => key.startsWith('$'));
    if (operators.length === 0) return;
    if (operators.length !== Object.keys(expected).length) {
        throw new Error('filter operator objects cannot mix field names and operators');
    }
    for (const [operator, operand] of Object.entries(expected)) {
        if (operator === '$exists') {
            if (typeof operand !== 'boolean') throw new Error('$exists needs a boolean');
        } else if (MEMBERSHIP.has(operator)) {
            if (!Array.isArray(operand)) throw new Error(`${operator} needs a list`);
        } else if (!COMPARISONS.has(operator)) {
            throw new Error(`unknown filter operator: ${operator}`);
        }
    }
}

function field(payload, name) {
    if (!isObject(payload)) return MISSING;
    return Object.prototype.hasOwnProperty.call(payload, name) ? payload[name] : MISSING;
}

function deepEqual(left, right) {
    if (left === right) return true;
    if (typeof left !== typeof right) return false;
    if (Array.isArray(left) || Array.isArray(right)) {
        if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) {
            return false;
        }
        return left.every((entry, index) => deepEqual(entry, right[index]));
    }
    if (isObject(left) && isObject(right)) {
        const leftKeys = Object.keys(left);
        const rightKeys = Object.keys(right);
        return (
            leftKeys.length === rightKeys.length &&
            leftKeys.every(
                (key) =>
                    Object.prototype.hasOwnProperty.call(right, key) &&
                    deepEqual(left[key], right[key])
            )
        );
    }
    return false;
}

function ordered(actual, expected) {
    return (
        (typeof actual === 'number' && typeof expected === 'number') ||
        (typeof actual === 'string' && typeof expected === 'string')
    );
}

function operatorMatches(actual, operator, expected) {
    if (operator === '$exists') return (actual !== MISSING) === expected;
    if (actual === MISSING) return false;
    if (operator === '$in') return expected.some((entry) => deepEqual(entry, actual));
    if (operator === '$nin') return !expected.some((entry) => deepEqual(entry, actual));
    if (operator === '$eq') return deepEqual(actual, expected);
    if (operator === '$ne') return !deepEqual(actual, expected);
    if (!ordered(actual, expected)) return false;
    if (operator === '$gt') return actual > expected;
    if (operator === '$gte') return actual >= expected;
    if (operator === '$lt') return actual < expected;
    if (operator === '$lte') return actual <= expected;
    throw new Error(`unknown filter operator: ${operator}`);
}

function fieldMatches(actual, expected) {
    if (isObject(expected)) {
        const operators = Object.keys(expected).filter((key) => key.startsWith('$'));
        if (operators.length > 0) {
            return Object.entries(expected).every(([operator, operand]) =>
                operatorMatches(actual, operator, operand)
            );
        }
    }
    return deepEqual(actual, expected);
}

function compileField(expected) {
    if (isObject(expected)) {
        const operators = Object.keys(expected).filter((key) => key.startsWith('$'));
        if (operators.length > 0) {
            const checks = operators.map((operator) => [operator, expected[operator]]);
            return (actual) => {
                for (const [operator, operand] of checks) {
                    if (!operatorMatches(actual, operator, operand)) return false;
                }
                return true;
            };
        }
        return (actual) => deepEqual(actual, expected);
    }
    if (expected === null || typeof expected !== 'object') {
        return (actual) => actual === expected;
    }
    return (actual) => deepEqual(actual, expected);
}

const HAS_OWN = Object.prototype.hasOwnProperty;

function compileNode(where) {
    if (!isObject(where)) throw new Error('filter must be a JSON object');
    const checks = [];
    for (const [key, value] of Object.entries(where)) {
        if (COMBINATORS.has(key)) {
            if (!Array.isArray(value)) throw new Error(`${key} needs a list of filter objects`);
            const children = value.map((child) => compileNode(child));
            if (key === '$and') {
                checks.push((payload) => children.every((child) => child(payload)));
            } else {
                checks.push((payload) => children.some((child) => child(payload)));
            }
            continue;
        }
        if (key.startsWith('$')) throw new Error(`unknown top-level filter operator: ${key}`);
        validateField(value);
        const matches = compileField(value);
        checks.push((payload) => {
            const actual =
                isObject(payload) && HAS_OWN.call(payload, key) ? payload[key] : MISSING;
            return matches(actual);
        });
    }
    if (checks.length === 1) return checks[0];
    return (payload) => checks.every((check) => check(payload));
}

function compileWhere(where) {
    if (where === undefined || where === null) return null;
    return compileNode(where);
}

module.exports = { compileWhere, deepEqual };
