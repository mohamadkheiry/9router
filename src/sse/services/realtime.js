import { getProviderCredentials } from "./auth.js";
import { enforceKeyAccessResolved, getKeyAccessContext } from "./keyAccess.js";
import { validateApiKey } from "@/lib/db/repos/apiKeysRepo.js";
import { errorResponse } from "open-sse/utils/error.js";

const REALTIME_MODEL = /^(?:gpt-realtime(?:-[a-z0-9.]+)*|gpt-4o(?:-mini)?-realtime-preview(?:-\d{4}-\d{2}-\d{2})?)$/;

export const OPENAI_REALTIME_URL = "https://api.openai.com/v1/realtime";

export async function authorizeRealtime(request, requestedModel) {
  const apiKey = request.headers.get("authorization")?.match(/^Bearer (\S+)$/)?.[1];
  if (!apiKey || !(await validateApiKey(apiKey))) {
    return { error: errorResponse(401, "A valid 9Router API key is required") };
  }

  const model = typeof requestedModel === "string" ? requestedModel.replace(/^openai\//, "") : "";
  if (model.length > 128 || !REALTIME_MODEL.test(model)) {
    return { error: errorResponse(400, "Specify an OpenAI Realtime model (for example, gpt-realtime-2.1)") };
  }

  const denial = await enforceKeyAccessResolved(await getKeyAccessContext(request), requestedModel, "openai", model);
  if (denial) return { error: denial };

  const credentials = await getProviderCredentials("openai", null, model);
  if (credentials?.allRateLimited) {
    return { error: errorResponse(503, "OpenAI provider connections are temporarily unavailable") };
  }
  if (!credentials?.apiKey) {
    return { error: errorResponse(503, "Configure an OpenAI API-key connection in 9Router") };
  }

  return { model, upstreamKey: credentials.apiKey, proxy: credentials.providerSpecificData };
}
