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
    // Une coupure réseau peut laisser une ancienne socket ouverte bien après
    // le retour du même appareil authentifié. Toujours établir un nouveau TLS.
    for (const old of this.ctx.getWebSockets(role)) {
      if (old.readyState === 1) old.close(1000, "Reconnected");
    }
    let peer;
    for (const candidate of this.ctx.getWebSockets(other)) {
      if (candidate.readyState !== 1) continue;
      if (candidate.deserializeAttachment()?.pair) candidate.close(1000, "Reset");
      else peer = candidate;
    }
    const [client, socket] = Object.values(new WebSocketPair());
    this.ctx.acceptWebSocket(socket, [role]);
    if (peer) {
      const pair = crypto.randomUUID();
      socket.serializeAttachment({pair});
      peer.serializeAttachment({pair});
      socket.send("ready");
      peer.send("ready");
    }
    return new Response(null, {status: 101, webSocket: client});
  }

  // Les événements d’une liaison remplacée peuvent arriver en retard, même
  // après hibernation. Ne transmettre ni trames ni fermeture à la suivante.
  peer(ws) {
    const pair = ws.deserializeAttachment()?.pair;
    if (!pair) return;
    return this.ctx.getWebSockets().find(p =>
      p !== ws && p.readyState === 1 && p.deserializeAttachment()?.pair === pair);
  }

  webSocketMessage(ws, message) {
    if (ws.readyState !== 1) return;
    if (typeof message === "string" || message.byteLength > 65536) {
      ws.close(1008, "Protocol");
      return;
    }
    const peer = this.peer(ws);
    if (peer) peer.send(message);
    else ws.close(1000, "Offline");
  }

  webSocketClose(ws) {
    this.peer(ws)?.close(1000, "Disconnected");
  }
  webSocketError(ws) { this.webSocketClose(ws); }
}
