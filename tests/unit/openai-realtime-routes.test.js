import { beforeEach, describe, expect, it, vi } from "vitest";
import { POST as createCall } from "../../src/app/api/v1/realtime/calls/route.js";
import { POST as authorizeSocket } from "../../src/app/api/v1/realtime/socket/route.js";

const { validateApiKey, getKeyAccessContext, enforceKeyAccessResolved, getProviderCredentials, proxyAwareFetch, resolveOutboundProxyUrl } = vi.hoisted(() => ({
  validateApiKey: vi.fn(),
  getKeyAccessContext: vi.fn(),
  enforceKeyAccessResolved: vi.fn(),
  getProviderCredentials: vi.fn(),
  proxyAwareFetch: vi.fn(),
  resolveOutboundProxyUrl: vi.fn(),
}));

vi.mock("@/lib/db/repos/apiKeysRepo.js", () => ({ validateApiKey }));
vi.mock("@/sse/services/keyAccess.js", () => ({ getKeyAccessContext, enforceKeyAccessResolved }));
vi.mock("@/sse/services/auth.js", () => ({ getProviderCredentials }));
vi.mock("open-sse/utils/proxyFetch.js", () => ({ proxyAwareFetch, resolveOutboundProxyUrl }));

beforeEach(() => {
  vi.resetAllMocks();
  validateApiKey.mockImplementation(async (key) => key === "router-key");
  getKeyAccessContext.mockResolvedValue(null);
  enforceKeyAccessResolved.mockResolvedValue(null);
  getProviderCredentials.mockResolvedValue({ apiKey: "fake-upstream-key", providerSpecificData: {} });
});

function offer(model = "openai/gpt-realtime-2.1", key = "router-key") {
  const form = new FormData();
  form.set("sdp", "v=0\r\n");
  form.set("session", JSON.stringify({ type: "realtime", model, instructions: "Say hello" }));
  return new Request("http://gateway/v1/realtime/calls", {
    method: "POST",
    headers: { Authorization: `Bearer ${key}`, "OpenAI-Safety-Identifier": "test-user" },
    body: form,
  });
}

describe("OpenAI Realtime WebRTC", () => {
  it("uses the provider key, sends the authorized model and returns the SDP answer", async () => {
    proxyAwareFetch.mockResolvedValue(new Response("v=0\r\n", {
      status: 201,
      headers: { "content-type": "application/sdp", location: "/v1/realtime/calls/rtc_test" },
    }));

    const response = await createCall(offer());
    const [url, options] = proxyAwareFetch.mock.calls[0];
    expect(url).toBe("https://api.openai.com/v1/realtime/calls");
    expect(options.headers.Authorization).toBe("Bearer fake-upstream-key");
    expect(options.headers["OpenAI-Safety-Identifier"]).toBe("test-user");
    expect(options.body.get("sdp")).toBe("v=0\r\n");
    expect(JSON.parse(options.body.get("session"))).toEqual({
      type: "realtime", model: "gpt-realtime-2.1", instructions: "Say hello",
    });
    expect(getProviderCredentials).toHaveBeenCalledWith("openai", null, "gpt-realtime-2.1");
    expect(response.status).toBe(201);
    expect(response.headers.get("location")).toBe("/v1/realtime/calls/rtc_test");
    expect(await response.text()).toBe("v=0\r\n");
  });

  it("rejects an invalid key, disallowed model, and unrelated provider before routing", async () => {
    expect((await createCall(offer("gpt-realtime-2.1", "invalid-key"))).status).toBe(401);
    expect((await createCall(offer("gemini/gpt-realtime-2.1"))).status).toBe(400);

    getKeyAccessContext.mockResolvedValue({ keyId: "restricted" });
    enforceKeyAccessResolved.mockResolvedValue(new Response(null, { status: 403 }));
    expect((await createCall(offer())).status).toBe(403);
    expect(enforceKeyAccessResolved).toHaveBeenCalledWith({ keyId: "restricted" },
      "openai/gpt-realtime-2.1", "openai", "gpt-realtime-2.1");
    expect(getProviderCredentials).not.toHaveBeenCalled();
    expect(proxyAwareFetch).not.toHaveBeenCalled();
  });
});

it("refuses direct access to socket credentials and respects outbound proxy requirements", async () => {
  vi.stubEnv("NINEROUTER_REALTIME_TOKEN", "internal-token");
  try {
    const request = (token) => new Request("http://gateway/api/v1/realtime/socket?model=gpt-realtime-2.1", {
      method: "POST",
      headers: { Authorization: "Bearer router-key", "x-9r-realtime-token": token },
    });
    expect((await authorizeSocket(request("wrong-token"))).status).toBe(404);
    expect(getProviderCredentials).not.toHaveBeenCalled();

    getProviderCredentials.mockResolvedValue({
      apiKey: "fake-upstream-key", providerSpecificData: { strictProxy: true, connectionProxyEnabled: true },
    });
    expect((await authorizeSocket(request("internal-token"))).status).toBe(503);

    resolveOutboundProxyUrl.mockReturnValue("http://proxy.test:8080");
    const socket = await authorizeSocket(request("internal-token"));
    expect(socket.headers.get("cache-control")).toBe("no-store");
    expect(await socket.json()).toEqual({
      model: "gpt-realtime-2.1", upstreamKey: "fake-upstream-key", proxyUrl: "http://proxy.test:8080",
    });
  } finally {
    vi.unstubAllEnvs();
  }
});
