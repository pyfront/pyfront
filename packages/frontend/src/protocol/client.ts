import type { PatchOp, ServerMessage } from "./types";

export interface ClientMetrics {
  wsSentCount: number;
  wsRecvCount: number;
  status: "connecting" | "connected" | "reconnecting" | "closed";
  lastError: string | null;
}

export interface PyFrontClientOptions {
  sessionId: string;
  sessionToken: string;
  onPatch: (ops: PatchOp[]) => void;
  onError?: (code: string, message: string) => void;
  onStatusChange?: (status: ClientMetrics["status"]) => void;
}

export class PyFrontClient {
  private ws: WebSocket | null = null;
  private reqCounter = 0;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  private disposed = false;

  public metrics: ClientMetrics = {
    wsSentCount: 0,
    wsRecvCount: 0,
    status: "connecting",
    lastError: null,
  };

  constructor(private readonly options: PyFrontClientOptions) {}

  connect(): void {
    if (this.disposed) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${window.location.host}/_pyfront/ws?session_id=${encodeURIComponent(
      this.options.sessionId,
    )}&token=${encodeURIComponent(this.options.sessionToken)}`;

    this.setStatus(this.reconnectAttempt > 0 ? "reconnecting" : "connecting");
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.addEventListener("open", () => {
      this.reconnectAttempt = 0;
      this.setStatus("connected");
    });

    ws.addEventListener("message", (ev) => {
      this.metrics.wsRecvCount += 1;
      try {
        const msg = JSON.parse(String(ev.data)) as ServerMessage;
        if (msg.v !== 1) return;
        if (msg.type === "patch") {
          this.options.onPatch(msg.ops);
        } else if (msg.type === "error") {
          this.metrics.lastError = `${msg.code}: ${msg.message}`;
          this.options.onError?.(msg.code, msg.message);
        }
      } catch {
        // Ignore malformed server payload safely without crashing UI.
      }
    });

    ws.addEventListener("close", (ev) => {
      if (this.disposed || ev.code === 1008) {
        this.setStatus("closed");
        return;
      }
      this.scheduleReconnect();
    });

    ws.addEventListener("error", () => {
      // Close event handles reconnect cleanly.
    });
  }

  sendEvent(
    handlerId: string,
    event: { name: string; target_id: string; value: unknown },
    signals: Record<string, unknown>,
  ): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.metrics.lastError = "DISCONNECTED: WebSocket is not connected.";
      this.options.onError?.("DISCONNECTED", "Server connection is reconnecting; please retry.");
      return;
    }
    this.reqCounter += 1;
    const payload = JSON.stringify({
      v: 1,
      type: "event",
      request_id: `req-${this.reqCounter}`,
      handler_id: handlerId,
      event,
      signals,
    });
    this.ws.send(payload);
    this.metrics.wsSentCount += 1;
  }

  dispose(): void {
    this.disposed = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.ws?.close();
    this.ws = null;
    this.setStatus("closed");
  }

  private setStatus(status: ClientMetrics["status"]): void {
    this.metrics.status = status;
    this.options.onStatusChange?.(status);
  }

  private scheduleReconnect(): void {
    const baseMs = Math.min(10000, 250 * 2 ** this.reconnectAttempt);
    this.reconnectAttempt += 1;
    this.setStatus("reconnecting");
    this.reconnectTimer = window.setTimeout(() => {
      this.connect();
    }, baseMs);
  }
}
