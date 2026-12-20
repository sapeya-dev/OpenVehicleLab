// WebSocket client: reconnects with backoff and detects missing batches.
// A gap is never filled in; the store is told so charts break the line.

import type { Status, StreamRecord } from "./api";

export type ConnState = "connecting" | "open" | "closed" | "unauthorized";

export interface BatchMessage {
  type: "batch"; seq: number; session_id: string; records: StreamRecord[]; dropped_batches?: number;
}
export type ServerMessage =
  | BatchMessage
  | ({ type: "hello"; client_id: string } & Status)
  | ({ type: "status" } & Status)
  | { type: "subscribed"; signals: string[] }
  | { type: "error"; detail: string };

export interface SeqCheck { gap: boolean; missing: number }

/** Compare a batch sequence number with the last one seen. */
export function checkSeq(last: number | null, msg: Pick<BatchMessage, "seq" | "dropped_batches">): SeqCheck {
  const dropped = msg.dropped_batches ?? 0;
  if (last === null) return { gap: dropped > 0, missing: dropped };
  const skipped = Math.max(0, msg.seq - last - 1);
  const missing = Math.max(skipped, dropped);
  return { gap: missing > 0, missing };
}

export interface StreamHandlers {
  onBatch(msg: BatchMessage, check: SeqCheck): void;
  onStatus(status: Status): void;
  onState(state: ConnState): void;
  onReconnect(): void;
}

export class StreamClient {
  private ws: WebSocket | null = null;
  private lastSeq: number | null = null;
  private attempt = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private closed = false;
  private subscription: string[] | null = null;

  constructor(private url: string, private h: StreamHandlers) {}

  start(): void {
    this.closed = false;
    this.connect();
  }

  stop(): void {
    this.closed = true;
    if (this.timer) clearTimeout(this.timer);
    this.ws?.close();
  }

  subscribe(signals: string[] | null): void {
    this.subscription = signals;
    this.sendSubscription();
  }

  private sendSubscription(): void {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    this.ws.send(JSON.stringify(this.subscription ? { type: "subscribe", signals: this.subscription } : { type: "unsubscribe" }));
  }

  private connect(): void {
    this.h.onState("connecting");
    const ws = new WebSocket(this.url);
    this.ws = ws;
    let opened = false;
    ws.onopen = () => {
      opened = true;
      this.attempt = 0;
      this.lastSeq = null;
      this.h.onState("open");
      this.sendSubscription();
    };
    ws.onmessage = (ev) => {
      let msg: ServerMessage;
      try { msg = JSON.parse(ev.data); } catch { return; }
      if (msg.type === "batch") {
        const check = checkSeq(this.lastSeq, msg);
        this.lastSeq = msg.seq;
        this.h.onBatch(msg, check);
      } else if (msg.type === "hello") {
        this.h.onReconnect();
        this.h.onStatus(msg);
      } else if (msg.type === "status") {
        this.h.onStatus(msg);
      }
    };
    ws.onclose = (ev) => {
      this.ws = null;
      if (ev.code === 1008) {
        this.h.onState("unauthorized");
        return;
      }
      this.h.onState("closed");
      if (this.closed) return;
      const delay = Math.min(30_000, 1000 * 2 ** Math.min(this.attempt, 5));
      this.attempt += opened ? 0 : 1;
      this.timer = setTimeout(() => this.connect(), delay);
    };
  }
}
