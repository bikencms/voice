(()=>{
const voice=q('#voice'),toggle=q('#talk'),speed=q('#speed'),heard=q('#heard'),audio=new Audio();
const sayStatus=t=>heard.textContent=t;
let enabled=false,worker,busy=false,last='',generation=0,serial=0,volume,source;
const online=!localFile;
function voices(){
 const pref=voice.value||localStorage.cineVoice;
 voice.replaceChildren();
 if(online)for(const [id,name] of [['HoaiMy','Hoài My · AI nữ'],['NamMinh','Nam Minh · AI nam']])voice.add(new Option(name,id));
 for(const x of speechSynthesis.getVoices().filter(x=>/^vi/i.test(x.lang)))voice.add(new Option(x.name,x.voiceURI));
 if([...voice.options].some(o=>o.value===pref))voice.value=pref;
}
voices();speechSynthesis.onvoiceschanged=voices;
q('#info').textContent='Đọc chữ tiếng Việt trong hình. '+(online?'Giọng AI gửi phần chữ cho Microsoft để tạo âm thanh.':'Mở XemPhim.cmd để dùng giọng AI Hoài My và Nam Minh. Ở đây dùng giọng trình duyệt.');
speed.value=localStorage.cineRate||1.2;
speed.oninput=()=>{localStorage.cineRate=speed.value;q('#rate').value=speed.value+'×'};speed.oninput();
function restore(){if(volume!==undefined){v.volume=volume;volume=undefined}}
function stop(){
 serial++;audio.pause();speechSynthesis.cancel();restore();
 if(source){URL.revokeObjectURL(source);source=null}
}
function reset(){generation++;last='';stop()}
voice.onchange=()=>{localStorage.cineVoice=voice.value;reset()};
let request=0;
async function speak(text,fallback=false){
 const ticket=++request,epoch=generation;
 let id=serial;
 function duck(){if(id===serial&&volume===undefined){volume=v.volume;v.volume*=.24}}
 function done(){if(id===serial)restore()}
 try{
 if(!voice.value)throw Error();
 if(!fallback&&['HoaiMy','NamMinh'].includes(voice.value)){
 const res=await fetch('/api/speech',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({voice:voice.value,text}),signal:AbortSignal.timeout(3500)});
 if(!res.ok)throw Error();
 const blob=await res.blob();if(epoch!==generation||ticket!==request)return;
 stop();id=serial;
 audio.src=source=URL.createObjectURL(blob);audio.playbackRate=+speed.value;
 audio.onended=done;audio.onerror=done;audio.onplaying=duck;await audio.play()
 }else{
 stop();id=serial;
 const u=new SpeechSynthesisUtterance(text);u.lang='vi-VN';u.rate=+speed.value;
 u.voice=speechSynthesis.getVoices().find(x=>fallback?/^vi/i.test(x.lang):x.voiceURI===voice.value)||null;
 u.onstart=duck;u.onend=done;u.onerror=()=>{done();if(id===serial)sayStatus('Không đọc được. Hãy thử giọng khác.')};speechSynthesis.speak(u)
 }
 }catch{if(epoch!==generation||ticket!==request)return;
 if(!fallback&&voice.value&&online){sayStatus('Dùng giọng dự phòng · '+text);return speak(text,true)}
 restore();sayStatus('Không phát được giọng này. Kiểm tra kết nối hoặc chọn giọng khác.')}
}
q('#sample').onclick=()=>{if(!v.paused)v.pause();setTimeout(()=>speak('Xin chào, đây là giọng thuyết minh bạn đã chọn.'),100)};
for(const event of ['pause','seeking','emptied','waiting'])v.addEventListener(event,reset);
toggle.onclick=async()=>{
 enabled=!enabled;reset();toggle.classList.toggle('active',enabled);toggle.setAttribute('aria-pressed',enabled);
 toggle.textContent=enabled?'Tắt thuyết minh':'Bật thuyết minh';
 if(!enabled){sayStatus('');return}
 if(!worker){
 sayStatus('Đang tải bộ nhận dạng tiếng Việt…');toggle.disabled=true;
 try{
 worker=await Tesseract.createWorker('vie',1,{workerPath:'https://cdn.jsdelivr.net/npm/tesseract.js@6.0.1/dist/worker.min.js',langPath:'https://cdn.jsdelivr.net/npm/@tesseract.js-data/vie@1.0.0/4.0.0_best_int'});
 await worker.setParameters({tessedit_pageseg_mode:'6'})
 }catch{toggle.disabled=false;toggle.click();sayStatus('Không tải được bộ nhận dạng. Kiểm tra Internet.');return}
 toggle.disabled=false
 }
 sayStatus('Sẵn sàng · Phát phim để đọc phụ đề.')
};
const canvas=document.createElement('canvas');canvas.width=1600;canvas.height=152;
const ctx=canvas.getContext('2d',{willReadFrequently:true});
setInterval(async()=>{
 if(!enabled||!worker||busy||v.paused||v.seeking||v.readyState<2)return;
 busy=true;const id=generation;
 try{
 ctx.drawImage(v,0,v.videoHeight*.797,v.videoWidth,v.videoHeight*.18,0,0,1600,152);
 const frame=ctx.getImageData(0,0,1600,152),d=frame.data;
 let white=0;
 for(let i=0;i<d.length;i+=4){
 const isWhite=Math.min(d[i],d[i+1],d[i+2])>217;
 if(isWhite)white++;
 d[i]=d[i+1]=d[i+2]=isWhite?0:255
 }
 if(white<270){last='';return}
 ctx.putImageData(frame,0,0);
 const {data}=await worker.recognize(canvas);
 if(id!==generation)return;
 const text=data.text.replace(/\s+/g,' ').trim();
 const key=t=>t.replace(/[đĐ]/g,'d').normalize('NFD').replace(/\p{M}|[^a-zA-Z0-9]/gu,'').toLowerCase();
 if(data.confidence<45||text.length<2||key(text)===key(last))return;
 last=text;sayStatus(text);speak(text)
 }catch{if(enabled)toggle.click();sayStatus('Không thể đọc chữ trên khung hình này.')}
 finally{busy=false}
},450)
})();

