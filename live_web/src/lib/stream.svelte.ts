import type { View } from './types';

export type Connection = 'connecting' | 'live' | 'reconnecting' | 'closed';

/** Subscribes to a view stream. EventSource reconnects on its own after a
 *  network drop; 'closed' means the server refused the stream (an expired
 *  replay), which it won't retry. */
export function connectStream(url: string, onView: (v: View) => void, onState: (c: Connection) => void): () => void {
  const es = new EventSource(url);
  onState('connecting');
  es.addEventListener('view', (e) => {
    onState('live');
    onView(JSON.parse((e as MessageEvent).data));
  });
  es.onerror = () => onState(es.readyState === EventSource.CLOSED ? 'closed' : 'reconnecting');
  return () => es.close();
}
