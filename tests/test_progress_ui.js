const fs=require("fs"),vm=require("vm"),assert=require("assert"),path=require("path");
class El{
 constructor(tag,attrs,...kids){this.tag=tag;this.attrs=attrs||{};this.kids=kids.flat();this.open=!!this.attrs.open;}
 replaceChildren(...kids){this.kids=kids.flat();}
 querySelector(tag){return this.find(e=>e.tag===tag);}
 find(fn){for(const k of this.kids){if(k instanceof El){if(fn(k))return k;const x=k.find(fn);if(x)return x;}}return null;}
 get textContent(){return this.kids.map(k=>k instanceof El?k.textContent:String(k??"")).join("");}
}
const h=(tag,attrs,...kids)=>new El(tag,attrs,...kids);
const I18N={en:{},ar:{}},S={lang:"en"};
let d={task_id:28,project_id:1,status:"running",mode:"source-only",plan:[{id:"1",title:"Backend",status:"done"},{id:"2",title:"Angular",status:"doing"},{id:"3",title:"Tests",status:"todo"}],counts:{done:1,doing:1,todo:1},total:3,percent:33,phase:"model_wait",action:"write_file",target:"pom.xml",last_event_at:"now",checkpoint:{step:1},step:2,step_limit:40,metrics:{calls:1,prompt_tokens:100,model_seconds:30,tool_seconds:0.1},verification:"unverified",error:"",source_writes:{count:1,last_paths:["src/App.java"]},structured_files:{processed:1,total:3}};
let calls=0;
const AAI={h,S,t:k=>I18N[S.lang][k]||k,fmt:s=>s,api:async()=>{calls++;return d;}};
const window={AAI,I18N};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../aai/web/static/development_progress.js"),"utf8"),{window});
(async()=>{
const p=AAI.developmentProgress.panel("/api/tasks/28/development-progress");
await Promise.all([p.update(),p.update()]);assert.equal(calls,1);
const find=id=>p.el.find(e=>e.attrs.testid===id);
assert.equal(find("dp-percent").textContent,"33%");
assert(find("dp-verification").textContent.includes("Unverified"));
assert(find("dp-doing-0").textContent.includes("Angular"));
assert(find("dp-todo-0").textContent.includes("Tests"));
assert(find("dp-done-0").textContent.includes("Backend"));
assert(find("dp-saved-source").textContent.includes("src/App.java"));
assert(find("dp-structured-files").textContent.includes("1 / 3"));
d={...d,percent:67,counts:{done:2,doing:0,todo:1}};
await p.update();assert.equal(find("dp-percent").textContent,"67%");
S.lang="ar";AAI.developmentProgress.render(p.el,d);assert(p.el.textContent.includes("تقدم التطوير المباشر"));
console.log("UI render test passed: counts, labels, progress, single-flight refresh and Arabic.");
})().catch(e=>{console.error(e);process.exitCode=1;});
