import { OAuthProvider, authorizationErrorRedirect } from "@cloudflare/workers-oauth-provider";
import publicWorker from "./worker.js";
import { buildPrivateProvider, routeRequest } from "./auth.js";
const provider = buildPrivateProvider(OAuthProvider, authorizationErrorRedirect, publicWorker);
export default {
  fetch(request, env, ctx) {
    return routeRequest(request, env, ctx, provider, publicWorker);
  }
};

export { WikiDrafts } from "./wiki-drafts.js";

export { TelegramAccounts } from "./telegram-accounts.js";
