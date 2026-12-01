import { authorizeRealtime, OPENAI_REALTIME_URL } from "@/sse/services/realtime.js";
import { errorResponse } from "open-sse/utils/error.js";
import { proxyAwareFetch, resolveOutboundProxyUrl } from "open-sse/utils/proxyFetch.js";

const MAX_OFFER_BYTES = 256 * 1024;
const UPSTREAM_TIMEOUT_MS = 30_000;

export async function POST(request) {
  const contentType = request.headers.get("content-type") || "";
  if (!/^multipart\/form-data\s*;/i.test(contentType)) {
    return errorResponse(415, "Send multipart/form-data with sdp and session fields");
  }
  if (Number(request.headers.get("content-length")) > MAX_OFFER_BYTES) {
    return errorResponse(413, "Realtime call offer is too large");
  }

  let sdp;
  let session;
  try {
    const reader = request.body.getReader();
    const chunks = [];
    let size = 0;
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      size += part.value.byteLength;
      if (size > MAX_OFFER_BYTES) {
        await reader.cancel();
        return errorResponse(413, "Realtime call offer is too large");
      }
      chunks.push(part.value);
    }

    const form = await new Response(Buffer.concat(chunks, size), {
      headers: { "Content-Type": contentType },
    }).formData();
    sdp = form.get("sdp");
    const sessionField = form.get("session");
    session = JSON.parse(typeof sessionField === "string" ? sessionField : await sessionField.text());
  } catch {
    return errorResponse(400, "Invalid Realtime call offer");
  }
  if (typeof sdp !== "string" || !sdp.trim() || session?.type !== "realtime") {
    return errorResponse(400, "Provide a nonempty sdp and a session of type realtime");
  }

  const { model, upstreamKey, proxy, error } = await authorizeRealtime(request, session.model);
  if (error) return error;

  const body = new FormData();
  body.set("sdp", sdp);
  body.set("session", JSON.stringify({ ...session, model }));
  const headers = { Authorization: `Bearer ${upstreamKey}`, Accept: "application/sdp" };
  const safetyId = request.headers.get("openai-safety-identifier");
  if (safetyId) headers["OpenAI-Safety-Identifier"] = safetyId;

  try {
    const callsUrl = `${OPENAI_REALTIME_URL}/calls`;
    const hasProxy = Boolean(resolveOutboundProxyUrl(callsUrl, proxy));
    const upstream = await proxyAwareFetch(callsUrl, {
      method: "POST",
      headers,
      body,
      redirect: "error",
      strictTls: true,
      forceFreshSocket: true,
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(UPSTREAM_TIMEOUT_MS)]),
    }, { ...proxy, strictProxy: proxy?.strictProxy || hasProxy });
    const responseHeaders = { "Cache-Control": "no-store" };
    for (const header of ["content-type", "location", "retry-after", "x-request-id"]) {
      const value = upstream.headers.get(header);
      if (value) responseHeaders[header] = value;
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return errorResponse(502, "Could not reach OpenAI Realtime");
  }
}
