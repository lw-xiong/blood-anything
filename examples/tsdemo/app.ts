export function sum(a: number, b: number): number {
  return a + b;
}

export function clamp(value: number, low: number, high: number): number {
  if (value < low) return low;
  if (value > high) return high;
  return value;
}

export const pick = (a: number, b: number): number => a > b ? a : b;
