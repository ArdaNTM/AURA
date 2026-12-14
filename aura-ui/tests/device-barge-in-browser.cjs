// Opt-in via tests/browser_fixtures/device_barge_in.py. Real browser, synthetic providers.
const assert=require("node:assert/strict"), {chromium}=require(process.env.PW);
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME,args:["--disable-dev-shm-usage","--disable-gpu",
 "--autoplay-policy=no-user-gesture-required","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
 "--use-file-for-fake-audio-capture="+process.env.WAV]});
 try {
 const p=await b.newPage({ignoreHTTPSErrors:true, permissions:["microphone"]});
 p.setDefaultTimeout(7500);
 await p.addInitScript(()=>{
  window.media=[]; const play=HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play=function(...a){this.addEventListener("playing",()=>window.media.push(this),{once:true});return play.apply(this,a)};
 });
 const posts=[];
 p.on("request",r=>{if(r.method()==="POST"&&!r.url().endsWith("status"))posts.push(new URL(r.url()).pathname)});
 await p.goto(process.env.URL+"/cihaz");
 await p.getByLabel("Bu cihazın sohbet anahtarı").fill("aura-web-"+"a".repeat(43));
 await p.getByRole("checkbox",{name:/^Yeni yanıtları sesli oku/}).check();
 await p.getByRole("checkbox",{name:/Bas-konuşta tamamlanan/}).check();
 await p.getByText("WAV kaydını yazıya çevir",{exact:true}).click();
 await p.getByRole("checkbox",{name:/^Tek adımda sesli sohbet/}).check();
 let option=p.getByRole("checkbox",{name:/Yeni bas-konuşta önceki/});
 assert.equal(await option.isChecked(),false);
 await option.check();
 const held=p.getByRole("button",{name:"Basılı tut ve konuş"});
 async function press(){await held.scrollIntoViewIfNeeded();const v=await held.boundingBox(); assert.ok(v); await p.mouse.move(v.x+v.width/2,v.y+v.height/2);await p.mouse.down();
  await p.getByText("Mikrofon açık. Düğmenin üzerinde bıraktığında kayıt yerel sohbete gönderilecek.").waitFor();
 }
 await press(); await p.waitForTimeout(600); await p.mouse.up();
 await p.waitForFunction(()=>window.media.length===1&&!window.media[0].paused);
 assert.equal(await p.getByRole("button",{name:"Yanıtı durdur",exact:true}).isEnabled(),true);
 const before=posts.slice();
 await press();
 await p.waitForFunction(()=>window.media.length===1&&window.media[0].paused);
 assert.deepEqual(posts,before);
 await p.getByText("Yanıt kesildi.",{exact:true}).waitFor();
 await p.mouse.move(2,2); await p.mouse.up();
 await p.waitForTimeout(200);
 assert.deepEqual(posts,before);
 await press(); await p.waitForTimeout(600); await p.mouse.up();
 await p.getByText("AURA: Yeni yanıt tamamlandı.",{exact:true}).waitFor();
 assert.equal(posts.filter(v=>v==="/chat/reply").length,2);
 assert.equal(posts.filter(v=>v==="/chat/voice/transcribe").length,2);
 await p.waitForTimeout(6500);
 assert.equal(await p.getByText(/Geç gelen eski metin/).count(),0);
 console.log("Chromium: held new mic during active first stream and playing PCM, paused old audio, outside release disclosed nothing, valid next turn sent once, delayed old data not rendered.");
 }finally{await b.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
