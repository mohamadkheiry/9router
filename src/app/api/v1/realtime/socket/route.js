import { timingSafeEqual } from "node:crypto";
import { authorizeRealtime, OPENAI_REALTIME_URL } from "@/sse/services/realtime.js";
import { resolveOutboundProxyUrl } from "open-sse/utils/proxyFetch.js";
import { errorResponse } from "open-sse/utils/error.js";

// Only the upgrade handler can obtain the provider key for the socket handshake.
export async function POST(request) {
  const expected = process.env.NINEROUTER_REALTIME_TOKEN;
  const supplied = request.headers.get("x-9r-realtime-token");
  if (!expected || !supplied || Buffer.byteLength(supplied) !== Buffer.byteLength(expected) ||
      !timingSafeEqual(Buffer.from(expected), Buffer.from(supplied))) {
    return errorResponse(404, "Not found");
  }

  const { model, upstreamKey, proxy, error } = await authorizeRealtime(request, new URL(request.url).searchParams.get("model"));
  if (error) return error;
  if (proxy?.vercelRelayUrl) {
    return errorResponse(503, "The selected OpenAI connection uses an HTTP relay without WebSocket support");
  }

  const proxyUrl = resolveOutboundProxyUrl(OPENAI_REALTIME_URL, proxy);
  if (!proxyUrl && proxy?.strictProxy &&
      (proxy.proxyPoolId || proxy.connectionProxyEnabled || proxy.connectionProxyUrl)) {
    return errorResponse(503, "The required outbound proxy is unavailable");
  }

  return Response.json({ model, upstreamKey, proxyUrl }, { headers: { "Cache-Control": "no-store" } });
}
