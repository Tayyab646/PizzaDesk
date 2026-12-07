const orderEscape = value => String(value).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const rupees = minor => "Rs "+(minor/100).toLocaleString("en-PK",{maximumFractionDigits:2});

async function initCheckout(){
  const box=document.getElementById("checkout");
  const data=await request("/checkout");
  if(data.confirmed){
    const o=data.confirmed;
    f.hidden=true;byId("menu").hidden=true;
    box.innerHTML='<h2>Order #'+o.id+' confirmed</h2><p>Your shop manager has your order and will contact you directly on '+orderEscape(o.phone)+'.</p><ul>'+
      o.items.map(i=>'<li>'+i.quantity+' × '+orderEscape(i.name)+'</li>').join("")+'</ul><p>'+rupees(o.total)+' · '+orderEscape(o.service)+'</p><button class="link">Start a separate order</button>';
    box.querySelector("button").onclick=async()=>{
      const res=await fetch(base+"/new-order",{method:"POST"});
      if(res.ok) location.reload();
    };
    return true;
  }
  if(!data.items.length){
    box.textContent="Online ordering will open when this shop has approved menu items with prices.";
    return false;
  }
  box.innerHTML='<details><summary>Place an order</summary><form><h2>Choose items</h2>'+
    data.items.map(i=>'<label>'+orderEscape(i.name)+' · '+rupees(i.unit)+'<input type="number" aria-label="Quantity for '+orderEscape(i.name)+'" value="0" min="0" max="99" step="1" data-item="'+i.item+'"></label>').join("")+
    '<label>Your name<input required maxlength="100" name="customer" autocomplete="name"></label><label>Contact number<input required name="phone" type="tel" maxlength="30" autocomplete="tel" placeholder="0300 1234567"></label><label>Service<select name="service">'+data.services.map(s=>'<option>'+orderEscape(s)+'</option>').join("")+'</select></label><label>Delivery address<input name="address" maxlength="350"></label><button class="primary">Review order</button></form><div class="review"></div><p role="status"></p></details>';
  const form=box.querySelector("form"), review=box.querySelector(".review"), status=box.querySelector("[role=status]");
  const fields=form.elements;
  function address(){
    const needed=fields.service.value==="Home delivery";
    fields.address.required=needed;fields.address.parentElement.hidden=!needed;
  }
  fields.service.onchange=address;address();
  form.onsubmit=e=>{
    e.preventDefault();status.textContent="";
    const selected=data.items.map((i,n)=>({...i,quantity:Number(form.querySelectorAll("[data-item]")[n].value)})).filter(i=>i.quantity>0);
    if(!selected.length){status.textContent="Choose a quantity for at least one item.";return}
    const payload={lines:selected.map(({item,quantity})=>({item,quantity})),name:fields.customer.value,phone:fields.phone.value,
      service:fields.service.value,address:fields.address.required?fields.address.value:""};
    form.hidden=true;
    review.innerHTML='<h2>Review your order</h2><ul>'+selected.map(i=>'<li>'+i.quantity+' × '+orderEscape(i.name)+' · '+rupees(i.unit*i.quantity)+'</li>').join("")+
      '</ul><strong>Menu total '+rupees(selected.reduce((s,i)=>s+i.unit*i.quantity,0))+'</strong><p>'+[payload.name,payload.phone,payload.service,payload.address].filter(Boolean).map(orderEscape).join(" · ")+'</p><button class="primary">Confirm order</button><button class="link">Edit order</button>';
    const [confirm,edit]=review.querySelectorAll("button");
    edit.onclick=()=>{review.replaceChildren();form.hidden=false;status.textContent=""};
    confirm.onclick=async()=>{
      confirm.disabled=edit.disabled=true;
      try{await request("/confirm","POST",payload);await initCheckout()}
      catch(err){status.textContent=err.message;confirm.disabled=edit.disabled=false}
    };
  };
  return false;
}
