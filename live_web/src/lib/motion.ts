// Svelte transitions take a JS duration, so the CSS reduced-motion tokens don't
// reach them. Every animated directive goes through this instead.
const reduce =
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)');

export function motionMs(ms: number): number {
  return reduce && reduce.matches ? 0 : ms;
}
