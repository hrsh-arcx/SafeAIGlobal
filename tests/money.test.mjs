import test from "node:test";
import assert from "node:assert/strict";
import { parseRupees, formatPaise } from "../wallet/static/money.mjs";

test("rupee digits convert exactly to integer paise", () => {
  for (const [input, expected] of [
    ["500", 50000],
    ["125.00", 12500],
    ["0.29", 29],
    ["1.1", 110],
    [" 001.05 ", 105],
    ["90071992547409.91", Number.MAX_SAFE_INTEGER],
  ]) {
    assert.equal(parseRupees(input), expected);
  }
});

test("invalid and out-of-range amounts are rejected without rounding", () => {
  for (const value of [
    "",
    "0",
    "0.00",
    "-1",
    "+1",
    "1.001",
    "1e3",
    "1,000",
    ".50",
    "1.",
    "NaN",
    "Infinity",
    "90071992547409.92",
    "999999999999999",
  ]) {
    assert.throws(() => parseRupees(value), undefined, value);
  }
});

test("formatting preserves cents at the maximum and across many wallets", () => {
  assert.equal(formatPaise(0), "₹0.00");
  assert.equal(formatPaise(12500), "₹125.00");
  assert.equal(formatPaise(Number.MAX_SAFE_INTEGER), "₹90,071,992,547,409.91");
  assert.equal(formatPaise(9007199254740991n * 3n), "₹270,215,977,642,229.73");
});
