import { privateTools } from "./openradar.js";
// Owner-only OAuth module. Public demo tools remain separate.
const ORIGIN = "https://your-worker.example.invalid";
export const PRIVATE_PATH = "/private/mcp";
const RESOURCE = ORIGIN + PRIVATE_PATH;
const CALLBACK = ORIGIN + "/github/callback";
const OWNER_ID = "REPLACE_WITH_NUMERIC_GITHUB_USER_ID";
const CHATGPT_CLIENT = "https://chatgpt.com/oauth/client.json";
const CHATGPT_REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect";
const SCOPES = ["hub:access", "offline_access"];
const escape = value => String(value).replace(/[&<>"']/g,c=>"&#"+c.charCodeAt(0)+";");
const text = (value,status=400) => new Response(value,{status,headers:{"Cache-Control":"no-store","Content-Type":"text/plain; charset=utf-8","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"}});
const trusted = req => req.clientId === CHATGPT_CLIENT && req.redirectUri === CHATGPT_REDIRECT;
const ready = env => Boolean(env.OAUTH_KV && env.GITHUB_CLIENT_ID && env.GITHUB_CLIENT_SECRET);
const s256 = async value => btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value))))).replace(/=/g,"").replace(/\+/g,"-").replace(/\//g,"_");

async function consentHandler(req,env,authorizationErrorRedirect) {
  const url = new URL(req.url);
  const oauth = env.OAUTH_PROVIDER;
  if (!ready(env)) return text("Private MCP is not configured.",503);
  let stage = "request";
  try {
    if(url.pathname === "/authorize" && req.method === "GET") {
      stage = "parse_authorization";
      const parsed = await oauth.parseAuthRequest(req);
      if(!trusted(parsed)) return text("This hub only accepts the official ChatGPT client.",403);
      const details = await oauth.describeConsent(parsed);
      const consent = await oauth.beginConsent(parsed);
      consent.headers.set("Content-Type","text/html; charset=utf-8");
      consent.headers.set("Referrer-Policy","no-referrer");
      consent.headers.set("X-Content-Type-Options","nosniff");
      return new Response(`<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MCP Hub</title><body><main><h1>Подключение MCP Hub</h1><p>Клиент: ${escape(details.clientName)} (${escape(details.clientDomain || "chatgpt.com")})</p><p>Адрес возврата: ${escape(details.redirectHost)}</p><p>Разрешения: доступ к персональному Hub и обновление токенов. Следующий шаг — вход в GitHub. Разрешён только аккаунт владельца.</p><form method="post" action="/authorize"><input type="hidden" name="handle" value="${escape(consent.handle)}"><button name="decision" value="approve">Разрешить</button> <button name="decision" value="deny">Отказать</button></form></main></body></html>`,{headers:consent.headers});
    }
    if(url.pathname === "/authorize" && req.method === "POST") {
      const form = await req.formData();
      const handle = form.get("handle");
      if(typeof handle !== "string" || !handle) return text("Invalid consent.");
      if(form.get("decision") !== "approve") {
        const denied = await oauth.denyConsent(req,handle);
        return new Response(null,{status:302,headers:denied.headers});
      }
      stage = "approve_consent";
      const approved = await oauth.approveConsent(req,handle,{scope:SCOPES});
      if(!trusted(approved.request)) return text("Untrusted client.",403);
      const verifier = crypto.randomUUID()+crypto.randomUUID();
      stage = "begin_upstream";
      const upstream = await oauth.beginUpstream(approved.request,{data:{verifier},headers:approved.headers});
      const target = new URL("https://github.com/login/oauth/authorize");
      target.search = new URLSearchParams({client_id:env.GITHUB_CLIENT_ID,redirect_uri:CALLBACK,state:upstream.state,code_challenge:await s256(verifier),code_challenge_method:"S256",scope:"",allow_signup:"false"}).toString();
      upstream.headers.set("Location",target.toString());
      upstream.headers.set("Referrer-Policy","no-referrer");
      return new Response(null,{status:302,headers:upstream.headers});
    }
    if(url.pathname === "/github/callback" && req.method === "GET") {
      stage = "restore_upstream_state";
      const {request:original,data,headers} = await oauth.finishUpstream(req);
      if(!trusted(original)) return text("Untrusted client.",403);
      const reject = () => {
        headers.set("Location",authorizationErrorRedirect(original,"access_denied"));
        return new Response(null,{status:302,headers});
      };
      const code=url.searchParams.get("code");
      if(url.searchParams.has("error") || !code || !data?.verifier) return reject();
      stage = "github_token_exchange";
      const exchanged = await fetch("https://github.com/login/oauth/access_token",{
        method:"POST",headers:{"Accept":"application/json","Content-Type":"application/x-www-form-urlencoded"},redirect:"manual",
        body:new URLSearchParams({client_id:env.GITHUB_CLIENT_ID,client_secret:env.GITHUB_CLIENT_SECRET,code,redirect_uri:CALLBACK,code_verifier:data.verifier}).toString()
      });
      if(!exchanged.ok) return text("Authorization failed. Diagnostic v3: github_token_http_"+exchanged.status+". Restart the connection.",502);
      stage = "github_token_parse";
      const token=await exchanged.json();
      if(typeof token.access_token!=="string" || token.error) {
        const known=["incorrect_client_credentials","redirect_uri_mismatch","bad_verification_code","unverified_user_email","incorrect_code_verifier","unsupported_grant_type","invalid_grant"];
        const reason=known.includes(token.error)?token.error:"invalid_token_response";
        return text("Authorization failed. Diagnostic v3: github_token / "+reason+". Restart the connection.",400);
      }
      stage = "github_identity";
      const userResponse=await fetch("https://api.github.com/user",{headers:{"Authorization":"Bearer "+token.access_token,"Accept":"application/vnd.github+json","User-Agent":"MCP-Hub-Identity/1.0"},redirect:"manual"});
      if(!userResponse.ok) return text("Authorization failed. Diagnostic v3: github_identity_http_"+userResponse.status+". Restart the connection.",502);
      const user=await userResponse.json();
      if(String(user.id)!==OWNER_ID) return reject();
      // Never retain or forward the upstream GitHub access token.
      stage = "issue_mcp_grant";
      const completed=await oauth.completeAuthorization({request:original,userId:OWNER_ID,metadata:{},scope:SCOPES,props:{ownerId:OWNER_ID}});
      stage = "redirect_to_chatgpt";
      headers.set("Location",completed.redirectTo);
      headers.set("Referrer-Policy","no-referrer");
      return new Response(null,{status:302,headers});
    }
    return text("Not found",404);
  } catch (err) {
    // Fixed diagnostic categories only; never expose exception messages or request data.
    const allowedCodes = ["invalid_request","invalid_client","invalid_scope","invalid_grant","access_denied","server_error","temporarily_unavailable","unauthorized_client","unsupported_response_type"];
    const code = allowedCodes.includes(err?.code) ? err.code : "unclassified";
    const kind = ["AuthorizationError","TypeError","CimdFetchError","Error","OperationError","DataError"].includes(err?.name) ? err.name : "Other";
    return text("Authorization failed. Diagnostic v3: "+stage+" / "+kind+" / "+code+". Restart the connection.",400);
  }
}

export function buildPrivateProvider(OAuthProvider,authorizationErrorRedirect,publicWorker) {
  return new OAuthProvider({
    apiRoute:PRIVATE_PATH,
    apiHandler:{async fetch(req,env,ctx){
      if(!ready(env)) return text("Private MCP is not configured.",503);
      if(ctx.props?.ownerId!==OWNER_ID || ctx.auth?.userId!==OWNER_ID || !ctx.auth?.scope?.includes("hub:access")) return text("Forbidden",403);
      if(new URL(req.url).pathname!==PRIVATE_PATH) return text("Not found",404);
      // OpenRadar and security diagnostics run only after OAuth owner checks.
      const url=new URL(req.url);url.pathname="/mcp";
      const headers=new Headers(req.headers);
      headers.delete("Authorization");
      return privateTools(new Request(url.toString(),{method:req.method,headers,body:req.body}),env,ctx,publicWorker);
    }},
    defaultHandler:{fetch(req,env){
      return consentHandler(req,env,authorizationErrorRedirect);
    }},
    authorizeEndpoint:"/authorize",
    tokenEndpoint:"/oauth/token",
    scopesSupported:SCOPES,
    requiredScopes:["hub:access"],
    resourceMetadata:{resource:RESOURCE,authorization_servers:[ORIGIN]},
    clientIdMetadataDocumentEnabled:true,
    clientIdMetadataDocumentFallback:false,
  });
}

export function routeRequest(req,env,ctx,provider,publicWorker) {
  const url=new URL(req.url);
  if(url.pathname==="/" || url.pathname==="/mcp") return publicWorker.fetch(req,env,ctx);
  if(url.origin!==ORIGIN) return text("Unknown host.",403);
  if(!ready(env)) {
    if(url.pathname==="/.well-known/oauth-authorization-server" && req.method==="GET") {
      const missing=["OAUTH_KV","GITHUB_CLIENT_ID","GITHUB_CLIENT_SECRET"].filter(key=>!env[key]);
      return Response.json({status:"not_configured",missing},{status:503,headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}});
    }
    return text("Private MCP is not configured.",503);
  }
  return provider.fetch(req,env,ctx);
}
