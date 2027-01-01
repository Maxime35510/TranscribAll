const fs=require('fs'),assert=require('node:assert/strict');
fs.mkdirSync('release/site-tests',{recursive:true});
const out='release/site-tests/';
require('./serve-test.cjs')(async(browser,base)=>{
 let failures=0;
 for(const width of [1440,820,390,320]){
 const p=await browser.newPage({viewport:{width,height:950},reducedMotion:'reduce',colorScheme:'dark'});
 const errors=[],external=[];
 p.on('pageerror',e=>errors.push(e.message));
 p.on('request',r=>{if(!r.url().startsWith(base)&&!r.url().startsWith('blob:'))external.push(r.url())});
 await p.addInitScript({path:require.resolve('axe-core/axe.min.js')});
 await p.goto(base,{waitUntil:'networkidle'});
 for(const theme of ['dark','light']){
 if(theme==='light')await p.click('#theme');
 await p.screenshot({path:out+width+theme+'.png'});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 const v=await p.evaluate(async()=> (await axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21aa","wcag22aa"]}})).violations.map(x=>[x.id,x.nodes.map(n=>n.target)]));
 console.log(width,theme,JSON.stringify(v));
 failures+=v.length;
 }
 if(width<1001){await p.focus('#menu');await p.keyboard.press('Enter');assert.equal(await p.evaluate(()=>document.activeElement.hash),'#overview')}
 await p.focus('#more');await p.keyboard.press('Enter');await p.keyboard.press('Tab');
 assert.equal(await p.evaluate(()=>document.activeElement.hash),'#docs');
 await p.keyboard.press('Escape');assert.equal(await p.evaluate(()=>document.activeElement.id),'more');
 if(width<1001){await p.keyboard.press('Escape');assert.equal(await p.evaluate(()=>document.activeElement.id),'menu');await p.click('#menu')}
 assert(await p.isHidden('#progress'));
 await p.click('.ways a[data-mode="file"]');assert(await p.isVisible('#filePanel'));
 await p.click('.ways a[data-mode="link"]');assert(await p.isVisible('#linkPanel'));
 if(width<1001)await p.click('#menu');
 await p.click('nav a[href="#demo"]');
 await p.waitForSelector('nav a[href="#demo"][aria-current]',{state:'attached'});
 const txt='https://youtu.be/Testing0001?secret=never\nhttps://youtube.com/watch?v=Testing0001\nhttps://evil.test/watch?v=Testing0002\nhttps://youtube.com/shorts/Testing0003';
 await p.fill('#urls',txt);assert.match(await p.innerText('#check'),/2 unique · 1 duplicates · 1 invalid/);
 await p.setInputFiles('#file',{name:'videos.txt',mimeType:'text/plain',buffer:Buffer.from(txt+'\nhttps://www.youtube.com/live/Testing0004')});
 await p.waitForFunction(()=>document.querySelector('#check').textContent.includes('3 unique'));
 await p.selectOption('#quality','high');
 const [dl]=await Promise.all([p.waitForEvent('download'),p.click('#saveLinks')]);
 const list=fs.readFileSync(await dl.path(),'utf8');
 assert(list.startsWith('# TranscribAll quality: high')&&!list.includes('secret')&&list.split('\n').length===4);
 await p.click('#fileMode');
 assert(await p.isDisabled('#start'));
 const media=await p.evaluate(async()=> (await axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21aa","wcag22aa"]}})).violations.map(x=>[x.id,x.nodes.map(n=>n.target)]));
 console.log(width,'media',JSON.stringify(media));failures+=media.length;
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
 await p.screenshot({path:out+width+'media.png'});
 await p.close();
 }
 assert.equal(failures,0);

 // The system theme is respected, and the page explains itself without JavaScript.
 const light=await browser.newPage({colorScheme:'light'});await light.goto(base);
 assert(await light.evaluate(()=>document.documentElement.classList.contains('light')));await light.close();
 const plain=await (await browser.newContext({javaScriptEnabled:false})).newPage();await plain.goto(base);
 assert.match(await plain.innerText('#demo'),/need JavaScript/);await plain.close();

 // The page around the model, with a stand-in worker that answers as the test tells it to.
 const open=async()=>{
  const p=await browser.newPage();
  await p.route('**/recognize.js',r=>r.fulfill({contentType:'application/javascript',body:"self.onmessage=()=>{};new BroadcastChannel('test').onmessage=e=>postMessage(e.data);"}));
  await p.goto(base);await p.click('#fileMode');
  await p.evaluate(()=>{window.channel=new BroadcastChannel('test')});
  return p;
 };
 const wav=(()=>{const b=Buffer.alloc(44+32000);b.write('RIFF');b.writeUInt32LE(36+32000,4);b.write('WAVEfmt ',8);b.writeUInt32LE(16,16);b.writeUInt16LE(1,20);b.writeUInt16LE(1,22);b.writeUInt32LE(16000,24);b.writeUInt32LE(32000,28);b.writeUInt16LE(2,32);b.writeUInt16LE(16,34);b.write('data',36);b.writeUInt32LE(32000,40);return b})();
 const begin=async(p,files)=>{await p.setInputFiles('#media',files);await p.check('#consent');await p.click('#start');await p.waitForFunction(()=>document.querySelector('#items').textContent.includes('Processing'));await p.waitForTimeout(300)};
 const say=(p,data)=>p.evaluate(d=>window.channel.postMessage(d),data);

 const slow=await open();await slow.clock.install();
 await begin(slow,{name:'a.wav',mimeType:'audio/wav',buffer:wav});
 for(let minute=0;minute<12;minute+=2){await slow.clock.fastForward(120000);await say(slow,{message:'Downloading '+minute,value:minute/12});await slow.waitForFunction(m=>document.querySelector('#status').textContent==='Downloading '+m,minute)}
 assert(await slow.isEnabled('#cancel'),'a slow download continues while it makes progress');
 await slow.clock.fastForward(181000);await slow.waitForSelector('#cancel:disabled');
 assert.match(await slow.innerText('#items'),/without progress/);assert.match(await slow.innerText('#status'),/No transcript was made/);await slow.close();

 const names=await open();
 await begin(names,{name:'<img src=x onerror=window.pwned=1>\u202Egnp.wav',mimeType:'audio/wav',buffer:wav});
 await say(names,{text:'<b>Bonjour</b>\nle monde',device:'wasm',languages:['fr'],notes:[{from:25,to:61,kind:'silence'},{from:61,to:80,kind:'repeats'}]});
 await names.waitForSelector('#cancel:disabled');
 const shown=await names.innerText('#items');
 assert.match(shown,/French · CPU/);assert.match(shown,/0:25 to 1:01: no speech/);assert.match(shown,/1:01 to 1:20: the model got stuck/);assert(shown.includes('<b>Bonjour</b>'));
 assert.equal(await names.evaluate(()=>window.pwned??document.querySelectorAll('#items img,#items b').length),0);
 assert.match(await names.innerText('#status'),/Finished · 1 draft$/);
 const [txt]=await Promise.all([names.waitForEvent('download'),names.click('.entry button')]);
 const saved=fs.readFileSync(await txt.path(),'utf8');
 assert.match(saved,/Needs review\.\r\nSource: <img src=x onerror=window\.pwned=1> gnp\.wav\r\nLanguage: French\r\n\r\n0:25/);assert(!/[^\r]\n/.test(saved));
 const [zip]=await Promise.all([names.waitForEvent('download'),names.click('#zip')]);
 const bytes=fs.readFileSync(await zip.path());assert(bytes.includes('Transcript-01.txt')&&bytes.includes('le monde')&&bytes.readUInt32LE(0)===0x04034b50);await names.close();

 // A recording made in the browser has no stated length.
 const voice=await open();
 const webm=await voice.evaluate(async()=>{const c=new AudioContext(),o=c.createOscillator(),d=c.createMediaStreamDestination();o.connect(d);o.start();const m=new MediaRecorder(d.stream),parts=[];m.ondataavailable=e=>parts.push(e.data);m.start(200);await new Promise(r=>setTimeout(r,1200));m.stop();await new Promise(r=>m.onstop=r);return [...new Uint8Array(await new Blob(parts).arrayBuffer())]});
 await begin(voice,{name:'note.webm',mimeType:'audio/webm',buffer:Buffer.from(webm)});await voice.close();
 console.log('Website browser tests passed');
})
