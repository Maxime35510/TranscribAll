import {cacheName} from "./model.js";
import {checkLinks} from "./links.js";

const $ = id => document.getElementById(id);
const mobile = matchMedia("(max-width:1000px)");
const expanded = el => el.getAttribute("aria-expanded") === "true";
function closeResources() {
  $("links").hidden = true;
  $("more").setAttribute("aria-expanded","false");
}
function closeMenu() {
  closeResources();
  $("menu").setAttribute("aria-expanded","false");
}
$("menu").onclick = () => {
  if (expanded($("menu"))) closeMenu();
  else {
    $("menu").setAttribute("aria-expanded","true");
    $("nav").querySelector("a").focus();
  }
};
$("more").onclick = () => {
  if (expanded($("more"))) return closeResources();
  $("links").hidden = false;
  $("more").setAttribute("aria-expanded","true");
};
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (expanded($("more"))) { closeResources(); $("more").focus(); }
  else if (expanded($("menu"))) { closeMenu(); $("menu").focus(); }
});
function outside(e) {
  if (!e.target.closest(".resources")) closeResources();
  if (!e.target.closest("#nav,#menu")) closeMenu();
}
document.addEventListener("focusin",outside);
document.addEventListener("click",e=>{
  outside(e);
  const link=e.target.closest("a");
  if (!link) return;
  closeMenu();
  if (link.hash && link.origin===location.origin && link.pathname===location.pathname) {
    const section=$(link.hash.slice(1));
    if (section) {
      section.tabIndex=-1;
      section.focus({preventScroll:true});
    }
  }
});
mobile.addEventListener("change",closeMenu);
const sections=[...document.querySelectorAll("main > section")];
const anchors=[...document.querySelectorAll("nav a[href^='#']")];
function markSection() {
  const section=sections.filter(s=>s.getBoundingClientRect().top<135).at(-1)||sections[0];
  for (const a of anchors) {
    if (a.hash==="#"+section.id) a.setAttribute("aria-current","location");
    else a.removeAttribute("aria-current");
  }
  $("more").classList.toggle("active",!!$("links").querySelector("[aria-current]"));
}
addEventListener("scroll",markSection,{passive:true});
markSection();
function setTheme(light){
  document.documentElement.classList.toggle("light",light);
  $("theme").setAttribute("aria-label",light?"Switch to dark theme":"Switch to light theme");
}
setTheme(matchMedia("(prefers-color-scheme:light)").matches);
$("theme").onclick=()=>setTheme(!document.documentElement.classList.contains("light"));
let wave="";
for(let i=0;i<320;i++){
  const h=4+(1+Math.sin(i*.27))*(1+Math.cos(i*.094))*(17+9*Math.cos(i*4));
  wave+="M"+(i*5)+" "+(110-h)+"v"+(h*2);
}
$("signal").setAttribute("d",wave);

function download(blob, name) {
  const url=URL.createObjectURL(blob);
  Object.assign(document.createElement("a"),{href:url,download:name}).click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}

let ids=[], revision=0;
function validate(){
  revision++;
  const {ids:found,duplicates,invalid}=checkLinks($("urls").value), lines=[...new Set(invalid)];
  ids=found;
  $("check").textContent=ids.length+" unique · "+duplicates+" duplicates · "+invalid.length+" invalid"+
    (lines.length?"\nSkipped lines "+lines.slice(0,10).join(", ")+(lines.length>10?"…":""):"");
  $("saveLinks").disabled=!ids.length;
}
$("urls").oninput=validate;
$("file").onchange=async e=>{
  const file=e.target.files[0];
  if(!file)return;
  const ticket=++revision;
  e.target.value="";
  try{
    if(!/\.txt$/i.test(file.name)||file.size>100000)throw Error();
    const text=await file.text();
    if(ticket!==revision)return;
    $("urls").value=text;
    validate();
  }catch{
    if(ticket!==revision)return;
    $("urls").value="";
    validate();
    $("check").textContent="Choose a readable UTF-8 TXT file up to 100 KB.";
  }
};
$("saveLinks").onclick=()=>{
  const profile=$("quality").value;
  const lines=["# TranscribAll quality: "+profile,...ids.map(id=>"https://www.youtube.com/watch?v="+id)];
  download(new Blob([lines.join("\r\n")],{type:"text/plain"}),"TranscribAll-"+profile+".txt");
  $("handoff").textContent="In the Windows app open New batch, import this TXT, choose "+
    $("quality").selectedOptions[0].text+" and start. Audio always needs separate permission.";
};

