/* Offline live development status. All project content is rendered as text nodes. */
(() => {
  "use strict";
  const {h, api, t, fmt, S} = window.AAI;
  Object.assign(window.I18N.en, {
    dp_title:"Live development progress", dp_done:"Done", dp_doing:"In progress", dp_todo:"Pending",
    dp_plan:"Current project source plan (agent-reported)", dp_plan_missing:"No valid development plan saved yet. Waiting for the agent to create or update it.",
    dp_scope:"Source plan completion is not proof of a successful build.", dp_verification:"Build verification",
    dp_unverified:"Unverified", dp_passed:"Passed", dp_failed:"Failed", dp_pending:"Pending",
    dp_mode:"Execution mode", dp_source:"Source-only · no compile/test", dp_local:"Local build", dp_unknown:"Not recorded",
    dp_activity:"Current activity", dp_last_tool:"Last tool", dp_step:"Agent step", dp_model_wait:"Waiting for local AI model", dp_tool_running:"Executing tool",
    dp_verifying:"Running verification", dp_waiting:"Waiting for execution", dp_plan_pending:"Unfinished plan items remain", dp_source_recovery:"Resuming source generation with clean context", dp_source_planning:"Planning source files", dp_source_generating:"Generating assigned source file", dp_structured_files:"Source files saved or reviewed", dp_source_focus:"Refocusing on pending source", dp_source_saved:"Distinct source files saved since upgrade", dp_recent_files:"Recently saved source files", dp_action:"Action selected", dp_observation:"Tool result recorded",
    dp_build_preflight:"Checking prerequisites", dp_development_performance:"Model reply received", dp_invalid_reply:"Repairing model reply",
    dp_strategy_change:"Changing strategy", dp_llm_error:"Model error", dp_succeeded:"Task succeeded", dp_failed_phase:"Task failed",
    dp_calls:"Model calls", dp_tokens:"Prompt tokens", dp_model_time:"Model time", dp_tool_time:"Tool time",
    dp_last_event:"Last activity", dp_checkpoint:"Saved checkpoint", dp_open:"Open task", dp_refresh_error:"Progress temporarily unavailable. Refreshing automatically.",
    dp_no_task:"No development task for this project", dp_paused:"Paused", dp_cancelled:"Cancelled",
    dp_blocked:"Blocked", dp_later:"Left for a person", dp_queued:"Queued", dp_requested:"Stopping or pausing safely"
  });
  Object.assign(window.I18N.ar, {
    dp_title:"تقدم التطوير المباشر", dp_done:"تم", dp_doing:"قيد التنفيذ", dp_todo:"متبقي",
    dp_plan:"خطة شيفرة المشروع الحالية كما أبلغ عنها الوكيل", dp_plan_missing:"لا توجد خطة تطوير صالحة محفوظة بعد. بانتظار الوكيل.",
    dp_scope:"اكتمال خطة الشيفرة لا يثبت نجاح البناء.", dp_verification:"التحقق من البناء",
    dp_unverified:"غير متحقق", dp_passed:"ناجح", dp_failed:"فشل", dp_pending:"معلق",
    dp_mode:"وضع التنفيذ", dp_source:"الشيفرة فقط · دون بناء أو اختبار", dp_local:"بناء محلي", dp_unknown:"غير مسجل",
    dp_activity:"النشاط الحالي", dp_last_tool:"آخر أداة", dp_step:"خطوة الوكيل", dp_model_wait:"بانتظار نموذج الذكاء الاصطناعي المحلي", dp_tool_running:"تنفيذ الأداة",
    dp_verifying:"التحقق جارٍ", dp_waiting:"بانتظار التنفيذ", dp_plan_pending:"توجد عناصر خطة غير مكتملة", dp_source_recovery:"استئناف توليد الشيفرة بسياق نظيف", dp_source_planning:"تخطيط ملفات الشيفرة", dp_source_generating:"توليد ملف الشيفرة المحدد", dp_structured_files:"ملفات الشيفرة المحفوظة أو المراجعة", dp_source_focus:"التركيز على الشيفرة المتبقية", dp_source_saved:"ملفات الشيفرة المحفوظة منذ التحديث", dp_recent_files:"ملفات الشيفرة المحفوظة مؤخراً", dp_action:"تم تحديد الإجراء", dp_observation:"تم تسجيل نتيجة الأداة",
    dp_build_preflight:"فحص المتطلبات", dp_development_performance:"تم استلام رد النموذج", dp_invalid_reply:"إصلاح رد النموذج",
    dp_strategy_change:"تغيير الاستراتيجية", dp_llm_error:"خطأ النموذج", dp_succeeded:"نجحت المهمة", dp_failed_phase:"فشلت المهمة",
    dp_calls:"طلبات النموذج", dp_tokens:"رموز الإدخال", dp_model_time:"وقت النموذج", dp_tool_time:"وقت الأدوات",
    dp_last_event:"آخر نشاط", dp_checkpoint:"نقطة الاستعادة", dp_open:"فتح المهمة", dp_refresh_error:"التقدم غير متاح مؤقتاً. سيتم التحديث تلقائياً.",
    dp_no_task:"لا توجد مهمة تطوير لهذا المشروع", dp_paused:"متوقف مؤقتاً", dp_cancelled:"ملغى",
    dp_blocked:"محظور", dp_later:"متروك لشخص", dp_queued:"في الانتظار", dp_requested:"جارٍ الإيقاف الآمن"
  });
  const count = n => n === null || n === undefined ? "—" : Number(n).toLocaleString(S.lang === "ar" ? "ar-AE" : "en-GB");
  const seconds = n => n === null || n === undefined ? "—" : Number(n).toFixed(1)+" s";
  function phase(d) {
    if (d.status.endsWith("_requested")) return t("dp_requested");
    if (d.status !== "running") return t("dp_" + (d.status === "failed" ? "failed_phase" : d.status));
    return t("dp_" + (d.phase === "failed" ? "failed_phase" : d.phase));
  }
  function render(el,d) {
    if (!d.task_id) {
      el.replaceChildren(h("p",{class:"muted"},t("dp_no_task")));
      return;
    }
    const oldDetails=el.querySelector("details"), expanded=oldDetails?oldDetails.open:true;
    const mode=d.mode==="source-only"?t("dp_source"):d.mode==="local"?t("dp_local"):t("dp_unknown");
    const heading=h("div",{class:"dp-heading"},
      h("div",{},h("h3",{},t("dp_title")," · #"+d.task_id),h("p",{class:"muted dp-note"},mode)),
      h("a",{class:"btn small",href:"#/workflow/"+d.task_id,testid:"dp-open-task"},t("dp_open")));
    const summary=h("div",{class:"dp-metrics"},
      ...["done","doing","todo"].concat(["blocked","later"].filter(s=>d.counts[s])).map(s=>h("div",{class:"dp-metric dp-"+s,testid:"dp-count-"+s},
        h("b",{dir:"ltr"},count(d.counts[s])),h("span",{},t("dp_"+s)))),
      h("div",{class:"dp-metric",testid:"dp-verification"},h("b",{class:"dp-verify-"+d.verification},t("dp_"+d.verification)),h("span",{},t("dp_verification"))));
    const activity=h("div",{class:"dp-activity",testid:"dp-activity"},
      h("div",{},h("b",{},t("dp_activity")),h("div",{},phase(d))),
      h("div",{class:"dp-target",dir:"auto"},(d.action&&d.status==="running")?t("dp_last_tool")+": "+d.action+(d.target?" · "+d.target:""):""),
      h("div",{class:"muted small"},t("dp_step")+": "+count(d.step)+(d.step_limit?" / "+count(d.step_limit):""),
        " · "+t("dp_checkpoint")+": "+count(d.checkpoint.step)," · "+t("dp_last_event")+": "+(d.last_event_at?fmt(d.last_event_at):"—")));
    const groups=["blocked","doing","todo","later","done"].filter(s=>d.plan.some(p=>p.status===s)).map(s=>
      h("section",{},h("h4",{},t("dp_"+s)),h("ul",{},d.plan.filter(p=>p.status===s).map((p,i)=>
        h("li",{class:"dp-item dp-"+s,testid:"dp-"+s+"-"+i},
          h("span",{class:"dp-dot"},s==="done"?"✓":s==="doing"?"◉":s==="blocked"?"✕":"○"),h("span",{dir:"auto"},p.id+" · "+p.title))))));
    const details=h("details",{open:expanded,testid:"dp-plan-details"},h("summary",{},t("dp_plan")," · ",count(d.total)),
      d.plan.length?h("div",{class:"dp-plan"},...groups):h("p",{class:"muted"},t("dp_plan_missing")));
    const footer=h("div",{class:"dp-telemetry muted small",testid:"dp-telemetry"},
      t("dp_calls")+": "+count(d.metrics.calls)," · "+t("dp_tokens")+": "+count(d.metrics.prompt_tokens),
      " · "+t("dp_model_time")+": "+seconds(d.metrics.model_seconds)," · "+t("dp_tool_time")+": "+seconds(d.metrics.tool_seconds));
    const progress=d.percent===null?null:h("div",{class:"dp-progress"},
      h("div",{class:"dp-heading"},h("span",{},t("dp_plan")),h("b",{dir:"ltr",testid:"dp-percent"},d.percent+"%")),
      h("progress",{value:d.percent,max:100,"aria-label":t("dp_plan"),testid:"dp-progress-bar"}));
    const writes=d.source_writes||{count:0,last_paths:[]};
    const saved=h("div",{class:"dp-activity",testid:"dp-saved-source"},
      h("b",{},t("dp_source_saved")+": "+count(writes.count)),
      ...(d.structured_files && d.structured_files.total!==null && d.structured_files.total!==undefined?
        [h("div",{class:"muted small",testid:"dp-structured-files"},t("dp_structured_files")+": "+count(d.structured_files.processed)+" / "+count(d.structured_files.total))]:[]),
      ...(writes.last_paths.length?[h("div",{class:"muted small"},t("dp_recent_files")),
        h("ul",{class:"ws-list"},writes.last_paths.map(p=>h("li",{dir:"auto"},p)))]:[]));
    el.replaceChildren(heading,summary,...(progress?[progress]:[]),h("p",{class:"muted small"},t("dp_scope")),activity,
      ...(d.error?[h("p",{class:"error",dir:"auto"},d.error)]:[]),saved,details,footer);
  }
  function panel(path) {
    const el=h("div",{class:"card development-progress",testid:"development-progress"},h("p",{class:"muted"},t("dp_waiting")));
    let busy=false,last="";
    const update=async()=>{
      if(busy)return;
      busy=true;
      try{
        const d=await api("GET",path), sig=JSON.stringify(d);
        if(sig!==last){render(el,d);last=sig;}
      }catch(e){
        if(last!=="error"){el.replaceChildren(h("p",{class:"muted"},t("dp_refresh_error")));last="error";}
      }finally{busy=false;}
    };
    return {el,update};
  }
  window.AAI.developmentProgress={panel,render};
})();
