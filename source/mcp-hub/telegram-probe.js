// Fixed, unauthenticated MTProto RPC diagnostic. Never exports auth keys or session data.
export const telegramRpcTool = {
  name:"telegram_mtproto_check",
  description:"Test a real encrypted MTProto help.getConfig call from Cloudflare using an ephemeral client. No Telegram account login, messages or stored session.",
  inputSchema:{type:"object",properties:{},additionalProperties:false},
  annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:true}
};
export async function telegramRpcCheck(env){
  const apiId=Number(env.TELEGRAM_API_ID),apiHash=String(env.TELEGRAM_API_HASH??"").trim();
  if(!Number.isSafeInteger(apiId)||apiId<1||apiId>2147483647||! /^[0-9a-f]{32}$/i.test(apiHash))
    return {ok:false,stage:"configuration",authenticated:false};
  let client,timer,stage="load_modules";
  const trace={version:4,attempts:0,opened:0,closed:0,errors:0,frames_in:0,bytes_in:0,frames_out:0,bytes_out:0,non_binary:0,states:[],client_errors:[],transport_connected:0};
  const snapshot=()=>({...trace,states:[...trace.states],client_errors:[...trace.client_errors]});
    const safeError=e=>{
      // Only a narrow set of standard JS TypeError templates. No arbitrary error text.
      const m=String(e?.message??"");
      const prop=/^Cannot (?:read|set) properties of (undefined|null) \((?:reading|setting) '([A-Za-z_$][\w$]{0,60})'\)$/.exec(m);
      const fn=/^([A-Za-z_$][\w$.]{0,100}) is not a function$/.exec(m);
      const ctor=/^([A-Za-z_$][\w$.]{0,100}) is not a constructor$/.exec(m);
      const first=prop?{reason:"null_property",target:prop[1],property:prop[2]}:fn?{reason:"not_function",symbol:fn[1]}:ctor?{reason:"not_constructor",symbol:ctor[1]}:{reason:"unclassified"};
      const frames=String(e?.stack??"").split("\n").slice(1,7).map(line=>{
        const match=/^\s*at\s+([A-Za-z_$][\w$.<>]{0,100})\s+\((?:[^)]*?):(\d{1,8}):(\d{1,6})\)/.exec(line);
        return match?{fn:match[1],line:Number(match[2]),column:Number(match[3])}:null;
      }).filter(Boolean);
      return {...first,frames};
    };

  try{
    // Lazy imports isolate this experimental client from the existing Hub tools.
    const {BaseTelegramClient,MemoryStorage,WebCryptoProvider,WebSocketTransport,WebPlatform}=await import("@mtcute/web");
    const {default:wasmModule}=await import("@mtcute/wasm/mtcute.wasm");
    stage="crypto";
    // Initialize WASM through the provider itself, so the exact module instance
    // used for AES and hashing is initialized. Wrangler supplies a compiled module.
    if(!(wasmModule instanceof WebAssembly.Module))throw new Error("Expected compiled WASM module");
    class WorkerPlatform extends WebPlatform {
      getDeviceModel(){return "Cloudflare Worker"}
      isOnline(){return true}
      onNetworkChanged(){return ()=>{}}
      beforeExit(){return ()=>{}}
      getDefaultLogLevel(){return 0}
      log(){}
    }
    stage="client";
    const kind=e=>["TypeError","RangeError","Error","RpcError","AbortError","MtSecurityError","MtUnsupportedError","MtTransportError","MtTimeoutError"].includes(e?.name)?e.name:"other";
    function InstrumentedSocket(url,protocols){
      trace.attempts++;
      const target=new URL(url);
      if(target.protocol!=="wss:"||!["pluto","venus","aurora","vesta","flora"].some(dc=>target.hostname===dc+".web.telegram.org")||target.pathname!=="/apiws"||target.search||target.port||target.username||target.password)throw new Error("Unexpected Telegram endpoint");
      const ws=new WebSocket(url,protocols);
      ws.binaryType="arraybuffer";
      ws.addEventListener("open",()=>{trace.opened++;trace.binary_protocol=ws.protocol==="binary"});
      ws.addEventListener("error",()=>{trace.errors++});
      ws.addEventListener("close",e=>{trace.closed++;trace.close_code=e.code});
      ws.addEventListener("message",e=>{trace.frames_in++;if(e.data instanceof ArrayBuffer)trace.bytes_in+=e.data.byteLength;else if(ArrayBuffer.isView(e.data))trace.bytes_in+=e.data.byteLength;else trace.non_binary++});
      try{const send=ws.send.bind(ws);ws.send=data=>{trace.frames_out++;trace.bytes_out+=data?.byteLength??0;return send(data)}}catch{trace.send_counter_unavailable=true}
      return ws;
    }
    for(const name of ["CONNECTING","OPEN","CLOSING","CLOSED"])Object.defineProperty(InstrumentedSocket,name,{value:WebSocket[name]});
    class ProbeTransport extends WebSocketTransport {
      async connect(dc,signal){trace.dc=dc.id;try{const conn=await super.connect(dc,signal);trace.transport_connected++;return conn}catch(e){trace.transport_error=kind(e);throw e}}
    }
    const cryptoProvider=new WebCryptoProvider({wasmInput:wasmModule});
    const transport=new ProbeTransport({ws:InstrumentedSocket});
    client=new BaseTelegramClient({
      apiId,apiHash,crypto:cryptoProvider,platform:new WorkerPlatform(),
      storage:new MemoryStorage(),transport,
      updates:false,disableUpdates:true
    });
    client.onConnectionState.add(state=>{if(trace.states.length<16)trace.states.push(["connecting","connected","offline","updating"].includes(state)?state:"other")});
    let rejectClientError;
    const firstError=new Promise((_,reject)=>{rejectClientError=reject});
    client.onError.add(e=>{if(trace.client_errors.length<16)trace.client_errors.push(kind(e));if(!trace.first_error)trace.first_error=safeError(e);rejectClientError(e)});
    const config=await Promise.race([
      (async()=>{stage="prepare";await client.prepare();
        stage="codec_selftest";
        const codec=transport.packetCodec({id:2,testMode:false});
        try{codec.setup?.(cryptoProvider,client.log);const tag=await codec.tag();trace.codec_tag_bytes=tag?.byteLength??0;if(trace.codec_tag_bytes!==64)throw new Error("unexpected codec tag length")}finally{codec.reset()}
        stage="connect";await client.connect();stage="rpc";return client.call({_: "help.getConfig"})})(),
      firstError,
      new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error("probe_timeout")),18000)})
    ]);
    if(config?._!=="config"||!Number.isInteger(config.thisDc))
      return {ok:false,stage:"unexpected_response",authenticated:false,trace:snapshot()};
    return {ok:true,method:"help.getConfig",dc:config.thisDc,dc_count:Array.isArray(config.dcOptions)?config.dcOptions.length:null,authenticated:false,trace:snapshot()};
  }catch(e){
    // Diagnostic categories only: no exception strings, account details, keys or transport URLs.
    const category=e?.message==="probe_timeout"?"timeout":e?.name==="TypeError"?"type_error":e?.name==="RangeError"?"range_error":e?.name==="RpcError"?"rpc_error":e?.name==="CompileError"?"wasm_compile_error":e?.name==="LinkError"?"wasm_link_error":"client_error";
    if(!trace.first_error && typeof safeError!=="undefined")trace.first_error=safeError(e);
    return {ok:false,stage,category,authenticated:false,trace:snapshot()};
  }finally{
    if(timer!==undefined)clearTimeout(timer);
    if(client)try{await client.destroy()}catch{}
  }
}
