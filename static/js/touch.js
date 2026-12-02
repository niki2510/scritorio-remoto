/**
 * Interfaz para móviles y tabletas: gestos con los dedos sobre el escritorio
 * remoto, zoom y desplazamiento de la vista, teclado del dispositivo con barra
 * de teclas especiales y adaptación de la altura cuando aparece el teclado.
 */
(function () {
  const $ = (id) => document.getElementById(id);
  const body = document.body;
  const root = document.documentElement;
  const wrapper = $("canvas-wrapper");
  const canvas = $("screen");
  const cursorIcon = $("remote-cursor");
  const keyboardInput = $("mobile-keyboard");
  const keysBar = $("keys-bar");
  const toolbar = document.querySelector(".viewer-toolbar");
  const socket = window.remoteSocket;

  const MAX_SCALE = 8;
  const LONG_PRESS_MS = 450;
  const MOVE_THRESHOLD = 10;   // px que separan un toque de un arrastre
  const SCROLL_STEP = 28;      // px de dedo por cada "muesca" de rueda

  const view = { scale: 1, x: 0, y: 0 };
  const cursor = { x: 0.5, y: 0.5 };   // posición remota relativa (0-1)
  let mode = localStorage.getItem("remoteTouchMode") === "trackpad" ? "trackpad" : "direct";
  let touchUsed = false;
  let gesture = null;
  let lastTap = null;
  let lastTouchAt = 0;

  // ------------------------------------------------ detección del dispositivo
  const coarse = window.matchMedia("(pointer: coarse)");
  function updateDeviceClass() {
    const wanted = coarse.matches || touchUsed || window.innerWidth <= 820;
    if (body.classList.contains("touch-ui") !== wanted) {
      body.classList.toggle("touch-ui", wanted);
      if (!wanted) resetView();
    }
  }

  // El teclado del móvil tapa la página: se usa la altura realmente visible.
  function updateAppHeight() {
    const viewport = window.visualViewport;
    if (viewport && viewport.scale > 1.01) return;   // zoom de página del usuario
    root.style.setProperty("--app-height", Math.round(viewport ? viewport.height : window.innerHeight) + "px");
    if (viewport && body.classList.contains("viewer-immersive")) window.scrollTo(0, 0);
  }

  window.addEventListener("resize", () => { updateDeviceClass(); updateAppHeight(); });
  window.visualViewport?.addEventListener("resize", updateAppHeight);
  window.addEventListener("touchstart", () => {
    lastTouchAt = Date.now();
    if (!touchUsed) { touchUsed = true; updateDeviceClass(); }
  }, { capture: true, passive: true });
  window.addEventListener("touchend", () => { lastTouchAt = Date.now(); }, { capture: true, passive: true });

  // En las listas de archivos, con el dedo basta un toque para abrir carpetas.
  document.addEventListener("click", (event) => {
    if (Date.now() - lastTouchAt > 800) return;
    const target = event.target.closest(".ftp-table td.fm-link, .folder-dialog-item");
    if (target) target.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
  });

  // ------------------------------------------------------------ envío en orden
  // El servidor atiende cada evento en un hilo: sin una pequeña separación,
  // un "soltar" sintético podría adelantarse a su "pulsar".
  let queue = Promise.resolve();
  function send(name, data, pause = 25) {
    queue = queue.then(() => {
      if (!socket.connected) return null;
      socket.emit(name, data);
      return new Promise((resolve) => window.setTimeout(resolve, pause));
    });
  }
  const moveRemote = (point, pause) => send("mouse_move", { x: point.x, y: point.y }, pause);
  const button = (action, index) => send("mouse_button", { action, button: index }, 40);

  function click(point, index = 0) {
    moveRemote(point, 35);
    button("down", index);
    button("up", index);
  }

  // ------------------------------------------------------------ vista y zoom
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

  function applyView() {
    view.scale = clamp(view.scale, 1, MAX_SCALE);
    const maxX = Math.max(0, (canvas.offsetWidth * view.scale - wrapper.clientWidth) / 2);
    const maxY = Math.max(0, (canvas.offsetHeight * view.scale - wrapper.clientHeight) / 2);
    view.x = clamp(view.x, -maxX, maxX);
    view.y = clamp(view.y, -maxY, maxY);
    canvas.style.transform = view.scale === 1 && !view.x && !view.y
      ? "" : `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
    $("zoom-level").textContent = Math.round(view.scale * 100) + "%";
    drawCursor();
  }

  function resetView() {
    view.scale = 1; view.x = 0; view.y = 0;
    applyView();
  }

  /** Cambia el zoom manteniendo fijo el punto `focus` (relativo al centro). */
  function zoomTo(scale, focus = { x: 0, y: 0 }, from = view) {
    const next = clamp(scale, 1, MAX_SCALE);
    const ratio = next / from.scale;
    view.x = focus.x - (focus.x - from.x) * ratio;
    view.y = focus.y - (focus.y - from.y) * ratio;
    view.scale = next;
    applyView();
  }

  function fromCenter(clientX, clientY) {
    const rect = wrapper.getBoundingClientRect();
    return { x: clientX - rect.left - rect.width / 2, y: clientY - rect.top - rect.height / 2 };
  }

  function toRemote(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: clamp((clientX - rect.left) / rect.width, 0, 1),
      y: clamp((clientY - rect.top) / rect.height, 0, 1),
    };
  }

  function drawCursor() {
    if (!touchUsed || !body.classList.contains("touch-ui")) return;
    const rect = canvas.getBoundingClientRect();
    const outer = wrapper.getBoundingClientRect();
    cursorIcon.style.left = rect.left - outer.left + cursor.x * rect.width + "px";
    cursorIcon.style.top = rect.top - outer.top + cursor.y * rect.height + "px";
    cursorIcon.classList.add("visible");
  }

  /** En modo panel táctil la vista sigue al cursor cuando hay zoom. */
  function followCursor() {
    if (view.scale <= 1) return;
    const rect = canvas.getBoundingClientRect();
    const outer = wrapper.getBoundingClientRect();
    const margin = 40;
    const px = rect.left + cursor.x * rect.width;
    const py = rect.top + cursor.y * rect.height;
    if (px < outer.left + margin) view.x += outer.left + margin - px;
    if (px > outer.right - margin) view.x -= px - (outer.right - margin);
    if (py < outer.top + margin) view.y += outer.top + margin - py;
    if (py > outer.bottom - margin) view.y -= py - (outer.bottom - margin);
    applyView();
  }

  function setCursor(point) {
    cursor.x = point.x; cursor.y = point.y;
    drawCursor();
  }

  // ----------------------------------------------------------------- gestos
  let lastMoveAt = 0;
  function moveThrottled() {
    const now = performance.now();
    if (now - lastMoveAt < 40) return;
    lastMoveAt = now;
    moveRemote(cursor, 5);
  }

  function scrollBy(state, dx, dy) {
    state.scrollX += dx; state.scrollY += dy;
    const notches = (value) => clamp(Math.trunc(value / SCROLL_STEP), -5, 5);
    const nx = notches(state.scrollX);
    const ny = notches(state.scrollY);
    if (!nx && !ny) return;
    state.scrollX %= SCROLL_STEP; state.scrollY %= SCROLL_STEP;
    // Desplazamiento "natural": el contenido sigue al dedo.
    send("mouse_scroll", { dx: -nx * 50, dy: -ny * 50 }, 15);
  }

  function setDragging(active) {
    wrapper.classList.toggle("dragging", active);
    cursorIcon.classList.toggle("mode-hand", active);
    cursorIcon.classList.toggle("mode-arrow", !active);
  }

  function cancelGesture() {
    if (!gesture) return;
    window.clearTimeout(gesture.timer);
    if (gesture.dragging) { button("up", 0); setDragging(false); }
    gesture = null;
  }

  function startOneFinger(touch) {
    const state = {
      type: "one", startX: touch.clientX, startY: touch.clientY, lastX: touch.clientX, lastY: touch.clientY,
      startedAt: Date.now(), moved: false, long: false, dragging: false, scrollX: 0, scrollY: 0,
    };
    state.timer = window.setTimeout(() => {
      if (gesture !== state || state.moved) return;
      state.long = true;
      navigator.vibrate?.(35);
      if (mode === "direct") setCursor(toRemote(state.startX, state.startY));
      setDragging(true);
    }, LONG_PRESS_MS);
    gesture = state;
  }

  function twoFingerData(touches) {
    const [a, b] = touches;
    return {
      distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
      x: (a.clientX + b.clientX) / 2,
      y: (a.clientY + b.clientY) / 2,
    };
  }

  function startTwoFingers(touches) {
    cancelGesture();
    const data = twoFingerData(touches);
    gesture = {
      type: "two", start: data, last: data, kind: "", startedAt: Date.now(),
      view: { ...view }, focus: fromCenter(data.x, data.y), scrollX: 0, scrollY: 0,
    };
  }

  wrapper.addEventListener("touchstart", (event) => {
    if (event.target.closest(".viewer-overlay")) return;
    event.preventDefault();   // evita además los eventos de ratón emulados
    $("viewer-menu-btn").setAttribute("aria-expanded", "false");
    body.classList.remove("menu-open");
    if (event.touches.length === 1) startOneFinger(event.touches[0]);
    else if (event.touches.length === 2) startTwoFingers(event.touches);
  }, { passive: false });

  wrapper.addEventListener("touchmove", (event) => {
    if (!gesture) return;
    event.preventDefault();
    if (gesture.type === "two") {
      if (event.touches.length < 2) return;
      const data = twoFingerData(event.touches);
      if (!gesture.kind) {
        if (Math.abs(data.distance - gesture.start.distance) > 24) gesture.kind = "zoom";
        else if (Math.hypot(data.x - gesture.start.x, data.y - gesture.start.y) > 14) {
          gesture.kind = "scroll";
          if (mode === "direct") setCursor(toRemote(gesture.start.x, gesture.start.y));
          moveRemote(cursor);
        }
      }
      if (gesture.kind === "zoom") {
        const now = fromCenter(data.x, data.y);
        zoomTo(gesture.view.scale * data.distance / gesture.start.distance, gesture.focus, gesture.view);
        view.x += now.x - gesture.focus.x;
        view.y += now.y - gesture.focus.y;
        applyView();
      } else if (gesture.kind === "scroll") {
        scrollBy(gesture, data.x - gesture.last.x, data.y - gesture.last.y);
      }
      gesture.last = data;
      return;
    }
    if (gesture.type !== "one") return;
    const touch = event.touches[0];
    const dx = touch.clientX - gesture.lastX;
    const dy = touch.clientY - gesture.lastY;
    if (!gesture.moved) {
      if (Math.hypot(touch.clientX - gesture.startX, touch.clientY - gesture.startY) < MOVE_THRESHOLD) return;
      gesture.moved = true;
      window.clearTimeout(gesture.timer);
      if (gesture.long) {           // mantener y mover = arrastrar con el botón izquierdo
        gesture.dragging = true;
        moveRemote(cursor, 35);
        button("down", 0);
      } else if (mode === "direct" && view.scale <= 1) {
        setCursor(toRemote(gesture.startX, gesture.startY));
        moveRemote(cursor);
      }
    }
    gesture.lastX = touch.clientX; gesture.lastY = touch.clientY;
    if (mode === "trackpad") {
      const rect = canvas.getBoundingClientRect();
      const speed = 1.4;
      setCursor({ x: clamp(cursor.x + dx * speed / rect.width, 0, 1), y: clamp(cursor.y + dy * speed / rect.height, 0, 1) });
      followCursor();
      moveThrottled();
    } else if (gesture.dragging) {
      setCursor(toRemote(touch.clientX, touch.clientY));
      moveThrottled();
    } else if (view.scale > 1) {
      view.x += dx; view.y += dy;
      applyView();
    } else {
      scrollBy(gesture, dx, dy);
    }
  }, { passive: false });

  wrapper.addEventListener("touchend", (event) => {
    if (!gesture) return;
    event.preventDefault();
    if (gesture.type === "two") {
      if (!gesture.kind && Date.now() - gesture.startedAt < 400) {
        if (mode === "direct") setCursor(toRemote(gesture.start.x, gesture.start.y));
        click(cursor, 2);
      }
      gesture = { type: "done" };
    } else if (gesture.type === "one") {
      window.clearTimeout(gesture.timer);
      if (gesture.dragging) {
        moveRemote(cursor, 35);
        button("up", 0);
      } else if (gesture.long && !gesture.moved) {
        click(cursor, 2);             // mantener y soltar = clic derecho
      } else if (!gesture.moved) {
        let point = mode === "direct" ? toRemote(gesture.startX, gesture.startY) : { ...cursor };
        // Un segundo toque cercano repite el punto exacto para lograr doble clic.
        if (mode === "direct" && lastTap && Date.now() - lastTap.at < 450 &&
            Math.hypot(gesture.startX - lastTap.x, gesture.startY - lastTap.y) < 32) point = lastTap.point;
        lastTap = { at: Date.now(), x: gesture.startX, y: gesture.startY, point };
        setCursor(point);
        click(point);
      }
      setDragging(false);
      gesture = null;
    }
    if (!event.touches.length) gesture = null;
  }, { passive: false });

  wrapper.addEventListener("touchcancel", () => { cancelGesture(); gesture = null; });

  // ------------------------------------------------------- teclado del móvil
  const FILLER = "·".repeat(24);   // permite que "borrar" siempre tenga algo que quitar
  const armed = new Set();         // modificadores pulsados desde la barra
  let previous = FILLER;
  let composing = false;

  function resetKeyboardBuffer() {
    keyboardInput.value = previous = FILLER;
    keyboardInput.setSelectionRange(FILLER.length, FILLER.length);
  }

  function renderModifiers() {
    keysBar.querySelectorAll("[data-mod]").forEach((el) => {
      el.classList.toggle("armed", armed.has(el.dataset.mod));
      el.setAttribute("aria-pressed", String(armed.has(el.dataset.mod)));
    });
  }

  function releaseModifiers() {
    armed.forEach((key) => send("key_event", { action: "up", key }));
    armed.clear();
    renderModifiers();
  }

  function pressKey(key) {
    send("key_event", { action: "down", key });
    send("key_event", { action: "up", key });
  }

  function typeFromKeyboard(text) {
    if (armed.size && text.length === 1) {   // atajo: Ctrl + letra, etc.
      pressKey(armed.has("Shift") ? text.toUpperCase() : text.toLowerCase());
      releaseModifiers();
    } else if (text) {
      send("type_text", { text });
    }
  }

  keyboardInput.addEventListener("input", () => {
    const value = keyboardInput.value;
    let same = 0;
    while (same < previous.length && previous[same] === value[same]) same++;
    const removed = Math.min(100, previous.length - same);
    const added = value.slice(same);
    previous = value;
    for (let i = 0; i < removed; i++) pressKey("Backspace");
    added.split("\n").forEach((part, index) => {
      if (index) { pressKey("Enter"); releaseModifiers(); }
      typeFromKeyboard(part);
    });
    if (!composing && (value.length < 6 || value.length > 200 || added.includes("\n"))) resetKeyboardBuffer();
  });
  keyboardInput.addEventListener("compositionstart", () => { composing = true; });
  keyboardInput.addEventListener("compositionend", () => { composing = false; });
  keyboardInput.addEventListener("keydown", (event) => {
    event.stopPropagation();
    // Texto, borrar e intro llegan por "input"; aquí solo teclas de un teclado físico.
    if (/^(Escape|Tab|Delete|Home|End|PageUp|PageDown|Arrow\w+|F\d{1,2})$/.test(event.key)) {
      event.preventDefault();
      pressKey(event.key);
    }
  });
  keyboardInput.addEventListener("focus", () => {
    resetKeyboardBuffer();
    // El visor suelta los modificadores al perder el foco: se vuelven a pulsar.
    armed.forEach((key) => send("key_event", { action: "down", key }));
  });

  function setKeyboard(open) {
    keysBar.hidden = !open;
    $("keyboard-btn").classList.toggle("armed", open);
    if (open) keyboardInput.focus({ preventScroll: true });
    else { releaseModifiers(); keyboardInput.blur(); }
  }

  // Los botones no deben quitar el foco: se cerraría el teclado del móvil.
  [keysBar, toolbar, $("zoom-controls")].forEach((area) => {
    ["pointerdown", "mousedown"].forEach((type) => area.addEventListener(type, (event) => {
      if (event.target.closest("button") && body.classList.contains("touch-ui")) event.preventDefault();
    }));
  });

  keysBar.addEventListener("click", (event) => {
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.mod) {
      const key = el.dataset.mod;
      const down = !armed.has(key);
      if (down) armed.add(key); else armed.delete(key);
      send("key_event", { action: down ? "down" : "up", key });
      renderModifiers();
    } else if (el.dataset.key) {
      pressKey(el.dataset.key);
      releaseModifiers();
    } else if (el.dataset.combo) {
      const keys = el.dataset.combo.split("+");
      const last = keys.pop();
      releaseModifiers();
      keys.forEach((key) => send("key_event", { action: "down", key }));
      pressKey(last);
      keys.reverse().forEach((key) => send("key_event", { action: "up", key }));
    }
  });

  // ------------------------------------------------------------------ barra
  function renderMode() {
    $("touch-mode-btn").querySelector("b").textContent = mode === "direct" ? "👆" : "🖱️";
    $("touch-mode-btn").querySelector("small").textContent = mode === "direct" ? "Directo" : "Panel";
  }

  function notify(text) {
    const toast = $("viewer-toast");
    toast.textContent = text;
    toast.hidden = false;
    window.clearTimeout(notify.timer);
    notify.timer = window.setTimeout(() => { toast.hidden = true; }, 3200);
  }
  window.notifyViewer = notify;

  $("touch-mode-btn").addEventListener("click", () => {
    mode = mode === "direct" ? "trackpad" : "direct";
    localStorage.setItem("remoteTouchMode", mode);
    renderMode();
    touchUsed = true;
    drawCursor();
    notify(mode === "direct"
      ? "Modo directo: toca justo donde quieras hacer clic."
      : "Modo panel táctil: desliza para mover el cursor y toca para hacer clic.");
  });
  $("keyboard-btn").addEventListener("click", () => setKeyboard(keysBar.hidden));
  $("right-click-btn").addEventListener("click", () => click(cursor, 2));
  $("textbox-btn").addEventListener("click", () => {
    const open = body.classList.toggle("show-textbox");
    $("textbox-btn").classList.toggle("armed", open);
    if (open) { setKeyboard(false); $("text-input").focus(); }
  });
  $("viewer-menu-btn").addEventListener("click", () => {
    const open = body.classList.toggle("menu-open");
    $("viewer-menu-btn").setAttribute("aria-expanded", String(open));
  });
  $("zoom-in-btn").addEventListener("click", () => zoomTo(view.scale * 1.4));
  $("zoom-out-btn").addEventListener("click", () => zoomTo(view.scale / 1.4));
  $("zoom-fit-btn").addEventListener("click", () => {
    if (view.scale > 1.01) return resetView();
    // Segundo uso: llenar la pantalla (muy útil con el móvil en vertical).
    const fill = Math.max(wrapper.clientWidth / canvas.offsetWidth, wrapper.clientHeight / canvas.offsetHeight);
    zoomTo(fill > 1.05 ? fill : 2);
  });
  $("gesture-help-btn").addEventListener("click", () => { $("gesture-help").hidden = !$("gesture-help").hidden; });
  $("gesture-help-close").addEventListener("click", () => {
    $("gesture-help").hidden = true;
    localStorage.setItem("remoteGestureHelpSeen", "1");
  });

  document.querySelectorAll(".tab-btn").forEach((tab) => tab.addEventListener("click", () => {
    body.classList.remove("menu-open", "show-textbox");
    $("textbox-btn").classList.remove("armed");
    if (!keysBar.hidden) setKeyboard(false);
    cancelGesture();
    tab.scrollIntoView({ block: "nearest", inline: "center" });
  }));
  socket.on("disconnect", () => { armed.clear(); renderModifiers(); cancelGesture(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { cancelGesture(); releaseModifiers(); }
  });

  window.onRemoteCanvasFit = applyView;
  if (window.ResizeObserver) new ResizeObserver(() => window.fitRemoteCanvas()).observe(wrapper);

  updateDeviceClass();
  updateAppHeight();
  renderMode();
  if (coarse.matches && !localStorage.getItem("remoteGestureHelpSeen")) $("gesture-help").hidden = false;
})();
