/** Live WebSocket helper: updates tick/state; reconnects on drop; never used for archived /run/:id. */

export type LiveMessage = { type: string; data: Partial<unknown> };

export type LiveSocketHandlers = {
  onData: (data: Partial<unknown>) => void;
  onOpen?: () => void;
  onClose?: () => void;
  onError?: () => void;
};

export type LiveSocketOptions = {
  /** Host for ws URL, e.g. window.location.host */
  host: string;
  /** https → wss */
  secure?: boolean;
  /** Reconnect delay in ms (bounded). */
  reconnectMs?: number;
  /** Injected WebSocket ctor for Vitest. */
  WebSocketImpl?: typeof WebSocket;
};

export type LiveSocketHandle = {
  close: () => void;
  /** True while intentionally closed (no reconnect). */
  closed: () => boolean;
};

export function liveWsUrl(host: string, secure = false): string {
  return `${secure ? "wss" : "ws"}://${host}/ws/live`;
}

/**
 * Open /ws/live with automatic reconnect until close().
 * Callers must not open this when viewing an archived /run/:id.
 */
export function connectLiveSocket(handlers: LiveSocketHandlers, options: LiveSocketOptions): LiveSocketHandle {
  const WebSocketImpl = options.WebSocketImpl ?? WebSocket;
  const delay = options.reconnectMs ?? 1500;
  let intentionalClose = false;
  let socket: WebSocket | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function open() {
    if (intentionalClose) return;
    clearTimer();
    const url = liveWsUrl(options.host, options.secure);
    socket = new WebSocketImpl(url);
    socket.onopen = () => handlers.onOpen?.();
    socket.onerror = () => handlers.onError?.();
    socket.onmessage = (event: MessageEvent) => {
      try {
        const message = JSON.parse(String(event.data)) as LiveMessage;
        if (message.data) handlers.onData(message.data);
      } catch {
        /* ignore malformed frames */
      }
    };
    socket.onclose = () => {
      handlers.onClose?.();
      socket = null;
      if (intentionalClose) return;
      clearTimer();
      timer = setTimeout(open, delay);
    };
  }

  open();

  return {
    close() {
      intentionalClose = true;
      clearTimer();
      if (socket) {
        socket.close();
        socket = null;
      }
    },
    closed: () => intentionalClose,
  };
}

/** Merge a WS tick update into local state without changing selected run_id. */
export function applyLiveTick<T extends { game?: { game_tick?: number | null }; run?: { run_id?: string | null } }>(
  current: T,
  patch: Partial<T>,
  selectedRunId: string | null,
): T {
  if (selectedRunId) return current;
  const nextRun = (patch as { run?: { run_id?: string | null } }).run?.run_id;
  if (nextRun && current.run?.run_id && nextRun !== current.run.run_id) {
    // Live feed jumped run; still accept (operator wants newest live), but never when archived.
  }
  return { ...current, ...patch, game: { ...(current.game ?? {}), ...((patch as { game?: object }).game ?? {}) } } as T;
}
