"use strict";
const $=id=>document.getElementById(id);
const paths={
  Overview:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  Routes:"M4 5h16v5H4zM4 14h16v5H4zM7 7.5h1M7 16.5h1",
  Clients:"M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 20a7 6 0 0 1 14 0M17 5q6 3 0 6M19 14q3 2 3 6",
  Cellular:"M4 20v-3m5 3v-7m5 7V9m5 11V4",
  Events:"M5 3h14v18H5zM8 8h8m-8 4h8m-8 4h5",
  Settings:"M3 6h8m4 0h6M3 12h3m4 0h11M3 18h10m4 0h4M11 4h4v4h-4zM6 10h4v4H6zM13 16h4v4h-4z",
  next:"M5 12h14m-6-6 6 6-6 6",leave:"M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
  up:"M12 20V4M5 11l7-7 7 7",down:"M12 4v16M5 13l7 7 7-7",
  restart:"M4 12a8 8 0 1 0 2-5M4 3v6h6",stop:"M6 6h12v12H6z",start:"M6 4v16l14-8z",
  time:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2"
};
const icon=k=>`<i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg></i>`;
const esc=x=>String(x??"—").replace(/[&<>"']/g,c=>"&#"+c.charCodeAt(0)+";");
const bytes=n=>{
  if(n==null)return "—";
  let i=0;
  while(n>=1024&&i<4){i++;n/=1024;}
  return n.toFixed(i&&n<100?1:0)+" "+["B","KiB","MiB","GiB","TiB"][i];
};
const age=n=>n<60?n+"s":n<3600?Math.floor(n/60)+"m "+n%60+"s":Math.floor(n/3600)+"h "+Math.floor(n%3600/60)+"m";
const clock=t=>new Date(t*1000).toLocaleTimeString();
const badge=t=>`<span class="badge ${["offline","idle","stopped","paused"].includes(t)?"off":["blocked","failed"].includes(t)?"bad":["running","ready","connected","listening","enabled"].includes(t)?"":"warn"}">${esc(t)}</span>`;
const line=(k,v)=>`<div class="line"><span>${esc(k)}</span><b>${esc(v)}</b></div>`;
const card=(name,body)=>`<article><h2>${esc(name)}</h2>${body}</article>`;
const table=(cols,rows,empty)=>rows.length?`<div class="scroll"><table><thead><tr>${cols.map(c=>"<th>"+c+"</th>").join("")}</tr></thead><tbody>${rows.map(r=>"<tr>"+r.map(x=>"<td>"+x+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`:`<p class="empty">${esc(empty)}</p>`;
const pages=["Overview","Routes","Clients","Cellular","Events","Settings"];
let auth=JSON.parse(sessionStorage.getItem("console-session")||"null"),page="Overview",data=null,config=null,pending=false,timer,message;
const operator=()=>auth?.role==="operator";
const btn=(a,label,id="",cls="")=>`<button class="${cls}" data-action="${a}" data-id="${esc(id)}">${paths[a]?icon(a):""}${esc(label)}</button>`;
const notice=t=>{clearTimeout(message);$("notice").textContent=t;$("notice").hidden=false;message=setTimeout(()=>$("notice").hidden=true,4500);};
document.querySelectorAll(".brand").forEach(el=>el.append($("brand").content.cloneNode(true)));
document.querySelectorAll("[data-icon]").forEach(el=>el.outerHTML=icon(el.dataset.icon));
function signout(){
  sessionStorage.removeItem("console-session");
  clearTimeout(timer);
  auth=data=config=null;
  page="Overview";
  $("login").hidden=false;
  $("app").hidden=true;
  $("confirm").close();
  ["detail","metrics","chart","health","controls","summary","error","connection"].forEach(k=>$(k).replaceChildren());
  $("key").focus();
}
async function api(path,body={}){
  const headers={"Content-Type":"application/json"};
  const current=auth;
  if(current){headers.Authorization="Bearer "+current.token;headers["X-CSRF"]=current.csrf;}
  const res=await fetch("/api/"+path,{method:"POST",headers,body:JSON.stringify(body),cache:"no-store",signal:AbortSignal.timeout(path==="action"?120000:8000)});
  const value=await res.json();
  if(res.status===401&&current&&auth===current)signout();
  if(!res.ok)throw Error(value.error||"Request failed");
  return value;
}
$("credentials").onsubmit=async e=>{
  e.preventDefault();
  const key=$("key").value;$("key").value="";
  try{
    auth=await api("login",{key});sessionStorage.setItem("console-session",JSON.stringify(auth));
    $("error").textContent="";openConsole();
  }catch(err){$("error").textContent=err.message;}
};
$("logout").onclick=async()=>{try{await api("logout");}finally{signout();}};
function openConsole(){
  $("role").innerHTML=icon("Clients")+esc(auth.role);
  document.querySelector("nav").innerHTML=pages.filter(k=>operator()||k!=="Settings").map(k=>`<button data-page="${k}">${icon(k)}${k}</button>`).join("");
  $("login").hidden=true;$("app").hidden=false;
  refresh();
}
async function refresh(){
  clearTimeout(timer);
  const current=auth;
  if(!current)return;
  try{
    const result=await api("status");
    if(current!==auth)return;
    data=result;
    $("connection").textContent="";
    if(!pending)draw();
  }catch(e){
    if(auth)$("connection").textContent="Updates paused. Displayed data may be stale. Retrying…";
  }finally{if(auth===current){clearTimeout(timer);timer=setTimeout(refresh,2000);}}
}
function graph(rates){
  const peak=Math.max(1024,...rates.flatMap(row=>row.slice(1)));
  const last=rates.at(-1);
  const curves=[1,2].map((n,i)=>{
    if(!last)return "";
    const color=i?"#5466cb":"#087969";
    const pts=rates.map(r=>[Math.max(0,600-5*(last[0]-r[0])),150-140*r[n]/peak]);
    const curve="M"+pts.map(p=>p.join(" ")).join(" L");
    return `<path d="${curve} L600 150 L${pts[0][0]} 150 Z" fill="${color}" opacity=".065"/><path d="${curve}" fill="none" stroke="${color}" stroke-width="2.5" vector-effect="non-scaling-stroke"/><circle cx="600" cy="${pts.at(-1)[1]}" r="3" fill="${color}"/>`;
  });
  return `<div class="legend"><span>Upload ${last?bytes(last[1])+"/s":"—"}</span><span>Download ${last?bytes(last[2])+"/s":"—"}</span></div>
  <svg viewBox="0 0 680 165" preserveAspectRatio="none" role="img" aria-label="Payload transfer rates in bytes per second">${[0,.25,.5,.75,1].map(v=>`<text x="0" y="${154-v*140}">${bytes(v*peak)}</text><path stroke="#dae4ea" stroke-dasharray="4 5" d="M70 ${150-v*140}h600"/>`).join("")}<g transform="translate(70 0)">${curves.join("")}</g></svg>
  <div class="axis"><span>2m ago</span><span>1m ago</span><span>${data.running?"Now":"Stopped"}</span></div>`;
}
function listenerTable(full){
  const cols=["Name","Mode","Bind","State","Clients","Check"];
  if(full)cols.push("Upload","Download","Errors","Drain timeouts","TLS","SSH route");
  if(full&&operator())cols.push("Controls");
  return table(cols,data.listeners.map(l=>{
    const row=["<b>"+esc(l.name)+"</b>",esc(l.mode.toUpperCase()),'<span class="mono">'+esc(l.bind)+'</span>',badge(l.state),l.clients,l.latency==null?"—":l.latency+" ms"];
    if(full)row.push(bytes(l.uploaded),bytes(l.downloaded),esc(l.errors),esc(l.drain_expired),esc(l.tls),esc(l.route));
    if(full&&operator())row.push(!data.running?"—":'<div class="actions">'+(l.enabled?btn("rebind","Restart",l.name)+btn("disable","Stop",l.name,"danger"):btn("enable","Start",l.name))+"</div>");
    return row;
  }),"No listeners configured");
}
function draw(){
  if(!data)return;
  const d=data, sys=d.system, live=d.running;
  const offsets=Array.from(document.querySelectorAll("main .scroll"),node=>node.scrollLeft);
  $("title").textContent=page;
  document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("selected",b.dataset.page===page));
  $("controls").innerHTML=badge(d.busy?"updating":live?(d.live?"running":"failed"):"stopped")+
     (operator()?(live?btn("restart","Restart")+btn("stop","Stop","","danger"):btn("start","Start engine","","primary")):"");
  $("stamp").textContent="Revision "+d.revision+"  ·  Updated "+new Date().toLocaleTimeString();
  $("overview").hidden=page!=="Overview";
  if(page==="Overview"){
    const metric=(k,v,sub,i)=>`<div class="metric"><div>${k}${icon(i)}</div><strong>${v}</strong><small>${sub}</small></div>`;
    const online=d.listeners.filter(l=>l.enabled).length;
    $("metrics").innerHTML=metric("Active clients",d.clients.length,online+" of "+d.listeners.length+" listeners on","Clients")+metric("Engine uptime",live?age(d.uptime):"—","Current run","time")+metric("Uploaded",bytes(d.uploaded),"Payload sent","up")+metric("Downloaded",bytes(d.downloaded),"Payload received","down");
    $("chart").innerHTML=graph(d.rates);
    const gs=Object.values(d.groups), checks=gs.filter(g=>g.ready);
    $("health").innerHTML=line("CPU usage",sys.cpu==null?null:sys.cpu+"%")+line("Memory",bytes(sys.rss))+line("Interface",sys.network==null?"Unknown":sys.network?"Available":"Local only")+line("Health checks",gs.length?checks.length+" / "+gs.length+" ready":"Off")+line("SSH tunnels",d.routes.length?d.routes.filter(r=>r.connected).length+" connected":"None configured");
    $("summary").innerHTML=listenerTable(false);
    $("detail").replaceChildren();
  }else if(page==="Routes"){
    $("detail").innerHTML=card("Listeners",listenerTable(true))+card("SSH tunnels",table(["Route","Transport","Session","Channels","Outer TLS",operator()?"Control":""],d.routes.map(r=>[esc(r.name),esc(r.mode),badge(r.connected?"connected":"idle"),r.channels+" / "+r.capacity,esc(r.tls),operator()&&r.active?btn("route","Reset",r.name):""]),"No SSH routes configured"))+
    card("Recovery groups",table(["Group","State","Endpoint","Check","Failures","Last reason"],Object.entries(d.groups).map(([k,g])=>[esc(k),badge(g.state),g.endpoint?"Backup "+g.endpoint:"Primary",esc(g.check),g.failures,esc(g.reason)]),"No supervised routes are active"));
  }else if(page==="Clients"){
    $("detail").innerHTML=card("Connected clients",table(["Session","Listener","Duration",operator()?"Control":""],d.clients.map(c=>['<span class="mono">'+esc(c.id)+'</span>',esc(c.listener),age(c.age),operator()?btn("disconnect","Disconnect",c.id,"danger"):""]),"No active client connections"));
  }else if(page==="Cellular"){
    const r=d.radio;
    const signal=r.signal==null?null:r.signal+"% · "+(r.recent==null?"freshness unknown":r.recent?"recent":"stale");
    $("detail").innerHTML=card("Host network",line("Non-loopback address",sys.network==null?"Unknown":sys.network?"Available":"Unavailable")+line("Observed changes",sys.changes))+card("Cellular modem",line("ModemManager",r.status)+
      (r.status==="available"?line("Last reading",clock(r.sampled))+line("Radio",r.technology.join(" / ").toUpperCase()||null)+line("Signal",signal)+line("Registration",r.registration)+line("Connection",r.state)+line("Connected bearers",r.bearers)+line("IP families",r.families.join(" / ").toUpperCase()||null):"<p>Read-only diagnostics require an authorized Linux modem. Start the console with --modem and its ModemManager index.</p>"));
  }else if(page==="Events"){
    $("detail").innerHTML=card("Recent events",table(["Time","Source","Event"],d.events.slice().reverse().map(e=>[clock(e.at),esc(e.source),esc(e.message)]),"No events yet"))+card("Reconnection history",table(["Time","Group","State","Endpoint","Reason"],Object.entries(d.groups).flatMap(([name,g])=>g.history.map(h=>({...h,name}))).sort((a,b)=>b.time-a.time).slice(0,128).map(h=>[clock(h.time),esc(h.name),badge(h.state),h.endpoint,esc(h.reason)]),"No recovery transitions yet"));
  }else if(page==="Settings"&&!config){loadConfig();}
  document.querySelectorAll("main .scroll").forEach((node,i)=>{if(offsets[i])node.scrollLeft=offsets[i];});
}
async function loadConfig(){
  config={loading:true};
  $("detail").textContent="Loading settings…";
  try{
    const c=await api("config");
    if(page!=="Settings"||!auth)return;
    config=c;
    $("detail").innerHTML=card("Configuration · revision "+data.revision,
      "<p>Durations are in seconds. Preview changes before applying them. Existing streams keep their current deadlines.</p>"+
      Object.entries(c.options).map(([section,values])=>`<h2>${section==="limits"?"Connection limits":"Recovery"}</h2><div class="fields">${Object.entries(values).map(([key,v])=>`<label>${esc(key.replaceAll("_"," "))}<input type="number" step="any" data-option="${section}.${key}" value="${v}"></label>`).join("")}</div>`).join("")+btn("edit","Preview changes","","primary"))+
      card("Local backups","<p>Restore a prior settings revision. Credential files and secrets stay on the host.</p>"+btn("backup","Create backup")+table(["Created","Backup ID",""],c.backups.map(id=>[esc(new Date(Number(id)/1e6).toLocaleString()),esc(id),btn("restore","Preview restore",id)]),"No saved revisions"));
  }catch(e){$("detail").textContent=e.message;}
}
function confirmAction(title,text){
  return new Promise(resolve=>{
    const modal=$("confirm");
    $("question").textContent=title;$("explain").textContent=text;
    modal.returnValue="";modal.onclose=()=>resolve(modal.returnValue==="ok");
    $("cancel").onclick=()=>modal.close();$("proceed").onclick=()=>modal.close("ok");
    modal.showModal();$("cancel").focus();
  });
}
document.addEventListener("click",async e=>{
  const b=e.target.closest("button");
  if(!b||pending||!data)return;
  if(b.dataset.page){
    page=b.dataset.page;config=null;$("detail").replaceChildren();draw();return;
  }
  if(!b.dataset.action||!operator())return;
  pending=true;$("app").setAttribute("aria-busy","true");
  const a=b.dataset.action,id=b.dataset.id;
  let body={action:a,id,generation:data.generation};
  try{
    if(a==="edit"||a==="restore"){
      const changes={};
      if(a==="edit"){
        for(const field of document.querySelectorAll("[data-option]")){
          const [group,k]=field.dataset.option.split(".");
          if(!Number.isFinite(field.valueAsNumber))throw Error("Enter a number for "+k);
          if(config.options[group][k]!==field.valueAsNumber)(changes[group]??={})[k]=field.valueAsNumber;
        }
        if(!Object.keys(changes).length)throw Error("No values changed");
      }
      body={action:"preview",generation:body.generation,changes,restore:a==="restore"?id:null};
      const result=await api("action",body);
      const diff=Object.entries(result.options).flatMap(([section,group])=>Object.entries(group).filter(([k,v])=>v!==config.options[section][k]).map(([k,v])=>k+"  "+config.options[section][k]+" → "+v));
      if(!await confirmAction("Apply revision "+result.revision+"?",diff.join("\n")||"Same values as the current settings."))return;
      body.action="apply";body.digest=result.digest;
    }else if(!await confirmAction(b.textContent.trim()+(id?" · "+id:"")+"?",["backup","enable","start"].includes(a)?"Confirm this local operation.":"This may close active connections in the selected scope."))return;
    body.confirm=body.action;
    await api("action",body);notice("Change applied");config=null;
  }catch(err){notice(err.message);}
  finally{pending=false;await refresh();$("app").setAttribute("aria-busy","false");}
});
if(auth)openConsole();
