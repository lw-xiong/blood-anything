export function slugify(text) {
  let out = "";
  let pending = false;
  const s = text.trim().toLowerCase();
  for (const ch of s) {
    if (/[a-z0-9]/.test(ch)) {
      if (pending && out.length > 0) out += "-";
      pending = false;
      out += ch;
    } else if (out.length > 0) {
      pending = true;
    }
  }
  return out;
}

export function sum(a, b) {
  return a + b;
}

export function clamp(value, low, high) {
  if (value < low) return low;
  if (value > high) return high;
  return value;
}
