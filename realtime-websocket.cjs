const http = require("node:http");
const { WebSocket, WebSocketServer } = require("ws");
const { HttpsProxyAgent } = require("https-proxy-agent");
const { SocksProxyAgent } = require("socks-proxy-agent");

const REALTIME_PATHS = new Set(["/v1/realtime", "/api/v1/realtime", "/v1/v1/realtime"]);
const MAX_PAYLOAD_BYTES = 4 * 1024 * 1024;
const MAX_BUFFERED_BYTES = 2 * MAX_PAYLOAD_BYTES;
const HANDSHAKE_TIMEOUT_MS = 15_000;

function rejectUpgrade(socket, status, message) {
  if (socket.destroyed) return;
  const body = JSON.stringify({ error: { message } });
  socket.end(
    `HTTP/1.1 ${status} ${http.STATUS_CODES[status]}\r\nConnection: close\r\n` +
    `Content-Type: application/json\r\nContent-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`
  );
}

function authorize(request, internalToken, apiKey, model, signal) {
  const { localAddress, localPort } = request.socket;
  const search = new URLSearchParams({ model });
  return new Promise((resolve, reject) => {
    const check = http.request({
      hostname: localAddress,
      port: localPort,
      method: "POST",
      path: `/api/v1/realtime/socket?${search}`,
      headers: { authorization: `Bearer ${apiKey}`, "x-9r-realtime-token": internalToken },
      agent: false,
      signal,
    }, (response) => {
      const chunks = [];
      response.on("data", (chunk) => chunks.push(chunk));
      response.on("error", reject);
      response.on("end", () => {
        try {
          resolve({ status: response.statusCode, data: JSON.parse(Buffer.concat(chunks).toString()) });
        } catch {
          reject(new Error("Invalid Realtime authorization response"));
        }
      });
    });
    check.on("error", reject);
    check.end();
  });
}

function connectPeers(client, upstream) {
  function relay(from, to) {
    from.on("message", (data, binary) => {
      if (to.readyState !== WebSocket.OPEN) return;
      if (to.bufferedAmount + data.length > MAX_BUFFERED_BYTES) {
        from.close(1013, "Realtime receiver is too slow");
        to.close(1013, "Realtime receiver is too slow");
        return;
      }
      to.send(data, { binary }, (error) => {
        if (error) from.terminate();
      });
    });
    from.once("close", (code, reason) => {
      if (to.readyState === WebSocket.CONNECTING) {
        to.terminate();
      } else if (to.readyState === WebSocket.OPEN) {
        to.resume();
        if (code === 1006) to.close(1011, "Realtime peer disconnected");
        else if (code === 1005) to.close();
        else to.close(code, reason);
      }
    });
  }

  client.pause();
  relay(client, upstream);
  relay(upstream, client);
  client.on("error", () => upstream.terminate());
  upstream.once("open", () => client.resume());
  upstream.on("error", () => {
    if (client.readyState === WebSocket.OPEN) {
      client.resume();
      client.close(1011, "OpenAI Realtime connection failed");
    }
  });
}

function connectOpenAI(request, credentials, upstreamUrl) {
  const { model, upstreamKey, proxyUrl } = credentials;
  const url = new URL(upstreamUrl);
  url.searchParams.set("model", model);
  const headers = { Authorization: `Bearer ${upstreamKey}` };
  if (request.headers["openai-safety-identifier"]) {
    headers["OpenAI-Safety-Identifier"] = request.headers["openai-safety-identifier"];
  }
  let agent;
  if (proxyUrl) {
    agent = new URL(proxyUrl).protocol.startsWith("socks")
      ? new SocksProxyAgent(proxyUrl)
      : new HttpsProxyAgent(proxyUrl);
  }
  return new WebSocket(url, {
    headers,
    agent,
    handshakeTimeout: HANDSHAKE_TIMEOUT_MS,
    maxPayload: MAX_PAYLOAD_BYTES,
    perMessageDeflate: false,
  });
}

function createRealtimeUpgradeHandler(internalToken, upstreamUrl = "wss://api.openai.com/v1/realtime") {
  const sockets = new WebSocketServer({
    noServer: true,
    clientTracking: false,
    maxPayload: MAX_PAYLOAD_BYTES,
    handleProtocols: (protocols) => protocols.has("realtime") ? "realtime" : false,
  });

  return function handleRealtimeUpgrade(request, socket, head) {
    const path = request.url?.split("?", 1)[0];
    if (!REALTIME_PATHS.has(path) || request.headers.upgrade?.toLowerCase() !== "websocket") return false;

    const model = new URL(request.url, "http://localhost").searchParams.get("model");
    const protocols = (request.headers["sec-websocket-protocol"] || "").split(",").map((value) => value.trim());
    const keyProtocol = "openai-insecure-api-key.";
    const protocolKey = protocols.find((value) => value.startsWith(keyProtocol))?.slice(keyProtocol.length);
    const apiKey = request.headers.authorization?.match(/^Bearer (\S+)$/)?.[1] ||
      request.headers["x-api-key"] || protocolKey;

    socket.once("error", () => socket.destroy());
    if (!apiKey) {
      rejectUpgrade(socket, 401, "A valid 9Router API key is required");
      return true;
    }
    if (!model || model.length > 128) {
      rejectUpgrade(socket, 400, "Specify an OpenAI Realtime model");
      return true;
    }
    if (protocols[0] && !protocols.includes("realtime")) {
      rejectUpgrade(socket, 400, "Unsupported WebSocket subprotocol");
      return true;
    }

    const disconnected = new AbortController();
    const onClose = () => disconnected.abort();
    socket.once("close", onClose);
    const signal = AbortSignal.any([disconnected.signal, AbortSignal.timeout(HANDSHAKE_TIMEOUT_MS)]);
    authorize(request, internalToken, apiKey, model, signal).then(({ status, data }) => {
      if (socket.destroyed) return;
      if (status !== 200 || !data.upstreamKey) {
        rejectUpgrade(socket, [400, 401, 403, 429, 503].includes(status) ? status : 502,
          data.error?.message || "Realtime authorization failed");
        return;
      }
      sockets.handleUpgrade(request, socket, head, (client) => {
        try {
          connectPeers(client, connectOpenAI(request, data, upstreamUrl));
        } catch {
          client.on("error", () => client.terminate());
          client.close(1011, "OpenAI Realtime connection failed");
        }
      });
    }).catch(() => {
      rejectUpgrade(socket, 502, "Realtime authorization failed");
    }).finally(() => {
      socket.off("close", onClose);
    });
    return true;
  };
}

module.exports = { createRealtimeUpgradeHandler };
