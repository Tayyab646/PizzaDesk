const base="/api"+location.pathname.replace(/\/$/,"");
const byId=id=>document.getElementById(id);
let previous="", pending=null;
async function request(path,method="GET",body){
  const r=await fetch(base+path,{method,cache:"no-store",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  const data=await r.json();
  if(!r.ok)throw Error(typeof data.detail==="string"?data.detail:"Please check your message.");
  return data;
}
async function refresh(){
  const rows=await request("/chat");
  const snapshot=JSON.stringify(rows);
  if(previous===snapshot)return;
  previous=snapshot;
  const box=byId("messages");
  box.replaceChildren();
  for(const row of rows){
    const card=document.createElement("article");
    const q=document.createElement("strong");
    q.textContent=row.question;
    const a=document.createElement("p");
    a.textContent=row.answer||"Main shop manager se confirm karke aapko yahin batata hoon.";
    card.append(q,a);
    for(const page of JSON.parse(row.pages)){
      const link=document.createElement("a");
      link.href=base+"/photos/"+page;
      link.target="_blank";link.rel="noopener";
      const img=document.createElement("img");
      img.src=link.href;img.alt="Menu photo";img.className="menu-thumb";
      link.append(img);card.append(link);
    }
    box.append(card);
  }
}
const f=byId("ask");
byId("menu").onclick=()=>{f.elements.question.value="Menu";f.requestSubmit()};
f.onsubmit=async e=>{
  e.preventDefault();
  const q=f.elements.question.value.trim();
  if(!q)return;
  if(pending?.question!==q)pending={question:q,nonce:crypto.randomUUID()};
  const btn=f.querySelector("button");btn.disabled=true;byId("menu").disabled=true;
  byId("result").textContent="Sending…";
  try {
    await request("/chat","POST",pending);
    pending=null;f.reset();await refresh();byId("result").textContent="";
  }catch(e){byId("result").textContent=e.message}
  finally{btn.disabled=false;byId("menu").disabled=false}
};
(async()=>{
  try{
    byId("shop-name").textContent=(await request("/start","POST")).name;
    await refresh();
    if(await initCheckout())return;
    f.querySelector("button").disabled=false;byId("menu").disabled=false;
    setInterval(()=>{if(!document.hidden)refresh().catch(e=>byId("result").textContent=e.message)},4000);
  }catch(e){byId("result").textContent=e.message}
})();

