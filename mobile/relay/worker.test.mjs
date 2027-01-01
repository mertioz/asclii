// Test local du Worker, sans compte ni liaison réseau. node --test mobile/relay/worker.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

class Socket {
  readyState = 1;
  received = [];
  close() { this.readyState = 2; }
  send(data) { assert.equal(this.readyState, 1); this.received.push(data); }
  serializeAttachment(data) { this.meta = data; }
  deserializeAttachment() { return this.meta; }
}

const src = readFileSync(new URL("./worker.mjs", import.meta.url), "utf8");
const {Link, worker} = vm.runInNewContext(src.replace(/^import .*$/m, "")
  .replace("export default", "const worker =").replace("export class", "class") + "\n({Link, worker})", {
    URL, TextEncoder, crypto, DurableObject: class {},
    WebSocketPair: class { client = {}; server = new Socket(); },
    Response: class { constructor(body, opts) { this.status = opts.status; } }
  });

function setup() {
  const sockets = [];
  const link = new Link();
  link.ctx = {
    acceptWebSocket(ws, [role]) { ws.role = role; sockets.push(ws); },
    getWebSockets(role) { return sockets.filter(s => !role || role === s.role); }
  };
  return { link, open(role) {
    assert.equal(link.fetch({url: "https://test/" + role}).status, 101);
    return sockets.at(-1);
  }};
}

for (const [first, second] of [["desktop", "phone"], ["phone", "desktop"]]) {
  test("reconnexion " + first + " avant et après appairage", () => {
    const {link, open} = setup();
    const stale = open(first);
    const a = open(first);
    const b = open(second);
    assert.equal(stale.readyState, 2);
    link.webSocketClose(stale);
    assert.deepEqual(b.received, ["ready"]);
    const c = open(first);
    const d = open(second);
    assert.equal(b.readyState, 2);
    link.webSocketError(a);
    link.webSocketClose(b);
    link.webSocketMessage(b, new Uint8Array(4));
    assert.deepEqual(c.received, ["ready"]);
    const bytes = new Uint8Array([1, 2, 3]);
    link.webSocketMessage(c, bytes);
    assert.deepEqual(d.received, ["ready", bytes]);
    link.webSocketClose(c);
    assert.equal(d.readyState, 2);
  });
}

test("une demande sans jeton ne peut pas déconnecter le PC", async () => {
  const {link, open} = setup();
  const pc = open("desktop");
  const res = await worker.fetch(new Request("https://test/desktop"), {LINK: {getByName: () => link}});
  assert.equal(res.status, 404);
  assert.equal(pc.readyState, 1);
});
