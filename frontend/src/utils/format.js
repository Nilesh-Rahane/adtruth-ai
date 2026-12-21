export function fmtINR(value, compact = false) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const n = Number(value);
  if (compact) {
    const abs = Math.abs(n);
    if (abs >= 1e7) return `${n < 0 ? "−" : ""}₹${(abs / 1e7).toFixed(2)} Cr`;
    if (abs >= 1e6) return `${n < 0 ? "−" : ""}₹${(abs / 1e6).toFixed(2)}M`;
    if (abs >= 1e5) return `${n < 0 ? "−" : ""}₹${(abs / 1e5).toFixed(2)}L`;
    if (abs >= 1e3) return `${n < 0 ? "−" : ""}₹${(abs / 1e3).toFixed(1)}K`;
  }
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: Math.abs(n) >= 1000 ? 0 : 2,
  }).format(n);
}

export function fmtNum(value, decimals = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return new Intl.NumberFormat("en-IN", {
    maximumFractionDigits: decimals,
    minimumFractionDigits: decimals,
  }).format(Number(value));
}

export function fmtPct(ratio, decimals = 2) {
  if (ratio === null || ratio === undefined || Number.isNaN(Number(ratio))) return "—";
  return `${(Number(ratio) * 100).toFixed(decimals)}%`;
}

export function fmtX(val, decimals = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return `${Number(val).toFixed(decimals)}x`;
}

export const CANONICAL_CITIES = [
  "Ahmedabad",
  "Bengaluru",
  "Chennai",
  "Delhi",
  "Hyderabad",
  "Jaipur",
  "Kolkata",
  "Mumbai",
  "Pune",
];
