/* Local haul progress for the pools page.
 *
 * Mirrors `mycelium forage pools --dir <haul>`: find a haul's receipt files the
 * same way `mycelium.colony.load_receipts` does, count distinct done shards per
 * official pool, and report signed, unsigned, and left units. Everything runs
 * on text the caller already read in the tab. This module never fetches and
 * never uploads, and it does not recompute receipt hashes, metrics, or Ed25519
 * signatures; `mycelium forage verify` owns that check.
 */

export const RECEIPT_SCHEMA = 'mycelium-forage-receipt@1';
export const POOLS_SCHEMA = 'mycelium-pools@1';
const GRID_OPTIONAL_KEYS = ['residual_bits', 'block', 'fit', 'packing', 'search'];

export class ForageProgressError extends Error {
  constructor(code, message) {
    super(message);
    this.name = 'ForageProgressError';
    this.code = code;
  }
}

function fail(code, message) {
  throw new ForageProgressError(code, message);
}

function normalizeParts(path) {
  return String(path ?? '').replace(/\\/g, '/').split('/').filter(Boolean);
}

/**
 * Pick the receipt files from a collection of relative paths, in the same
 * order of precedence as the Python loader:
 *   <haul>/receipts/*.json
 *   <haul>/forays/<foray>/receipts/*.json
 *   <haul>/*.json
 * A loose selection without directories is treated as flat receipts.
 */
export function selectReceiptPaths(paths) {
  const items = (paths || []).map((path) => ({ path: String(path), parts: normalizeParts(path) }));
  const nested = items.filter((item) => item.parts.length > 1);
  if (nested.length) {
    const root = nested[0].parts[0];
    const under = nested.filter((item) => item.parts[0] === root);
    const picks = [
      under.filter((item) =>
        item.parts.length === 3 && item.parts[1] === 'receipts' && item.parts[2].endsWith('.json')),
      under.filter((item) =>
        item.parts.length === 5 && item.parts[1] === 'forays' && item.parts[3] === 'receipts' && item.parts[4].endsWith('.json')),
      under.filter((item) => item.parts.length === 2 && item.parts[1].endsWith('.json')),
    ];
    for (const pick of picks) {
      if (pick.length) return pick.map((item) => item.path).sort();
    }
    return [];
  }
  return items
    .filter((item) => item.parts.length === 1 && item.parts[0].endsWith('.json'))
    .map((item) => item.path)
    .sort();
}

/** Check the fields the progress view needs; throws on a non-receipt. */
export function validateReceiptShape(receipt, label = 'receipt') {
  if (!receipt || typeof receipt !== 'object' || Array.isArray(receipt)) {
    fail('invalid_receipt', `${label}: receipt must be a JSON object`);
  }
  if (receipt.schema !== RECEIPT_SCHEMA) {
    fail('invalid_receipt', `${label}: receipt schema must be ${RECEIPT_SCHEMA}`);
  }
  for (const field of ['shard', 'foray', 'receipt_hash']) {
    if (typeof receipt[field] !== 'string' || !receipt[field]) {
      fail('invalid_receipt', `${label}: receipt is missing ${field}`);
    }
  }
  const signature = receipt.signature;
  if (signature !== undefined && signature !== null && signature !== '' && typeof signature !== 'string') {
    fail('invalid_receipt', `${label}: receipt signature must be a string`);
  }
  return receipt;
}

export function parseReceipt(text, label = 'receipt') {
  let receipt;
  try {
    receipt = JSON.parse(String(text ?? ''));
  } catch {
    fail('invalid_json', `${label}: not valid JSON`);
  }
  return validateReceiptShape(receipt, label);
}

function positiveList(value) {
  return Array.isArray(value) && value.length > 0 ? value.length : 1;
}

/** Unit count of a foray grid, the same product `expand_units` produces. */
export function forayUnitCount(foray) {
  const grid = foray && typeof foray === 'object' ? foray.grid : null;
  if (!grid || typeof grid !== 'object') return 0;
  let units = 1;
  for (const key of ['kernel', 'dim', 'base_bits', ...GRID_OPTIONAL_KEYS]) {
    units *= positiveList(grid[key]);
  }
  return units;
}

/**
 * Pool progress for a set of receipts against the mycelium-pools@1 catalog.
 * Returns the CLI's field names plus per-pool left and unsigned counts.
 */
export function poolProgress(receipts, catalog) {
  const pools = Array.isArray(catalog?.pools) ? catalog.pools : [];
  const done = new Map();
  const counts = new Map();
  const signed = new Map();
  let signedTotal = 0;
  for (const receipt of receipts || []) {
    validateReceiptShape(receipt, receipt && receipt.shard ? receipt.shard : 'receipt');
    const foray = receipt.foray;
    if (!done.has(foray)) done.set(foray, new Set());
    done.get(foray).add(receipt.shard);
    counts.set(foray, (counts.get(foray) || 0) + 1);
    const isSigned = Boolean(receipt.signature);
    if (isSigned) signedTotal += 1;
    signed.set(foray, (signed.get(foray) || 0) + (isSigned ? 1 : 0));
  }
  const rows = pools.map((pool) => {
    const name = pool?.foray?.foray;
    const units = forayUnitCount(pool?.foray);
    const doneCount = done.get(name)?.size || 0;
    const receiptCount = counts.get(name) || 0;
    const signedCount = signed.get(name) || 0;
    return {
      id: pool.id,
      title: pool.title,
      foray: name,
      corpus: pool?.foray?.corpus?.profile,
      units,
      done: doneCount,
      left: Math.max(units - doneCount, 0),
      receipts: receiptCount,
      signed: signedCount,
      unsigned: receiptCount - signedCount,
    };
  });
  const totalUnits = rows.reduce((total, row) => total + row.units, 0);
  const totalDone = rows.reduce((total, row) => total + row.done, 0);
  const totalReceipts = rows.reduce((total, row) => total + row.receipts, 0);
  return {
    schema: POOLS_SCHEMA,
    default: typeof catalog?.default === 'string' ? catalog.default : '*',
    units: totalUnits,
    done: totalDone,
    left: Math.max(totalUnits - totalDone, 0),
    receipts: totalReceipts,
    signed: signedTotal,
    unsigned: totalReceipts - signedTotal,
    pools: rows,
  };
}

/**
 * Run the whole local haul view from `{ path, text }` entries.
 * Entries are picked with `selectReceiptPaths`, parsed strictly, then counted.
 */
export function progressFromEntries(entries, catalog) {
  const list = Array.isArray(entries) ? entries : [];
  const byPath = new Map(list.map((entry) => [String(entry.path), String(entry.text ?? '')]));
  const chosen = selectReceiptPaths(list.map((entry) => entry.path));
  if (!chosen.length) {
    fail(
      'no_receipts',
      'No receipt JSON files were found. Pick a haul folder with receipts/ or forays/<foray>/receipts/, or pick receipt files directly.',
    );
  }
  const receipts = chosen.map((path) => {
    try {
      return parseReceipt(byPath.get(path), path);
    } catch (error) {
      if (error instanceof ForageProgressError) {
        fail(error.code, `${error.message}. Pick a haul folder that holds receipts/ or forays/<foray>/receipts/.`);
      }
      throw error;
    }
  });
  return poolProgress(receipts, catalog);
}