// Small, uncompressed UTF-8 ZIP. Only generated indices become paths.
function archive(files) {
  const encode = text => new TextEncoder().encode(text);
  const u16 = n => [n & 255, n >>> 8 & 255];
  const u32 = n => [...u16(n), ...u16(n >>> 16)];
  const data = [], directory = [];
  for (const [name, text] of files) {
    const filename = encode(name), bytes = encode(text);
    let crc = -1;
    for (const byte of bytes) {
      crc ^= byte;
      for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    const common = [20,0,0,8,0,0,0,0,33,0,...u32(~crc),...u32(bytes.length),...u32(bytes.length),...u16(filename.length),0,0];
    directory.push(80,75,1,2,20,0,...common,0,0,0,0,0,0,0,0,0,0,...u32(data.length),...filename);
    data.push(80,75,3,4,...common,...filename,...bytes);
  }
  const end = [80,75,5,6,0,0,0,0,...u16(files.length),...u16(files.length),...u32(directory.length),...u32(data.length),0,0];
  return new Blob([new Uint8Array([...data,...directory,...end])], {type:"application/zip"});
}


let active=null, outputs=[];
function switchMode(media){
  $("filePanel").hidden=!media;
  $("linkPanel").hidden=media;
  $("linkMode").setAttribute("aria-pressed",String(!media));
  $("fileMode").setAttribute("aria-pressed",String(media));
}
$("linkMode").onclick=()=>switchMode(false);
$("fileMode").onclick=()=>switchMode(true);
for(const link of document.querySelectorAll("[data-mode]"))link.addEventListener("click",()=>{if(!active)switchMode(link.dataset.mode==="file");});
function ready(){
  $("start").disabled=!!active||!$("consent").checked||!$("media").files.length;
  $("cancel").disabled=!active;
  $("progress").hidden=!active;
  for(const id of ["media","lang","device","consent","clear","linkMode"])$(id).disabled=!!active;
}
$("media").onchange=()=>{
  $("consent").checked=false;
  ready();
};
$("consent").onchange=ready;
$("clear").onclick=async()=>{
  try {
    await caches.delete(cacheName);
    $("cache").textContent="Model removed from this browser’s cache.";
  }catch{$("cache").textContent="Cache unavailable. Clear site storage in your browser.";}
};
function report(message,value){
  $("status").textContent=message;
  if(value==null)$("progress").removeAttribute("value");
  else $("progress").value=value;
}
function finish(run,message){
  if(active!==run)return;
  active=null;
  run.worker?.terminate();
  run.abort.abort();
  ready();
  report(message,message.startsWith("Finished")?1:0);
  for(const item of document.querySelectorAll(".entry [data-pending]"))item.textContent="Stopped";
}
$("cancel").onclick=()=>finish(active,"Cancelled. Completed drafts are still available.");
function inspect(file,signal){
  return new Promise((resolve,reject)=>{
    const media=document.createElement("video"),url=URL.createObjectURL(file);
    const timer=setTimeout(()=>done("This file took too long to open."),15000);
    const cancel=()=>done("Cancelled");
    function done(problem){
      clearTimeout(timer);
      signal.removeEventListener("abort",cancel);
      media.onloadedmetadata=media.ondurationchange=media.onerror=null;
      media.removeAttribute("src");
      URL.revokeObjectURL(url);
      if(problem)reject(Error(problem));
      else resolve();
    }
    function measure(){
      // Recordings made in a browser have no length until the player has looked for the end.
      if(media.duration===Infinity)media.currentTime=Number.MAX_SAFE_INTEGER;
      else if(!(media.duration>0))done("This file has no playable audio.");
      else done(media.duration>180?"This recording is longer than three minutes. Use a shorter one or the Windows app.":"");
    }
    media.preload="metadata";
    media.onloadedmetadata=()=>{media.ondurationchange=measure;measure();};
    media.onerror=()=>done("This browser cannot open the file. Try WAV or MP3.");
    signal.addEventListener("abort",cancel,{once:true});
    media.src=url;
  });
}
async function decode(file,signal){
  if(!file.size||file.size>25000000)throw Error("Choose a nonempty file up to 25 MB.");
  await inspect(file,signal);
  signal.throwIfAborted();
  const context=new OfflineAudioContext(1,16000,16000);
  const buffer=await context.decodeAudioData(await file.arrayBuffer());
  if(buffer.duration>180)throw Error("Recording exceeds three minutes.");
  const pcm=new Float32Array(buffer.length);
  for(let n=0;n<buffer.numberOfChannels;n++){
    const channel=buffer.getChannelData(n);
    for(let i=0;i<pcm.length;i++)pcm[i]+=channel[i]/buffer.numberOfChannels;
  }
  return pcm;
}
function recognize(run,samples){
  return new Promise((resolve,reject)=>{
    const signal=run.abort.signal;
    const worker=run.worker??=new Worker(new URL("./recognize.js",import.meta.url),{type:"module"});
    // Every message from the worker is progress. Only a worker that has gone quiet is stopped.
    let timer;
    const wait=()=>{
      clearTimeout(timer);
      timer=setTimeout(()=>fail("Stopped after three minutes without progress. Close other tabs, try CPU mode or use the Windows app."),180000);
    };
    wait();
    const cancel=()=>fail("Cancelled");
    function clean(){clearTimeout(timer);signal.removeEventListener("abort",cancel);}
    function fail(reason){
      clean();
      worker.terminate();
      run.worker=null;
      reject(Error(reason));
    }
    signal.addEventListener("abort",cancel,{once:true});
    worker.onerror=e=>{e.preventDefault();fail("Runtime unavailable. Check memory and browser support, or try CPU mode.");};
    worker.onmessage=({data})=>{
      if(active!==run)return;
      wait();
      if(data.error)return fail(data.error);
      if("saved" in data)$("cache").textContent=data.saved?"Model verified and cached.":"Storage unavailable. Model is in memory for this run.";
      if(data.message)report(data.message,data.value);
      if("text" in data){clean();resolve(data);}
    };
    worker.postMessage({samples,language:$("lang").value,device:$("device").value},[samples.buffer]);
  });
}
const names=new Intl.DisplayNames("en",{type:"language"});
function languageName(code){
  try{return names.of(code);}catch{return code;}
}
const clock=seconds=>Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
function describe({from,to,kind,heard}){
  const range=clock(from)+" to "+clock(to);
  if(kind==="silence")return range+": no speech was recognized, so nothing was written.";
  if(kind==="repeats")return range+": the model got stuck repeating words. Check this passage closely.";
  return range+": this sounds like "+languageName(heard)+", not the language you chose.";
}
$("start").onclick=async()=>{
  const files=[...$("media").files];
  if(active||!$("consent").checked||!files.length)return;
  if(files.length>4)return report("Select no more than four files.",0);
  if(!window.isSecureContext||!window.Worker||!window.WebAssembly||!window.OfflineAudioContext||!crypto.subtle)
    return report("This browser lacks secure worker or audio support. Try a current desktop browser.",0);
  if(navigator.deviceMemory && navigator.deviceMemory<2)return report("This device may have insufficient memory. Use a desktop browser.",0);
  const run=active={abort:new AbortController()};
  ready();
  outputs=[];
  $("zip").disabled=true;
  $("items").replaceChildren();
  $("results").hidden=false;
  const entries=files.map(file=>{
    const box=document.createElement("div"),title=document.createElement("strong"),state=document.createElement("span");
    box.className="entry";
    title.textContent=file.name+" · ";
    state.textContent="Queued";
    state.dataset.pending="";
    box.append(title,state);
    $("items").append(box);
    return {box,state};
  });
  for(const [index,file] of files.entries()){
    const {box,state}=entries[index];
    try{
      state.textContent="Decoding…";
      report("Opening file "+(index+1)+" of "+files.length,null);
      const pcm=await decode(file,run.abort.signal);
      if(active!==run)return;
      state.textContent="Processing…";
      const {text,device,notes,languages}=await recognize(run,pcm);
      if(active!==run)return;
      const remarks=notes.map(describe);
      if(!text)throw Error("No speech recognized. Check the audio track.");
      state.textContent=["Needs review",languages.map(languageName).join(", "),device==="webgpu"?"WebGPU":"CPU"].join(" · ");
      for(const remark of remarks){
        const line=document.createElement("small");
        line.textContent=remark;
        box.append(line);
      }
      const preview=document.createElement("p"),button=document.createElement("button");
      preview.textContent=text;
      const name="Transcript-"+String(index+1).padStart(2,"0")+".txt";
      const source=file.name.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu," ");
      const content=["Experimental browser draft (Whisper Base). Needs review.\nSource: "+source+"\nLanguage: "+
        languages.map(languageName).join(", "),...(remarks.length?[remarks.join("\n")]:[]),text].join("\n\n").replace(/\n/g,"\r\n");
      outputs.push([name,content]);
      button.textContent="Download "+name;
      button.onclick=()=>download(new Blob([content],{type:"text/plain"}),name);
      box.append(preview,button);
      $("zip").disabled=false;
    }catch(e){
      if(active!==run)return;
      state.textContent=e instanceof DOMException?"Could not decode this audio. Try WAV or MP3.":e.message;
    }
    delete state.dataset.pending;
  }
  const failed=files.length-outputs.length;
  finish(run,outputs.length?"Finished · "+outputs.length+(outputs.length===1?" draft":" drafts")+(failed?" · "+failed+" without text":""):
    "No transcript was made. See the reason beside each file.");
};
$("zip").onclick=()=>download(archive(outputs),"TranscribAll-drafts.zip");
ready();
