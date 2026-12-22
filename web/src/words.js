/**
 * words.js - a small count, spelled.
 *
 * Pages that describe the shell ("seven verbs", "five schemes") used to keep
 * the numeral by hand, and every one of them drifted: the landing said five
 * verbs while the CLI shipped seven, and the style guide said four schemes
 * while the pack shipped five. A page that counts a live list spells the count
 * from the list instead.
 */
const WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']

export default function countWord(n) {
  return WORDS[n] ?? String(n)
}
