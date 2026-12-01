import { createServer } from "node:http";
import { once } from "node:events";
import { afterEach, expect, it } from "vitest";
import { WebSocket, WebSocketServer } from "ws";
import realtime from "../../realtime-websocket.cjs";

const servers = [];
const sockets = [];

async function listen(server) {
  servers.push(server);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return `ws://127.0.0.1:${server.address().port}`;
}

afterEach(async () => {
  for (const socket of sockets.splice(0)) socket.terminate();
  await Promise.all(servers.splice(0).map((server) => new Promise((resolve) => server.close(resolve))));
});

async function startGateway(upstream) {
  const checks = [];
  const server = createServer((request, response) => {
    checks.push({ url: request.url, token: request.headers["x-9r-realtime-token"] });
    response.setHeader("Content-Type", "application/json");
    if (request.headers.authorization === "Bearer restricted-key") {
      response.writeHead(403).end(JSON.stringify({ error: { message: "Model denied" } }));
      return;
    }
    if (request.headers.authorization !== "Bearer router-key") {
      response.writeHead(401).end(JSON.stringify({ error: { message: "Invalid router key" } }));
      return;
    }
    response.end(JSON.stringify({ model: "gpt-realtime-2.1", upstreamKey: "test-provider-key" }));
  });
  const upgrade = realtime.createRealtimeUpgradeHandler("internal-test-token", upstream);
  server.on("upgrade", (request, socket, head) => {
    if (!upgrade(request, socket, head)) {
      socket.end("HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n");
    }
  });
  return { url: await listen(server), checks };
}

it("relays text and binary messages in both directions and propagates closes", async () => {
  const upstreamRequests = [];
  const upstream = new WebSocketServer({ noServer: true });
  const provider = createServer();
  provider.on("upgrade", (request, socket, head) => {
    upstreamRequests.push(request);
    upstream.handleUpgrade(request, socket, head, (peer) => {
      sockets.push(peer);
      peer.on("message", (data, binary) => peer.send(data, { binary }));
      peer.send('{"type":"session.created"}');
    });
  });

  const gateway = await startGateway(`${await listen(provider)}/v1/realtime`);
  const client = new WebSocket(`${gateway.url}/v1/realtime?model=openai%2Fgpt-realtime-2.1`,
    ["openai-insecure-api-key.router-key", "realtime"]);
  sockets.push(client);
  const [created] = await once(client, "message");
  expect(JSON.parse(created.toString())).toEqual({ type: "session.created" });
  expect(client.protocol).toBe("realtime");
  expect(gateway.checks).toEqual([{
    url: "/api/v1/realtime/socket?model=openai%2Fgpt-realtime-2.1",
    token: "internal-test-token",
  }]);
  expect(upstreamRequests[0].url).toBe("/v1/realtime?model=gpt-realtime-2.1");
  expect(upstreamRequests[0].headers.authorization).toBe("Bearer test-provider-key");
  expect(upstreamRequests[0].headers["sec-websocket-protocol"]).toBeUndefined();

  const textReply = once(client, "message");
  client.send('{"type":"response.create"}');
  const [message, binary] = await textReply;
  expect(message.toString()).toBe('{"type":"response.create"}');
  expect(binary).toBe(false);

  const binaryReply = once(client, "message");
  client.send(Buffer.from([0, 7, 255]));
  await expect(binaryReply).resolves.toEqual([Buffer.from([0, 7, 255]), true]);

  const providerClosed = once(sockets[1], "close");
  client.close(1000, "complete");
  await expect(providerClosed).resolves.toEqual([1000, Buffer.from("complete")]);
});

it.each([
  [null, 401, 0],
  ["invalid-key", 401, 1],
  ["restricted-key", 403, 1],
])("rejects unauthorized WebSocket upgrades before reaching OpenAI (%s)", async (key, status, checks) => {
  const gateway = await startGateway("ws://127.0.0.1:1");
  const headers = key ? { Authorization: `Bearer ${key}` } : {};
  const client = new WebSocket(`${gateway.url}/v1/realtime?model=gpt-realtime-2.1`, { headers });
  sockets.push(client);
  const [, denied] = await once(client, "unexpected-response");
  denied.resume();
  client.on("error", () => {});
  expect(denied.statusCode).toBe(status);
  expect(gateway.checks).toHaveLength(checks);
});
