const langs = ["ru", "en", "kv", "de", "fr", "uk"];
const empty = {type:"object",properties:{},additionalProperties:false};
const tools = [
  {name:"ping",description:"Check the cloud MCP server",inputSchema:empty,annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:false}},
  {name:"get_server_time",description:"Current server time in UTC",inputSchema:empty,annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:false}},
  {name:"wikipedia_search",description:"Search public Wikipedia articles",inputSchema:{type:"object",properties:{query:{type:"string",minLength:1,maxLength:300},language:{type:"string",enum:langs,default:"ru"}},required:["query"],additionalProperties:false},annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:true}}
];
const versions=["2025-11-25","2025-06-18","2025-03-26"];
const json=(value,status=200)=>Response.json(value,{status,headers:{"Cache-Control":"no-store"}});
const content=value=>({content:[{type:"text",text:JSON.stringify(value)}]});
export default {
  async fetch(request) {
    const url=new URL(request.url);
    if(url.pathname==="/" && request.method==="GET") return json({name:"mcp-hub",status:"online",endpoint:"/mcp",tools:tools.map(t=>t.name)});
    if(url.pathname!=="/mcp") return new Response("Not found",{status:404});
    const origin=request.headers.get("Origin");
    if(origin && origin!=="https://chatgpt.com" && origin!=="https://chat.openai.com" && origin!==url.origin) return new Response("Forbidden origin",{status:403});
    if(request.method!=="POST") return new Response(null,{status:405,headers:{Allow:"POST"}});
    if(!request.headers.get("Content-Type")?.toLowerCase().startsWith("application/json")) return new Response("Expected application/json",{status:415});
    const raw=await request.text();
    if(raw.length>32768) return new Response("Request too large",{status:413});
    let body;
    try{body=JSON.parse(raw)}catch{return json({jsonrpc:"2.0",id:null,error:{code:-32700,message:"Parse error"}},400)}
    if(!body || typeof body!=="object" || Array.isArray(body) || body.jsonrpc!=="2.0" || typeof body.method!=="string") return json({jsonrpc:"2.0",id:body?.id??null,error:{code:-32600,message:"Invalid request"}},400);
    const {id,method,params}=body;
    const reply=result=>json({jsonrpc:"2.0",id,result});
    const error=(code,message)=>json({jsonrpc:"2.0",id:id??null,error:{code,message}});
    if(id===undefined) return new Response(null,{status:202});
    switch(method){
      case "initialize": return reply({protocolVersion:versions.includes(params?.protocolVersion)?params.protocolVersion:versions[0],capabilities:{tools:{listChanged:false}},serverInfo:{name:"mcp-hub",version:"1.0.0"}});
      case "ping": return reply({});
      case "tools/list": return reply({tools});
      case "tools/call":{
        const args=params?.arguments??{};
        if(!args || typeof args!=="object" || Array.isArray(args)) return error(-32602,"Invalid arguments");
        switch(params?.name){
          case "ping": return reply(content({status:"online",message:"Pong!",server:"Cloudflare Workers",timestamp:new Date().toISOString()}));
          case "get_server_time": return reply(content({utc:new Date().toISOString()}));
          case "wikipedia_search":{
            const lang=args.language??"ru", query=args.query;
            if(!langs.includes(lang)||typeof query!=="string"||!query.trim()||query.length>300) return error(-32602,"Invalid language or query");
            const api=new URL("https://"+lang+".wikipedia.org/w/api.php");
            api.search=new URLSearchParams({action:"query",list:"search",srsearch:query,srlimit:"5",format:"json"}).toString();
            try{
              const response=await fetch(api,{headers:{"User-Agent":"MCP-Hub/1.0 (public Wikipedia search)","Accept":"application/json"}});
              if(!response.ok) throw new Error("Wikipedia HTTP "+response.status);
              const data=await response.json();
              if(data.error) throw new Error("Wikipedia API error");
              return reply(content((data.query?.search??[]).map(item=>({title:item.title,snippet:item.snippet.replace(/<[^>]*>/g,""),url:"https://"+lang+".wikipedia.org/?curid="+item.pageid}))));
            }catch(e){return reply({isError:true,content:[{type:"text",text:String(e.message)}]})}
          }
          default:return error(-32602,"Unknown tool");
        }
      }
      default:return error(-32601,"Method not found");
    }
  }
};
