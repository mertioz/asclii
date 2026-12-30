// Deux sockets par installation. Les trames binaires sont des enregistrements TLS
// opaques. Aucun historique, secret de session ou certificat privé sur le relais.
import { DurableObject } from "cloudflare:workers";

export default {
  async fetch(request, env) {
    const role = new URL(request.url).pathname.slice(1);
    const auth = request.headers.get("Authorization") || "";
    if (!["phone", "desktop"].includes(role) || !/^Bearer [0-9a-f]{64}$/.test(auth))
      return new Response(null, {status: 404});
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(auth.slice(7)));
    const hex = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    if (hex !== (role === "phone" ? env.PHONE_HASH : env.DESKTOP_HASH))
      return new Response(null, {status: 404});
    if (request.method !== "GET" || request.headers.get("Upgrade")?.toLowerCase() !== "websocket")
      return new Response(null, {status: 426});
    return env.LINK.getByName("pair").fetch(request);
  }
};

export class Link extends DurableObject {
  fetch(request) {
    const role = new URL(request.url).pathname.slice(1);
    const other = role === "phone" ? "desktop" : "phone";
    const active = name => this.ctx.getWebSockets(name).find(ws => ws.readyState === 1);
    if (active(role)) return new Response(null, {status: 409});
    const [client, socket] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(socket, [role]);
    const peer = active(other);
    if (peer) {
      socket.send("ready");
      peer.send("ready");
    }
    return new Response(null, {status: 101, webSocket: client});
  }

  webSocketMessage(ws, message) {
    if (typeof message === "string" || message.byteLength > 65536) {
      ws.close(1008, "Protocol");
      return;
    }
    const peer = this.ctx.getWebSockets().find(p => p !== ws && p.readyState === 1);
    if (peer) peer.send(message);
    else ws.close(1000, "Offline");
  }

  webSocketClose(ws) {
    for (const peer of this.ctx.getWebSockets())
      if (peer !== ws && peer.readyState === 1) peer.close(1000, "Disconnected");
  }
  webSocketError(ws) { this.webSocketClose(ws); }
}
