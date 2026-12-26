// A single same-document entry lets Back dismiss transient UI without adding
// a browser entry for every dialog, filter and form change.
export function studioNavigation({get, notify, busy}) {
  let current, restoring, resize, timer, leaving = false;
  const trail = [], dialogs = [];
  const guard = "comfyStudioBack";
  function arm() {
    if (!history.state?.[guard]) history.pushState({...history.state, [guard]: true}, "");
  }
  function track(dialog) {
    const index = dialogs.indexOf(dialog);
    if (index >= 0) dialogs.splice(index, 1);
    if (dialog.open) dialogs.push(dialog);
  }
  new MutationObserver(records => {
    for (const {target} of records) if (target.tagName === "DIALOG") track(target);
  }).observe(document.body, {subtree: true, attributes: true, attributeFilter: ["open"]});

  function stopScroll() {
    resize?.disconnect();
    clearTimeout(timer);
  }
  function restoreScroll(y) {
    const move = () => {
      window.scrollTo({top: y, behavior: "instant"});
      if (Math.abs(scrollY - y) < 2) stopScroll();
    };
    resize = new ResizeObserver(move);
    resize.observe(document.body);
    timer = setTimeout(stopScroll, 1800);
    move();
  }
  for (const type of ["pointerdown", "wheel", "touchstart", "keydown"]) {
    window.addEventListener(type, stopScroll, {passive: true});
  }
  function visit(id, tab) {
    if (!current) history.scrollRestoration = "manual";
    arm();
    const workflow = tab?.dataset.name;
    const same = entry => entry?.id === id && (workflow ? workflow === entry.workflow : entry.tab === tab);
    if (same(current)) return;
    stopScroll();
    const previous = trail.at(-1);
    const returning = same(previous) && (restoring === previous || current?.id === "image-task-copy");
    if (returning) trail.pop();
    else if (current && current.id !== "image-task-copy") {
      trail.push({...current, y: scrollY});
      if (trail.length > 80) trail.shift();
    }
    current = {id, tab, workflow};
    if (returning && restoring && id !== "image-task-copy") {
      requestAnimationFrame(() => { if (same(current)) restoreScroll(previous.y); });
    }
    restoring = undefined;
  }
  window.addEventListener("popstate", event => {
    if (!current || event.state?.[guard]) return;
    if (leaving) {
      leaving = false;
      return;
    }
    arm();
    const dialog = dialogs.filter(d => d.isConnected && d.open).at(-1) ?? document.querySelector("dialog[open]");
    if (dialog) {
      if (dialog.requestClose) dialog.requestClose();
      else if (dialog.dispatchEvent(new Event("cancel", {cancelable:true}))) dialog.close();
      return;
    }
    if (!get("management-backdrop").hidden) return get("management-backdrop").click();
    const menu = get("gallery-menu");
    if (!get("gallery-workspace").hidden && menu.open && matchMedia("(max-width: 1000px)").matches) {
      menu.open = false;
      return;
    }
    if (busy()) return notify("正在处理，请稍后返回。");
    if (current.id === "image-task-copy") return get("copy-return").click();
    const target = trail.at(-1);
    if (!target) {
      if (window.confirm("已回到工作台首页，离开工作台？")) {
        if (history.length > 2) history.go(-2);
        else {
          // A new tab has no preceding URL. Release the guard for native Back.
          leaving = true;
          history.back();
          notify("再次返回即可退出。");
        }
      }
      return;
    }
    const tab = target.workflow ? [...get("workflow-list").children].find(t => t.dataset.name === target.workflow) : target.tab;
    if (!tab?.isConnected || tab.disabled) {
      trail.pop();
      notify("上一页已不可用，请再次返回。");
      return;
    }
    restoring = target;
    tab.click();
    // Only a successful showPanel consumes the entry. A rejected navigation
    // (including an unsaved form) keeps it for the next Back.
    setTimeout(() => { if (restoring === target) restoring = undefined; }, 10000);
  });
  return visit;
}
