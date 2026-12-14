(()=>{
const voice=q('#voice'),toggle=q('#talk'),speed=q('#speed'),heard=q('#heard'),audio=new Audio();
const sayStatus=t=>heard.textContent=t;
let enabled=false,worker,busy=false,last='',generation=0,serial=0,volume,source,ocrBlocked=false;
let lastFrame=-1,retryAfter=0;
const synth=window.speechSynthesis;
const browserVoices=()=>synth?.getVoices()||[];
function preference(key,value){
 try{
  if(value!==undefined)localStorage.setItem(key,value);
  return localStorage.getItem(key);
 }catch{return null}
}
const online=!localFile;
function voices(){
 const pref=preference('cineVoice')||voice.value||(online?'NamMinh':'');
 voice.replaceChildren();
 if(online)for(const [id,name] of [['HoaiMy','Hoài My · AI nữ'],['NamMinh','Nam Minh · AI nam']])voice.add(new Option(name,id));
 for(const x of browserVoices().filter(x=>/^vi/i.test(x.lang)))voice.add(new Option(x.name,x.voiceURI));
 if([...voice.options].some(o=>o.value===pref))voice.value=pref;
}
voices();if(synth)synth.onvoiceschanged=voices;
q('#info').textContent='Đọc phụ đề đang bật hoặc nhận dạng chữ tiếng Việt trong hình. '+(online?'Giọng AI gửi phần chữ cho Microsoft để tạo âm thanh.':'Chế độ mở tệp dùng giọng đọc của trình duyệt.');
if(!online&&!synth){
 toggle.disabled=true;
 q('#sample').disabled=true;
 sayStatus('Trình duyệt thiếu giọng đọc. Hãy mở trang CineVoice qua máy chủ để dùng giọng AI.');
}
speed.value=preference('cineRate')||1.2;
speed.oninput=()=>{preference('cineRate',speed.value);q('#rate').value=speed.value+'×'};speed.oninput();
function restore(){if(volume!==undefined){v.volume=volume;volume=undefined}}
function stop(){
 serial++;audio.pause();synth?.cancel();restore();
 if(source){URL.revokeObjectURL(source);source=null}
}
function reset(){generation++;last='';lastFrame=-1;retryAfter=0;stop()}
voice.onchange=()=>{preference('cineVoice',voice.value);reset()};
let request=0;
async function speak(text,fallback=false){
 const ticket=++request,epoch=generation;
 let id=serial;
 function duck(){if(id===serial&&volume===undefined){volume=v.volume;v.volume*=.24}}
 function done(){if(id===serial)restore()}
 try{
 if(!voice.value)throw Error();
 if(!fallback&&['HoaiMy','NamMinh'].includes(voice.value)){
 const controller=new AbortController();
 const timeout=setTimeout(()=>controller.abort(),10000);
 const blob=await (async()=>{
  try{
   const res=await fetch('/api/speech',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({voice:voice.value,text}),signal:controller.signal});
   if(!res.ok)throw Error();
   return await res.blob();
  }finally{clearTimeout(timeout)}
 })();
 if(epoch!==generation||ticket!==request)return;
 stop();id=serial;
 audio.src=source=URL.createObjectURL(blob);audio.playbackRate=+speed.value;
 audio.onended=done;audio.onerror=done;audio.onplaying=duck;await audio.play()
 }else{
 if(!synth)throw Error();
 stop();id=serial;
 const u=new SpeechSynthesisUtterance(text);u.lang='vi-VN';u.rate=+speed.value;
 u.voice=browserVoices().find(x=>fallback?/^vi/i.test(x.lang):x.voiceURI===voice.value)||null;
 u.onstart=duck;u.onend=done;u.onerror=()=>{done();if(id===serial)sayStatus('Không đọc được. Hãy thử giọng khác.')};synth.speak(u)
 }
 }catch(error){if(epoch!==generation||ticket!==request)return;
 if(error.name==='NotAllowedError'){
  last='';retryAfter=Date.now()+2000;
  sayStatus('Nhấn ▶ trên video để cho phép phát giọng thuyết minh.');
  return;
 }
 if(!fallback&&synth&&voice.value&&online){sayStatus('Dùng giọng dự phòng · '+text);return speak(text,true)}
 last='';retryAfter=Date.now()+2000;
 restore();sayStatus('Không phát được giọng này. Kiểm tra kết nối hoặc chọn giọng khác.')}
}
q('#sample').onclick=()=>{if(!v.paused)v.pause();setTimeout(()=>speak('Xin chào, đây là giọng thuyết minh bạn đã chọn.'),100)};
for(const event of ['pause','seeking','emptied'])v.addEventListener(event,reset);
v.addEventListener('emptied',()=>{
 ocrBlocked=false;
 canvas.height=0; // Reset the canvas origin after a source change.
 if(enabled)sayStatus('Phát phim để đọc phụ đề.');
});
toggle.onclick=()=>{
 enabled=!enabled;reset();toggle.classList.toggle('active',enabled);toggle.setAttribute('aria-pressed',enabled);
 toggle.textContent=enabled?'Tắt thuyết minh':'Bật thuyết minh';
 ocrBlocked=false;
 sayStatus(enabled?'Phát phim để đọc phụ đề.':'');
};
const canvas=document.createElement('canvas');canvas.width=1280;canvas.height=0;
const ctx=canvas.getContext('2d',{willReadFrequently:true});
const key=t=>t.toLocaleLowerCase('vi').normalize('NFC').replace(/[^\p{L}\p{N}]/gu,'');
function readText(text){
 text=text.replace(/\s+/g,' ').trim();
 if(!text){last='';return}
 if(key(text)===key(last)||Date.now()<retryAfter)return;
 last=text;sayStatus(text);speak(text)
}
function selectedTrack(){
 return Array.from(v.textTracks||[]).find(track=>track.mode==='showing'&&['subtitles','captions'].includes(track.kind));
}
async function readFrame(){
 if(!enabled||v.dataset.dubbed==='yes'||v.paused||v.seeking||v.readyState<2)return;
 const track=selectedTrack();
 if(track){
  readText(Array.from(track.activeCues||[],cue=>cue.getCueAsHTML?cue.getCueAsHTML().textContent:cue.text||'').join(' '));
  return;
 }
 if(busy||ocrBlocked||!v.videoWidth||v.currentTime===lastFrame)return;
 lastFrame=v.currentTime;
 busy=true;const id=generation;
 try{
 // Keep the complete lower part of the frame, including both lines of a subtitle.
 const top=Math.floor(v.videoHeight*.60),cropHeight=v.videoHeight-top;
 const height=Math.max(1,Math.round(cropHeight*canvas.width/v.videoWidth));
 if(canvas.height!==height)canvas.height=height;
 ctx.drawImage(v,0,top,v.videoWidth,cropHeight,0,0,canvas.width,height);
 const frame=ctx.getImageData(0,0,canvas.width,height),d=frame.data;
 let bright=0;
 for(let i=0;i<d.length;i+=4){
  const r=d[i],g=d[i+1],b=d[i+2];
  const white=Math.min(r,g,b)>=175;
  const yellow=r>=185&&g>=155&&b+30<g;
  if(white||yellow)bright++;
  d[i]=d[i+1]=d[i+2]=white||yellow?0:255;
 }
 if(bright<128){
  if(!last)sayStatus('Đang tìm phụ đề tiếng Việt trong video…');
  return;
 }
 ctx.putImageData(frame,0,0);
 if(!worker){
  sayStatus('Đang tải bộ nhận dạng tiếng Việt…');
  const nextWorker=await Tesseract.createWorker('vie',1,{
   workerPath:'https://cdn.jsdelivr.net/npm/tesseract.js@6.0.1/dist/worker.min.js',
   langPath:'https://cdn.jsdelivr.net/npm/@tesseract.js-data/vie@1.0.0/4.0.0_best_int'
  });
  try{await nextWorker.setParameters({tessedit_pageseg_mode:'11'})}
  catch(error){await nextWorker.terminate();throw error}
  worker=nextWorker;
 }
 if(id!==generation||selectedTrack())return;
 const {data}=await worker.recognize(canvas);
 if(id!==generation||selectedTrack())return;
 if(data.confidence>=45&&key(data.text).length>=2)readText(data.text);
 else if(!last)sayStatus('Đang tìm phụ đề tiếng Việt trong video…');
 }catch(e){
 if(id!==generation)return;
 ocrBlocked=true;
 sayStatus(e.name==='SecurityError'
  ?'Nguồn video chặn đọc khung hình (CORS). Hãy chọn nguồn khác hoặc bật phụ đề có sẵn.'
  :'Không nhận dạng được phụ đề trên khung hình này. Hãy kiểm tra kết nối rồi bật lại thuyết minh.');
 }finally{busy=false}
}
v.addEventListener('seeked',readFrame);
v.addEventListener('playing',readFrame);
setInterval(readFrame,450);
if(!toggle.disabled&&preference('cinevoice-web-auto')!=='off'){
 toggle.click();
}
toggle.addEventListener('click',()=>preference('cinevoice-web-auto',enabled?'on':'off'));
})();
