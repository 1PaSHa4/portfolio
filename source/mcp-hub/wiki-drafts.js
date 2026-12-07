import { DurableObject } from "cloudflare:workers";

// Exactly one active draft per authenticated Hub owner, across all Worker isolates.
export class WikiDrafts extends DurableObject {
  constructor(ctx,env){
    super(ctx,env);
    this.ctx=ctx;
    this.storage=ctx.storage;
    this.sql=ctx.storage.sql;
    this.sql.exec("CREATE TABLE IF NOT EXISTS wiki_draft (slot INTEGER PRIMARY KEY CHECK(slot=1), id TEXT NOT NULL, meta TEXT NOT NULL, expires INTEGER NOT NULL)");
    this.sql.exec("CREATE TABLE IF NOT EXISTS wiki_chunks (n INTEGER PRIMARY KEY, part TEXT NOT NULL)");
  }
  clear(){
    this.sql.exec("DELETE FROM wiki_chunks");
    this.sql.exec("DELETE FROM wiki_draft");
  }
  async fetch(req){
    const path=new URL(req.url).pathname;
    if(req.method!=="POST")return new Response(null,{status:405});
    const body=await req.json();
    if(!body||typeof body.id!=="string"||!/^[a-f0-9]{32}$/.test(body.id))return new Response(null,{status:400});
    if(path==="/store"){
      if(typeof body.text!=="string"||new TextEncoder().encode(body.text).length>2097152||!Number.isSafeInteger(body.expires)||body.expires<=Date.now()||body.expires>Date.now()+1800000)return new Response(null,{status:400});
      const {text,...meta}=body;
      return this.ctx.blockConcurrencyWhile(async()=>{
        await this.storage.setAlarm(body.expires);
        this.storage.transactionSync(()=>{
          this.clear();
          this.sql.exec("INSERT INTO wiki_draft(slot,id,meta,expires) VALUES (1,?,?,?)",body.id,JSON.stringify(meta),body.expires);
          // Keep each SQLite row well below the per-row size limit.
          for(let offset=0,n=0;offset<text.length;n++){
            let end=Math.min(text.length,offset+32768);
            // Do not split a Unicode surrogate pair between SQLite TEXT rows.
            if(end<text.length&&text.charCodeAt(end-1)>=0xD800&&text.charCodeAt(end-1)<=0xDBFF)end--;
            this.sql.exec("INSERT INTO wiki_chunks(n,part) VALUES (?,?)",n,text.slice(offset,end));
            offset=end;
          }
        });
        return Response.json({stored:true});
      });
    }
    if(path==="/take"){
      return this.ctx.blockConcurrencyWhile(async()=>{
        const draft=this.storage.transactionSync(()=>{
          const row=this.sql.exec("SELECT id,meta,expires FROM wiki_draft WHERE slot=1").toArray()[0];
          if(!row)return null;
          if(row.expires<=Date.now()){this.clear();return null}
          if(row.id!==body.id)return null;
          const text=this.sql.exec("SELECT part FROM wiki_chunks ORDER BY n").toArray().map(r=>r.part).join("");
          const result={...JSON.parse(row.meta),text};
          this.clear();
          return result;
        });
        if(!draft)return new Response(null,{status:404});
        await this.storage.deleteAlarm();
        return Response.json(draft);
      });
    }
    return new Response(null,{status:404});
  }
  async alarm(){
    await this.ctx.blockConcurrencyWhile(async()=>{
      const expires=this.storage.transactionSync(()=>{
        const row=this.sql.exec("SELECT expires FROM wiki_draft WHERE slot=1").toArray()[0];
        if(!row||row.expires<=Date.now()){this.clear();return null}
        return row.expires;
      });
      if(expires)await this.storage.setAlarm(expires);
    });
  }
}
