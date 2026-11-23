/**
 * Our own configuration saves, so that the `config` event they cause is not reported as a change
 * made by someone else. The event may arrive before the HTTP response (hence the time window).
 */
const own = new Set<string>();
let pending = 0;
let lastSave = 0;
const WINDOW_MS = 3000;

export function beginOwnSave(): () => void {
  pending += 1;
  lastSave = Date.now();
  return () => {
    pending = Math.max(0, pending - 1);
    lastSave = Date.now();
  };
}

export function rememberOwnEtag(etag: string): void {
  own.add(etag);
  if (own.size > 50) {
    const first = own.values().next().value;
    if (first !== undefined) own.delete(first);
  }
}

export function isOwnEtag(etag: string | undefined | null, now = Date.now()): boolean {
  if (etag && own.has(etag)) return true;
  return pending > 0 || now - lastSave < WINDOW_MS;
}
