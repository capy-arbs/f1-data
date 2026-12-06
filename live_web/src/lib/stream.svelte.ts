import type { View } from './types';

export type Connection = 'connecting' | 'live' | 'reconnecting';

/** Subscribes to the server's view stream. EventSource reconnects on its own;
 *  this only tracks state for the header. */
export function connectStream(onView: (v: View) => void, onState: (c: Connection) => void): () => void {
  const es = new EventSource('api/stream');
  onState('connecting');
  es.addEventListener('view', (e) => {
    onState('live');
    onView(JSON.parse((e as MessageEvent).data));
  });
  es.onerror = () => onState('reconnecting');
  return () => es.close();
}
