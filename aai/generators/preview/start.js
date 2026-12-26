/* Waits for the draft from the designer, then starts the application with it. */
(() => {
  "use strict";
  const tell = (message) => parent.postMessage(message, "*");
  window.addEventListener("error", (e) => tell({ preview: "failed", message: String(e.message) }));
  window.addEventListener("unhandledrejection", (e) => tell({ preview: "failed", message: String(e.reason && e.reason.message) }));
  window.addEventListener("message", (e) => {
    if (e.source !== parent || !e.data || e.data.preview !== "draft" || window.PREVIEW) return;
    window.PREVIEW = e.data;
    // A closed frame has no storage of its own, and no windows of the browser may open.
    const kept = new Map([["language", e.data.language], ["theme", e.data.theme]]);
    Object.defineProperty(window, "localStorage", { value: { getItem: (k) => kept.get(k) || null, setItem: (k, v) => { kept.set(k, String(v)); tell({ preview: "choice", key: k, value: String(v) }); } } });
    window.confirm = () => true; window.print = () => {};
    const style = document.createElement("style"); style.textContent = e.data.css; document.head.prepend(style);
    const app = document.createElement("script"); app.src = "app.js"; app.onload = () => tell({ preview: "ready" }); document.body.append(app);
  });
  tell({ preview: "waiting" });
})();
