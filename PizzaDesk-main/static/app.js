const panel = document.querySelector("#workspace");
const account = document.querySelector("#account");
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const serviceNames = ["Pick-up", "Home delivery", "Dine-in"];
let owner = null;

async function api(path, method = "GET", body) {
  const response = await fetch("/api/" + path, {
    method, cache:"no-store", headers:body ? {"Content-Type":"application/json"} : {},
    body:body ? JSON.stringify(body) : undefined
  });
  if (!response.ok) {
    const detail = (await response.json()).detail;
    const message = Array.isArray(detail) ? detail.map(v => v.loc.at(-1) + " — " + v.msg.replace(/^Value error, /,"")).join(" ") : detail;
    const error = new Error(message || "Request failed. Please try again.");
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function input(name, label, options = {}) {
  const {type="text", value="", hint="", autocomplete="off", max=200, min=1} = options;
  return `<label>${label}<input name="${name}" type="${type}" autocomplete="${autocomplete}" maxlength="${max}" minlength="${min}" value="${escapeHTML(value)}" placeholder="${hint}" required></label>`;
}

function heading(context,title,intro) {
  return `<div class="eyebrow">${context}</div><h1>${escapeHTML(title)}</h1><p>${intro}</p>`;
}

function form(id,fields,submit) {
  return `<form id="${id}">${fields}<div class="error" role="alert"></div><button class="primary">${submit}</button></form>`;
}

function auth(signup) {
  window.shopWorkspace?.close();
  owner = null;
  account.textContent = "Owner workspace";
  const fields = (signup ? input("name","Your name",{autocomplete:"name",max:80}) : "")
    + input("email","Email address",{type:"email",autocomplete:"email",max:254})
    + input("password",signup ? "Password (at least 10 characters)" : "Password",{type:"password",autocomplete:signup?"new-password":"current-password",max:256,min:signup?10:1});
  panel.innerHTML = heading("OWNER ACCOUNT",signup ? "Create your account" : "Welcome back",signup ? "Start with your owner login. Add your pizza shop details next." : "Sign in to open your pizza shop profile.")
    + form(signup?"signup":"login",fields,signup?"Create account":"Sign in")
    + `<p class="switch">${signup?"Already have an account?":"New to PizzaDesk?"} <button class="link" data-action="${signup?"login":"signup"}">${signup?"Sign in":"Create account"}</button></p>`;
}

function deliveryField() {
  const choice = panel.querySelector('input[value="Home delivery"]');
  const area = panel.querySelector('[name="delivery_area"]');
  area.required = choice.checked;
  area.parentElement.hidden = !choice.checked;
}

function setup() {
  window.shopWorkspace?.close();
  const p = owner.profile || {};
  const fields = input("shop_name","Pizza shop name",{value:p.shop_name,hint:"e.g. Gulberg Pizza",max:100})
    + input("phone","Shop WhatsApp number",{type:"tel",value:p.phone,hint:"0300 1234567",max:40,autocomplete:"tel"})
    + input("address","Street address and city",{value:p.address,max:240,autocomplete:"street-address"})
    + input("hours","Opening days and hours",{value:p.hours,hint:"e.g. Mon–Sun, 12 PM to 11 PM"})
    + '<fieldset><legend>How do you serve customers?</legend><div class="choices">' + serviceNames.map(name =>
      `<label><input type="checkbox" name="services" value="${name}" ${p.services?.includes(name)?"checked":""}>${name}</label>`).join("") + '</div></fieldset>'
    + input("delivery_area","Delivery areas",{value:p.delivery_area,hint:"e.g. Gulberg and Model Town"});
  panel.innerHTML = heading("SHOP DETAILS",p.shop_name?"Edit shop profile":"Set up your pizza shop","Add the details customers need to contact, visit or order from your shop.")
    + form("profile",fields,p.shop_name?"Save changes":"Create shop profile")
    + (p.shop_name?'<button class="link switch" data-action="view">Cancel</button>':"");
  deliveryField();
}

function showProfile() {
  const p = owner.profile;
  const rows = [["Owner",owner.name],["Account email",owner.email],["Shop WhatsApp",p.phone],["Address",p.address],["Opening hours",p.hours],["Service options",p.services.join(" · ")]];
  if (p.services.includes("Home delivery")) rows.push(["Delivery areas",p.delivery_area]);
  panel.innerHTML = heading("SHOP PROFILE",p.shop_name,"Your pizza shop details.") + "<dl>" +
    rows.map(([k,v])=>`<dt>${k}</dt><dd>${escapeHTML(v)}</dd>`).join("") + '</dl><button class="primary" data-action="edit">Edit shop profile</button>';
  window.shopWorkspace.open();
}

async function load() {
  try {
    owner = await api("me");
    account.innerHTML = '<span>' + escapeHTML(owner.name) + '</span> <button class="link" data-action="logout">Sign out</button>';
    if (owner.profile) showProfile(); else setup();
  } catch (error) {
    if (error.status === 401) auth(true);
    else panel.textContent = "Could not load the workspace. Refresh to try again.";
  }
}

document.addEventListener("change",event => {
  if (event.target.name === "services") deliveryField();
});
document.addEventListener("click",async event => {
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (action === "signup" || action === "login") auth(action === "signup");
  if (action === "edit") setup();
  if (action === "view") showProfile();
  if (action === "logout") {
    try { await api("logout","POST"); auth(false); } catch { window.alert("Could not sign out. Please try again."); }
  }
});
panel.addEventListener("submit",async event => {
  if(event.target.dataset.task)return;
  event.preventDefault();
  const f=event.target, fd=new FormData(f), values=Object.fromEntries(fd), button=f.querySelector("button");
  const errorBox=f.querySelector(".error");
  errorBox.textContent="";
  button.disabled=true;
  try {
    if (f.id === "profile") {
      values.services=fd.getAll("services");
      if (!values.services.length) throw Error("Select at least one service option.");
      await api("profile","PUT",values);
    } else {
      await api(f.id,"POST",values);
    }
    await load();
  } catch(error) {
    if (f.id === "profile" && error.status === 401) auth(false);
    else errorBox.textContent=error.message;
  } finally { button.disabled=false; }
});
load();

