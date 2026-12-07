window.shopWorkspace = (() => {
  let timer, epoch = 0, active = "Profile", state, profileHTML, latest = 0;
  let latestReport=0, latestOrder=0;
  const tabs = ["Profile","Menu photos","Shop FAQs","Inbox","Agent activity"];
  const esc = value => escapeHTML(value);
  const photo = id => "/api/shop/"+state.shop+"/photos/"+id;

  function close() {
    clearInterval(timer);
    epoch++;
    document.body.classList.remove("workspace-mode");
    document.querySelector("#shop-nav")?.remove();
    active = "Profile";
    state = null;
    latest = 0;
  }
  function nav(count) {
    const node = document.querySelector("#shop-nav");
    if (!node) return;
    node.innerHTML = '<div class="shop-label">'+esc(owner.profile.shop_name)+'</div>'+tabs.map(t =>
      '<button type="button" data-tab="'+t+'" class="'+(active===t?"selected":"")+'">'+t+(t==="Inbox"?' <span class="count">'+count+'</span>':'')+'</button>').join("")+
      (state?'<a href="/shop/'+state.shop+'" target="_blank" rel="noopener">Open customer chat ↗</a>':'')+
      '<div id="inbox-note" role="status"></div>';
  }
  async function reload() {
    const run = epoch;
    const result = await api("workspace");
    if (run !== epoch) return;
    state = result;
    const waiting = state.questions.filter(q=>q.answer===null);
    latest = Math.max(0,...waiting.map(q=>q.id));
    const unseen=state.orders.filter(o=>!o.acknowledged);
    latestOrder=Math.max(0,...unseen.map(o=>o.id));
    const unread=state.reports.filter(r=>!r.seen);
    latestReport=Math.max(0,...unread.map(r=>r.id));
    nav(waiting.length+unseen.length+unread.length);
    render();
  }
  async function open() {
    close();
    const run = epoch;
    profileHTML = panel.innerHTML;
    document.body.classList.add("workspace-mode");
    const node=document.createElement("nav");
    node.id="shop-nav";
    node.setAttribute("aria-label","Shop workspace");
    document.querySelector("aside").append(node);
    try {
      await reload();
      if(run!==epoch)return;
      timer=setInterval(async ()=>{
        if(document.hidden || run!==epoch)return;
        try {
          const p=await api("pending");
          if(run!==epoch)return;
          const badge=node.querySelector(".count");
          if(badge) badge.textContent=p.count+p.orders+p.reports;
          if(p.last_report>latestReport || p.last_order>latestOrder || (p.latest||0)>latest) {
            node.querySelector("#inbox-note").textContent=p.last_report>latestReport?"Your daily order summary is in the Inbox.":p.last_order>latestOrder?"New confirmed order. Open Inbox for customer details.":"A customer is waiting. Open Inbox to reply.";
            if(active==="Inbox" && !panel.querySelector("textarea:focus") && ![...panel.querySelectorAll("textarea")].some(t=>t.value)) await reload();
          }
          latestReport=p.last_report;latestOrder=p.last_order;latest=p.latest||0;
        } catch {}
      },4000);
    } catch(e){node.textContent=e.message}
  }
  function field(label,name,value="",limit=4000) {
    return '<label>'+label+'<textarea required maxlength="'+limit+'" name="'+name+'">'+esc(value)+'</textarea></label>';
  }
  function action(label,op,id) {
    return '<button type="button" class="link" data-op="'+op+'" data-id="'+id+'">'+label+'</button>';
  }
  function render(){
    if(active==="Profile"){panel.innerHTML=profileHTML;return}
    let body="";
    if(active==="Menu photos"){
      body=heading("SHOP MENU","Menu photos","Upload each page in menu order. Customers can see the complete photos. For online orders, approve one item and size per line, for example Large Fajita — Rs 1300.")+
        '<form data-task="upload"><label>Menu page (JPG, PNG or WebP, up to 8 MB)<input name="image" type="file" accept="image/jpeg,image/png,image/webp" required></label><button class="primary">Upload &amp; read photo</button></form>'+
        state.pages.map((p,i)=>'<article><h2>Menu page '+(i+1)+'</h2><a href="'+photo(p.id)+'" target="_blank" rel="noopener"><img class="menu-thumb" src="'+photo(p.id)+'" alt="Menu page '+(i+1)+'"></a><p>'+esc(p.reader)+' · '+(p.approved?"Approved text available":"Awaiting text review")+'</p><form data-task="approve" data-id="'+p.id+'">'+field("Check item names, sizes, prices and deal conditions","text",p.draft||p.approved,24000)+'<button class="primary">Save approved menu text</button></form>'+action("Read photo again","read",p.id)+action("Remove page","remove",p.id)+'</article>').join("");
    } else if(active==="Shop FAQs"){
      body=heading("KNOWLEDGE","Shop FAQs","Save questions in Roman Urdu or English. Then ask for suggestions to fill any gaps.")+
        '<form data-task="faq">'+field("Customer question","question","",500)+field("Approved answer","answer")+'<label>English reply (optional)<textarea name="answer_en" maxlength="4000"></textarea></label>'+'<button class="primary">Save FAQ</button></form>'+
        (state.faqs.length?action("Suggest more questions","suggest",0):"")+'<div id="suggestions"></div>'+
        state.faqs.map(f=>'<article><h2>'+esc(f.question)+'</h2><p>'+esc(f.answer)+'</p>'+action("Edit answer","edit-faq",f.id)+action("Remove","remove-faq",f.id)+'</article>').join("");
    } else if(active==="Agent activity"){
      body=heading("CUSTOMER CHAT","Agent activity","Configured mode: "+esc(state.provider)+". Open this tab after a customer question to see the actions recorded for it.")+
        (state.runs.length?state.runs.map(r=>'<article><small>'+esc(r.provider)+' · '+esc(new Date(r.created*1000).toLocaleString())+'</small><h2>'+esc(r.question)+'</h2><ol>'+r.steps.map(s=>'<li>'+esc(s)+'</li>').join("")+'</ol><p>'+esc(r.answer||"Waiting for manager reply")+'</p></article>').join(""):'<p>No recorded customer questions yet.</p>');
    } else {
      body=heading("CUSTOMER QUESTIONS","Inbox","Reply to the customer here. Save an answer as an FAQ only when it also applies to future customers.")+
        state.reports.map(r=>'<article><h2>Daily order summary · '+esc(r.day)+'</h2><p>Confirmed: '+r.summary.orders.length+' · Confirmed menu total: Rs '+(r.summary.total/100).toLocaleString("en-PK")+' · Completed on this date: '+r.summary.completed+'</p><details><summary>Customer orders</summary><ul>'+r.summary.orders.map(o=>'<li>#'+o.id+' · '+esc(o.customer)+' · Rs '+(o.total/100).toLocaleString("en-PK")+'</li>').join("")+'</ul></details>'+(r.seen?'':action("Mark report as read","report-read",r.id))+'</article>').join("")+
        state.orders.map(o=>'<article><small>'+(o.completed_at?"Completed":o.acknowledged?"Acknowledged":"New confirmed order")+'</small><h2>Order #'+o.id+'</h2><ul>'+o.items.map(i=>'<li>'+i.quantity+' × '+esc(i.name)+' · Rs '+(i.unit*i.quantity/100)+'</li>').join("")+'</ul><strong>Menu total Rs '+o.total/100+'</strong><p>'+[o.name,o.service,o.address].filter(Boolean).map(esc).join(" · ")+'</p><a href="tel:'+esc(o.phone)+'">Call '+esc(o.phone)+'</a> '+(o.acknowledged?"":action("Acknowledge order","ack",o.id))+(o.completed_at?"":action("Mark completed","complete",o.id))+'</article>').join("")+
        (state.questions.length?state.questions.map(q=>'<article><small>'+esc(new Date(q.created*1000).toLocaleString())+' · '+(q.answer===null?"Needs reply":"Answered")+'</small><h2>'+esc(q.question)+'</h2>'+
          (q.answer===null?'<form data-task="reply" data-id="'+q.id+'">'+field("Your reply","answer")+'<label class="opt"><input type="checkbox" name="learn"> Also save as a shop FAQ</label><button class="primary">Send reply</button></form>':'<p>'+esc(q.answer)+'</p>')+'</article>').join(""):'<p>No customer questions waiting.</p>');
    }
    panel.innerHTML=body+'<div class="error" role="status" id="tool-status"></div>';
  }
  function status(message){
    const node=document.getElementById("tool-status");
    if(node)node.textContent=message;
  }
  document.addEventListener("click",async event=>{
    const tab=event.target.closest("[data-tab]")?.dataset.tab;
    if(tab){active=tab;try{await reload()}catch(e){status(e.message)}return}
    const b=event.target.closest("[data-op]");
    if(!b || !state)return;
    const {op,id}=b.dataset;
    b.disabled=true;
    try {
      if(op==="complete"){await api("orders/"+id+"/complete","POST");await reload()}else if(op==="report-read"){await api("reports/"+id+"/read","POST");await reload()}else if(op==="ack"){await api("orders/"+id+"/ack","POST");await reload()}else if(op==="suggest"){
        const r=await api("faqs/suggest","POST");
        const box=document.getElementById("suggestions");
        if(box)box.innerHTML=r.questions.length?r.questions.map(q=>'<button type="button" class="suggestion" data-q="'+esc(q)+'">'+esc(q)+'</button>').join(""):"No further suggestions.";
      }else if(op==="edit-faq"){
        const f=state.faqs.find(x=>x.id===Number(id));
        const form=panel.querySelector('[data-task="faq"]');
        form.elements.question.value=f.question;
        form.elements.question.readOnly=true;
        form.elements.answer.value=f.answer;form.elements.answer_en.value=f.answer_en||"";
        form.elements.answer.focus();
      }else if(op==="read"){
        await api("menu/"+id+"/read","POST");await reload();
      }else if(op==="remove"||op==="remove-faq"){
        if(confirm(op==="remove"?"Remove this menu photo and its approved text?":"Remove this FAQ?")){
          await api((op==="remove"?"menu/":"faqs/")+id,"DELETE");await reload();
        }
      }
    }catch(e){status(e.message)}finally{b.disabled=false}
  });
  document.addEventListener("click",e=>{
    const hint=e.target.closest("[data-q]");
    if(!hint)return;
    const f=panel.querySelector('[data-task="faq"]');
    f.elements.question.readOnly=false;
    f.elements.question.value=hint.dataset.q;
    f.elements.answer.value="";f.elements.answer_en.value="";
    f.elements.answer.focus();
  });
  document.addEventListener("submit",async event=>{
    const f=event.target;
    if(!f.dataset.task)return;
    event.preventDefault();
    const fd=new FormData(f), id=f.dataset.id, b=f.querySelector("button");
    b.disabled=true;
    try{
      if(f.dataset.task==="upload"){
        if(fd.get("image").size>8000000)throw Error("Choose a photo smaller than 8 MB.");
        status("Reading menu photo…");
        const r=await fetch("/api/menu",{method:"POST",body:fd});
        if(!r.ok)throw Error((await r.json()).detail||"Upload failed.");
      }else if(f.dataset.task==="approve"){
        await api("menu/"+id,"PUT",{text:fd.get("text")});
      }else if(f.dataset.task==="faq"){
        await api("faqs","POST",Object.fromEntries(fd));
      }else if(f.dataset.task==="reply"){
        await api("questions/"+id+"/reply","POST",{answer:fd.get("answer"),learn:fd.has("learn")});
      }
      await reload();
      status("Saved.");
    }catch(e){status(e.message)}finally{b.disabled=false}
  });
  return {open,close};
})();

