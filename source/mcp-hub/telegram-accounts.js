import { telegramModuleTools, validateTelegramModule, executeTelegramModule, telegramModuleHelp } from "./telegram-modules.js";
// Owner-only Telegram account slots. Secrets are never returned or accepted in MCP arguments.
const slots=Object.freeze({
  main:{id:"TELEGRAM_API_ID",hash:"TELEGRAM_API_HASH",session:"TELEGRAM_SESSION"},
  work:{id:"TELEGRAM_WORK_API_ID",hash:"TELEGRAM_WORK_API_HASH",session:"TELEGRAM_WORK_SESSION"}
});
const validSlot=slot=>typeof slot==="string"&&Object.hasOwn(slots,slot);
function config(env,slot){
  const keys=slots[slot],apiId=Number(env[keys.id]),apiHash=String(env[keys.hash]??"").trim(),session=String(env[keys.session]??"").trim();
  return {apiId,apiHash,session,configured:Number.isSafeInteger(apiId)&&apiId>0&&apiId<=2147483647&&/^[a-f0-9]{32}$/i.test(apiHash),sessionConfigured:session.length>0&&session.length<=16384};
}
const annotation={readOnlyHint:true,destructiveHint:false,openWorldHint:true};
export const telegramAccountTools=[
  {name:"telegram_accounts",description:"List configured Telegram account slots without exposing credentials. A configured session is not proof of authorization.",inputSchema:{type:"object",properties:{},additionalProperties:false},annotations:annotation},
  {name:"telegram_auth_check",description:"Verify the explicitly selected Telegram account session with users.getUsers(inputUserSelf). Returns only own identity, no messages. Never falls back to another account.",inputSchema:{type:"object",properties:{account:{type:"string",enum:["main","work"]}},required:["account"],additionalProperties:false},annotations:annotation},
  ...telegramModuleTools
];
const result=value=>({content:[{type:"text",text:JSON.stringify(value)}]});
export async function callTelegramAccount(name,args,env){
  if(!args||typeof args!=="object"||Array.isArray(args))return result({ok:false,error:"invalid_arguments"});
  if(name==="telegram_accounts"){
    if(Object.keys(args).length)return result({ok:false,error:"invalid_arguments"});
    return result({accounts:Object.keys(slots).map(account=>{const c=config(env,account);return {account,api_configured:c.configured,session_configured:c.sessionConfigured,authorization_verified:false}})});
  }
  if(!validSlot(args.account)||(name==="telegram_auth_check"?Object.keys(args).length!==1:!validateTelegramModule(name,args)))return result({ok:false,error:"invalid_arguments_or_missing_account"});
  if(args.operation==="help")return result(telegramModuleHelp(name));
  const account=args.account,c=config(env,account);
  if(!c.configured||!c.sessionConfigured)return result({account,authenticated:false,error:!c.configured?"api_not_configured":"session_not_configured"});
  try{
    const stub=env.TELEGRAM_ACCOUNTS.get(env.TELEGRAM_ACCOUNTS.idFromName("telegram-"+account));
    const response=await stub.fetch("https://telegram.internal/operation",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,args})});
    return result(await response.json());
  }catch{return result({account,authenticated:false,error:"account_service_unavailable",...(args.operation==="confirm"?{outcome:"unknown_verify_before_retry"}:{})})}
}
async function accountOperation(env,account,name,args,cache){
  const c=config(env,account);
  if(!c.configured||!c.sessionConfigured)return {account,authenticated:false,error:"not_configured"};
  let client,timer;
  try{
    const {BaseTelegramClient,MemoryStorage,WebCryptoProvider,WebSocketTransport,WebPlatform}=await import("@mtcute/web");
    const {default:wasmModule}=await import("@mtcute/wasm/mtcute.wasm");
    class WorkerPlatform extends WebPlatform {
      getDeviceModel(){return "PrivHub Cloudflare"}
      isOnline(){return true}
      onNetworkChanged(){return ()=>{}}
      beforeExit(){return ()=>{}}
      getDefaultLogLevel(){return 0}
      log(){}
    }
    function SafeSocket(url,protocols){
      const u=new URL(url);
      if(u.protocol!=="wss:"||!["pluto","venus","aurora","vesta","flora"].some(dc=>u.hostname===dc+".web.telegram.org")||u.pathname!=="/apiws"||u.search||u.port||u.username||u.password)throw new Error("unexpected_endpoint");
      const ws=new WebSocket(url,protocols);ws.binaryType="arraybuffer";return ws;
    }
    for(const n of ["CONNECTING","OPEN","CLOSING","CLOSED"])Object.defineProperty(SafeSocket,n,{value:WebSocket[n]});
    client=new BaseTelegramClient({apiId:c.apiId,apiHash:c.apiHash,storage:new MemoryStorage(),crypto:new WebCryptoProvider({wasmInput:wasmModule}),platform:new WorkerPlatform(),transport:new WebSocketTransport({ws:SafeSocket}),disableUpdates:true,updates:false});
    let rejectError;
    const failure=new Promise((_,reject)=>{rejectError=reject});
    client.onError.add(rejectError);
    return await Promise.race([
      (async()=>{await client.importSession(c.session);
        const users=await client.call({_: "users.getUsers",id:[{_: "inputUserSelf"}]},{abortSignal:AbortSignal.timeout(16000)});
        const user=users?.[0];
        if(user?._!=="user"||user.bot)return {account,authenticated:false,error:"unexpected_identity"};
        const userId=String(user.id);
        if(cache.userId!==userId){cache.peers.clear();cache.cursors.clear();cache.pending=null;cache.userId=userId;}
        await client.storage.self.storeFrom(user);
        if(name==="telegram_auth_check")return {account,authenticated:true,user_id:userId,username:typeof user.username==="string"?user.username:null};
        return {account,authenticated:true,...await executeTelegramModule(client,name,args,cache,user)};
      })(),
      failure,
      new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error("timeout")),18000)})
    ]);

  }catch(e){
    const reason=["AUTH_KEY_UNREGISTERED","SESSION_REVOKED","AUTH_KEY_DUPLICATED","SESSION_EXPIRED","USER_DEACTIVATED","SESSION_PASSWORD_NEEDED","CHANNEL_PRIVATE","CHAT_ID_INVALID","PEER_ID_INVALID","USERNAME_NOT_OCCUPIED","USERNAME_INVALID","MESSAGE_ID_INVALID","FLOOD_WAIT"].includes(e?.text)?e.text:e?.message==="timeout"||e?.name==="TimeoutError"?"timeout":"telegram_operation_failed";
    return {account,authenticated:false,error:reason,...(args.operation==="confirm"?{outcome:"unknown_verify_before_retry"}:{})};
  }finally{if(timer!==undefined)clearTimeout(timer);if(client)try{await client.destroy()}catch{}}
}
// One in-flight operation per account, no shared client/session across slots.
export class TelegramAccounts {
  constructor(state,env){this.state=state;this.env=env;this.busy=false;this.cache={userId:null,peers:new Map(),cursors:new Map(),pending:null}}
  async fetch(req){
    if(req.method!=="POST"||new URL(req.url).pathname!=="/operation")return new Response("Not found",{status:404});
    const {name,args}=await req.json();const account=args?.account;
    if(!validSlot(account)||this.state.id.toString()!==this.env.TELEGRAM_ACCOUNTS.idFromName("telegram-"+account).toString()||(name==="telegram_auth_check"?Object.keys(args).length!==1:!validateTelegramModule(name,args)))return Response.json({authenticated:false,error:"invalid_operation"},{status:400});
    if(this.busy)return Response.json({account,authenticated:false,error:"account_busy"},{status:409});
    this.busy=true;
    try{return Response.json(await accountOperation(this.env,account,name,args,this.cache))}
    finally{this.busy=false}
  }
}
