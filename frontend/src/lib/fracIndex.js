// Dense ASCII keys, matching backend/collab/order.py and PostgreSQL C collation.
const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
export function between(left = null, right = null) {
  if (left != null && right != null && left >= right) throw new Error("Order bounds must increase");
  if ([left, right].some((key) => key != null && [...key].some((char) => !alphabet.includes(char))))
    throw new Error("Invalid order key");
  let prefix = "",
    offset = 0;
  while (prefix.length < 250) {
    const lower = left && offset < left.length ? alphabet.indexOf(left[offset]) : 0;
    if (right != null && offset >= right.length)
      throw new Error("Order interval needs rebalancing");
    const upper = right != null ? alphabet.indexOf(right[offset]) : alphabet.length - 1;
    if (upper - lower > 1) return prefix + alphabet[Math.floor((lower + upper) / 2)];
    prefix += alphabet[lower];
    if (upper > lower) right = null;
    offset++;
  }
  throw new Error("Order key needs rebalancing");
}

export function initialKeys(rows, idField = "id") {
  const keys = Object.create(null);
  rows.forEach((row, index) => {
    keys[row[idField]] = `a${String(index).padStart(12, "0")}V`;
  });
  return keys;
}
