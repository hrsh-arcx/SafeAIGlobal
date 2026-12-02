// Parse decimal digits exactly. Convert to Number only after checking the range.
export const MAX_PAISE = 9007199254740991n;

export function parseRupees(value) {
  const match = /^(\d{1,14})(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!match)
    throw new Error(
      "Enter rupees using digits and up to 2 decimal places, e.g. 125.50.",
    );
  const paise =
    BigInt(match[1]) * 100n + BigInt((match[2] || "").padEnd(2, "0"));
  if (paise < 1n) throw new Error("Enter an amount greater than ₹0.00.");
  if (paise > MAX_PAISE)
    throw new Error("The maximum amount is ₹90,071,992,547,409.91.");
  return Number(paise);
}

export function formatPaise(value) {
  const paise = BigInt(value);
  const whole = (paise / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `₹${whole}.${(paise % 100n).toString().padStart(2, "0")}`;
}
