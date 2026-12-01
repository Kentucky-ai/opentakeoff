// Every CSV writer shares the same formula guard; numeric credits remain numbers.
export const csvEsc = (v) => {
  const s = typeof v === "string"
    ? (/^[=+\-@\t\r\n]/.test(v) ? `'${v}` : v)
    : String(v ?? "");
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
