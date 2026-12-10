const clamp = (value, lower, upper) => Math.min(upper, Math.max(lower, value));
const MAX_BOXES = 64;

export function mountMossTask({get, onChange}) {
  const panel = get("queue-moss"), controls = get("queue-moss-controls");
  const layoutPanel = get("queue-moss-layout"), stage = get("queue-moss-stage");
  const preview = get("queue-moss-background"), overlays = get("queue-moss-boxes");
  const reference = get("queue-reference-thumbnail"), boxesStatus = get("queue-moss-status");
  const picker = get("queue-moss-box"), fields = get("queue-moss-box-fields");
  let config, options, boxes = [], selected = -1, gesture;
  let inputs = new Map();

  function refreshBackground() {
    if (!config || options.mode === "text" || reference.hidden || !reference.hasAttribute("src")) {
      preview.removeAttribute("src");
      return;
    }
    if (preview.src !== reference.src) preview.src = reference.src;
  }

  function fitStage() {
    const fromPicture = preview.hasAttribute("src") && preview.naturalWidth;
    const ratio = fromPicture ? preview.naturalWidth / preview.naturalHeight : config.width / config.height;
    stage.style.setProperty("--moss-aspect", ratio);
  }

  preview.addEventListener("load", () => { if (config) fitStage(); });
  const observer = new MutationObserver(() => {
    refreshBackground();
    if (config) fitStage();
  });
  observer.observe(reference, {attributes: true, attributeFilter: ["src", "hidden"]});

  function draw() {
    overlays.replaceChildren(...boxes.map((box, index) => {
      const outline = document.createElement("div");
      outline.className = "moss-box";
      outline.dataset.mossBox = String(index);
      outline.classList.toggle("selected", index === selected);
      Object.assign(outline.style, {
        left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`,
        height: `${box.h * 100}%`, transform: `rotate(${box.angle || 0}deg)`,
      });
      const title = document.createElement("span");
      title.textContent = `${index + 1} · ${box.text || box.desc || (box.type === "text" ? "文字" : "物体")}`;
      outline.append(title);
      if (index === selected) {
        const handle = document.createElement("i");
        handle.className = "moss-box-resize";
        handle.setAttribute("aria-hidden", "true");
        outline.append(handle);
      }
      return outline;
    }));
  }

  function displayBox() {
    picker.replaceChildren(new Option("请选择布局框", "-1"), ...boxes.map((box, index) =>
      new Option(`${index + 1} · ${box.text || box.desc || (box.type === "text" ? "文字" : "物体")}`, index)));
    picker.value = String(selected);
    fields.hidden = selected < 0;
    const box = boxes[selected];
    if (!box) return;
    for (const input of fields.querySelectorAll("[data-box]")) {
      const key = input.dataset.box;
      input.value = key === "palette" ? (box.palette || []).join(", ") : input.dataset.percent != null
        ? Number((box[key] * 100).toFixed(2)) : box[key] ?? "";
    }
    get("queue-moss-box-word").hidden = box.type !== "text";
  }

  function update() {
    layoutPanel.hidden = !config || !(options.layout_boxes || options.mode === "replace");
    if (!config) return;
    if (inputs.has("auto_prompt")) inputs.get("auto_prompt").disabled = options.mode !== "text";
    if (inputs.has("layout_boxes")) inputs.get("layout_boxes").disabled = options.mode === "replace";
    if (inputs.has("compare")) inputs.get("compare").disabled = options.mode === "text";
    refreshBackground();
    fitStage();
    draw();
    displayBox();
  }

  function control(key, title, choices) {
    const label = document.createElement("label");
    const input = document.createElement(choices ? "select" : "input");
    label.className = choices ? "field" : "task-feature-choice";
    if (choices) {
      const rows = Object.entries(choices);
      if (key === "steps_preset") rows.sort(([a], [b]) => Number(b) - Number(a));
      for (const [value, caption] of rows) input.add(new Option(caption, value));
      input.value = options[key];
      label.append(title, input);
    } else {
      input.type = "checkbox";
      input.checked = options[key];
      label.append(input, title);
    }
    input.onchange = () => {
      options[key] = choices ? input.value : input.checked;
      update();
      onChange();
    };
    inputs.set(key, input);
    return label;
  }

  function build() {
    inputs = new Map();
    const modes = document.createElement("div"), flags = document.createElement("div");
    modes.className = "moss-task-modes";
    flags.className = "moss-task-flags";
    modes.append(control("mode", "生成模式", config.modes), control("steps_preset", "采样档", config.steps));
    for (const [key, label] of Object.entries(config.flags)) flags.append(control(key, label));
    controls.replaceChildren(modes, flags);
  }

  function setBox(index) {
    selected = index;
    draw();
    displayBox();
  }

  get("queue-moss-add-box").onclick = () => {
    if (boxes.length >= MAX_BOXES) {
      boxesStatus.textContent = `最多可绘制 ${MAX_BOXES} 个布局框。`;
      return;
    }
    boxes.push({x: 0.28, y: 0.28, w: 0.44, h: 0.37, angle: 0, type: options.mode === "replace" ? "text" : "obj"});
    setBox(boxes.length - 1);
    onChange();
  };
  get("queue-moss-delete-box").onclick = () => {
    if (selected < 0) return;
    boxes.splice(selected, 1);
    boxesStatus.textContent = "";
    setBox(Math.min(selected, boxes.length - 1));
    onChange();
  };
  picker.onchange = () => setBox(Number(picker.value));
  fields.addEventListener("input", event => {
    const box = boxes[selected], input = event.target, key = input.dataset.box;
    if (!box || !key) return;
    if (input.type === "number" && !Number.isFinite(input.valueAsNumber)) return;
    if (input.dataset.percent != null) {
      const limit = {x: 1 - box.w, y: 1 - box.h, w: 1 - box.x, h: 1 - box.y}[key];
      box[key] = clamp((input.valueAsNumber || 0) / 100, key === "w" || key === "h" ? 0.005 : 0, limit);
    } else if (key === "angle") box.angle = clamp(input.valueAsNumber || 0, -360, 360);
    else if (key === "palette") box.palette = input.value.split(",").map(value => value.trim().slice(0, 32)).filter(Boolean).slice(0, 5);
    else box[key] = input.value;
    get("queue-moss-box-word").hidden = box.type !== "text";
    draw();
    onChange();
  });
  fields.addEventListener("change", () => displayBox());

  function point(event) {
    const bounds = stage.getBoundingClientRect();
    return {x: clamp((event.clientX - bounds.left) / bounds.width, 0, 1),
            y: clamp((event.clientY - bounds.top) / bounds.height, 0, 1)};
  }

  stage.addEventListener("pointerdown", event => {
    if (event.button !== 0 || !event.isPrimary) return;
    const target = event.target.closest("[data-moss-box]");
    const picked = target ? Number(target.dataset.mossBox) : -1;
    if (picked < 0 && boxes.length >= MAX_BOXES) {
      boxesStatus.textContent = `最多可绘制 ${MAX_BOXES} 个布局框。`;
      return;
    }
    const start = point(event);
    if (picked < 0) {
      boxes.push({x: start.x, y: start.y, w: 0, h: 0, angle: 0, type: options.mode === "replace" ? "text" : "obj"});
    }
    const index = picked < 0 ? boxes.length - 1 : picked;
    gesture = {index, start, original: {...boxes[index]}, add: picked < 0,
      resize: event.target.classList.contains("moss-box-resize")};
    stage.setPointerCapture(event.pointerId);
    setBox(index);
    event.preventDefault();
  });
  stage.addEventListener("pointermove", event => {
    if (!gesture || !event.isPrimary) return;
    const {index, start, original, add, resize} = gesture, current = point(event);
    const dx = current.x - start.x, dy = current.y - start.y;
    const box = boxes[index];
    if (add) Object.assign(box, {x: Math.min(start.x, current.x), y: Math.min(start.y, current.y), w: Math.abs(dx), h: Math.abs(dy)});
    else if (resize) Object.assign(box, {w: clamp(original.w + dx, 0.005, 1 - original.x), h: clamp(original.h + dy, 0.005, 1 - original.y)});
    else Object.assign(box, {x: clamp(original.x + dx, 0, 1 - original.w), y: clamp(original.y + dy, 0, 1 - original.h)});
    draw();
  });
  for (const name of ["pointerup", "pointercancel"]) stage.addEventListener(name, event => {
    if (!gesture || !event.isPrimary) return;
    const box = boxes[gesture.index];
    if (gesture.add && (event.type === "pointercancel" || box.w < 0.005 || box.h < 0.005)) {
      boxes.splice(gesture.index, 1);
      selected = -1;
    }
    gesture = null;
    setBox(selected);
    onChange();
  });

  return {
    show(value) {
      panel.hidden = !value;
      if (config !== value) {
        config = value;
        if (value) {
          options = {...value.options};
          boxes = structuredClone(value.layout.boxes);
          selected = -1;
          build();
        }
      }
      update();
    },
    mode: () => config && options.mode,
    payload() { return config ? {moss: {...options}, moss_layout: {v: 1, boxes: structuredClone(boxes)}} : {}; },
    draft() { return config ? this.payload() : undefined; },
    restoreDraft(draft) {
      if (!config || !draft?.moss || !Array.isArray(draft?.moss_layout?.boxes)) return;
      options = {...config.options, ...draft.moss};
      boxes = structuredClone(draft.moss_layout.boxes);
      selected = -1;
      build();
      update();
      onChange();
    },
  };
}
