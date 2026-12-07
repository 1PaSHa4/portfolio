// Run locally in a Windows terminal. No session file, no telemetry, no remote QR service.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { Writable } from "node:stream";
import { spawnSync } from "node:child_process";
import { BaseTelegramClient, MemoryStorage, WebCryptoProvider, WebSocketTransport, WebPlatform } from "@mtcute/web";
import { signInQr } from "@mtcute/web/methods.js";
import qr from "qrcode-terminal";
const require=createRequire(import.meta.url);
const account=process.argv[2];
if(!["main","work"].includes(account)||process.platform!=="win32"||!process.stdin.isTTY||typeof WebSocket!=="function"){
  console.error("Use Node.js 22+ on Windows, in an interactive terminal: node login.mjs main (or work)");process.exit(1)
}
async function ask(label,hidden=false){
  process.stdout.write(label);
  const output=new Writable({write(chunk,enc,cb){if(!hidden)process.stdout.write(chunk);cb()}});
  const rl=createInterface({input:process.stdin,output,terminal:true});
  try{return await new Promise(resolve=>rl.question("",resolve))}
  finally{rl.close();if(hidden)process.stdout.write("\n")}
}
class LocalPlatform extends WebPlatform{
  getDeviceModel(){return "PrivHub "+account}
  isOnline(){return true}
  onNetworkChanged(){return ()=>{}}
  beforeExit(){return ()=>{}}
  getDefaultLogLevel(){return 0}
  log(){}
}
let client,authorized=false,exported=false;
try{
  const apiId=Number((await ask("API ID: ")).trim());
  const apiHash=(await ask("API Hash (hidden): ",true)).trim();
  if(!Number.isSafeInteger(apiId)||apiId<1||apiId>2147483647||! /^[a-f0-9]{32}$/i.test(apiHash))throw new Error("invalid_credentials");
  const wasmInput=new WebAssembly.Module(readFileSync(require.resolve("@mtcute/wasm/mtcute.wasm")));
  client=new BaseTelegramClient({apiId,apiHash,storage:new MemoryStorage(),crypto:new WebCryptoProvider({wasmInput}),platform:new LocalPlatform(),transport:new WebSocketTransport(),updates:false});
  const user=await signInQr(client,{
    onUrlUpdated(url,expires){console.clear();console.log("Account slot: "+account+" | Telegram > Settings > Devices > Link Desktop Device");qr.generate(url,{small:true});console.log("Expires: "+expires.toLocaleTimeString())},
    password:()=>ask("Telegram 2FA password (hidden): ",true),
    invalidPasswordCallback:()=>{console.log("Incorrect password; try again.")}
  });
  authorized=true;
  console.clear();
  console.log("Account slot: "+account+" | Telegram user: "+(user.username?"@"+user.username:"(no username)")+" | ID: "+user.id);
  if((await ask("Confirm this is the intended account. Type "+account+": ")).trim()!==account)throw new Error("not_confirmed");
  const session=await client.exportSession();
  const clip=spawnSync("clip.exe",[],{input:session,windowsHide:true,stdio:["pipe","ignore","ignore"]});
  if(clip.status!==0)throw new Error("clipboard_failed");
  exported=true;
  console.log("Session copied without printing it. Paste ONLY into Cloudflare Production secret: "+(account==="main"?"TELEGRAM_SESSION":"TELEGRAM_WORK_SESSION"));
  console.log("After saving, clear the clipboard and do not share the session. Disable clipboard history/cloud sync before using this script.");
}catch(e){
  console.error("Login/setup failed. No session printed.");
  if(authorized&&!exported)console.error("A Telegram session may have been created. Revoke the PrivHub device in Telegram Settings > Devices if not using it.");
  process.exitCode=1;
}finally{if(client)try{await client.destroy()}catch{}}
