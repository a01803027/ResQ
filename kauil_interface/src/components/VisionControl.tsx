import { useCallback, useEffect, useRef, useState } from "react";

/** Each detector has its own connection, deadline and request correlation. */
export default function VisionControl({ node, label, url }: { node: string; label: string; url: string }) {
  const socket = useRef<WebSocket | null>(null);
  const timer = useRef<number | null>(null);
  const pending = useRef<{ id: string; action: "vision_start" | "vision_stop" } | null>(null);
  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const finish = useCallback((message: string) => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
    pending.current = null;
    setBusy(false);
    setStatus(message);
  }, []);

  useEffect(() => {
    const ws = new WebSocket(url);
    socket.current = ws;
    ws.onopen = () => setConnected(true);
    ws.onmessage = (event) => {
      try {
        const result = JSON.parse(event.data);
        if (pending.current && result.type === "lifecycle_result" && result.request_id === pending.current.id) {
          const action = pending.current.action;
          finish(result.success
            ? (action === "vision_start" ? `${label} activo.` : `${label} pausado.`)
            : `${label}: ${result.error || "El backend no pudo completar la operación."}`);
        }
      } catch { /* Non-protocol messages do not complete pending requests. */ }
    };
    ws.onclose = ws.onerror = () => {
      setConnected(false);
      finish(`${label}: conexión perdida. Comprueba FastAPI y recarga la página.`);
    };
    return () => {
      ws.onclose = ws.onerror = ws.onmessage = null;
      ws.close();
      if (timer.current !== null) window.clearTimeout(timer.current);
    };
  }, [url, label, finish]);

  const send = (action: "vision_start" | "vision_stop") => {
    if (pending.current) return;
    const ws = socket.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      finish(`${label}: sin conexión con FastAPI.`);
      return;
    }
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    pending.current = { id, action };
    setBusy(true);
    setStatus(`${label}: ${action === "vision_start" ? "iniciando" : "pausando"}…`);
    timer.current = window.setTimeout(() => {
      finish(`${label}: FastAPI no respondió en 75 s. Revisa los logs y reinicia FastAPI para cargar la versión nueva; después recarga esta página.`);
    }, 75000);
    try {
      ws.send(JSON.stringify({ type: action, request_id: id, data: { node } }));
    } catch {
      finish(`${label}: no se pudo enviar la solicitud a FastAPI.`);
    }
  };

  return (
    <div className="flex flex-col gap-1 min-w-0">
      <div className="flex items-center gap-2">
        <span aria-label={`${label} control ${connected ? "conectado" : "desconectado"}`} className={`w-2 h-2 rounded-full ${connected ? "bg-green-400" : "bg-red-500"}`} />
        <button disabled={!connected || busy} onClick={() => send("vision_start")}
          className="text-xs font-bold px-4 py-2 rounded-lg bg-amber-600 disabled:opacity-40 text-white">
          {busy ? `${label}…` : `Start ${label}`}
        </button>
        <button disabled={!connected || busy} onClick={() => send("vision_stop")}
          title={`Pausar ${label} sin cerrar el proceso ni afectar otros detectores`}
          className="text-xs font-bold px-4 py-2 rounded-lg bg-red-700 disabled:opacity-40 text-white">
          Stop {label}
        </button>
      </div>
      <p role="status" className="text-xs text-gray-400 whitespace-pre-wrap max-h-24 overflow-auto">{status}</p>
    </div>
  );
}
