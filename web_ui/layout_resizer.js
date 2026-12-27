/* ==================== Excel-Style Interactive Border Drag Resizer (v4.7.0) ====================
 * Drag column/card borders directly like resizing cells in Excel!
 * - Persists user widths/ratios cleanly in `localStorage["pa_layout_sizes.v1"]`
 * - Double-click any resize border handle to restore default size immediately
 * - Zero external dependencies, pointer-capture smooth 60fps updates
 */

const STORAGE_KEY = "pa_layout_sizes.v1";

function loadLayoutMap() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function saveLayoutValue(key, value) {
  const map = loadLayoutMap();
  if (value == null) delete map[key];
  else map[key] = value;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage quota errors
  }
}

export function getSavedLayoutValue(key, fallback = null) {
  const map = loadLayoutMap();
  const v = map[key];
  return typeof v === "number" && Number.isFinite(v) ? v : fallback;
}

export function resetAllSavedLayouts() {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
  document.documentElement.style.removeProperty("--sidebar-w");
}

function showDragReadout(text, x, y) {
  let el = document.getElementById("pa-resize-readout");
  if (!el) {
    el = document.createElement("div");
    el.id = "pa-resize-readout";
    el.className = "pa-resize-readout";
    document.body.appendChild(el);
  }
  el.textContent = text;
  el.style.left = `${Math.round(x + 14)}px`;
  el.style.top = `${Math.round(y - 26)}px`;
  el.style.opacity = "1";
}

function hideDragReadout() {
  const el = document.getElementById("pa-resize-readout");
  if (el) el.style.opacity = "0";
}

/**
 * Attach an Excel-style vertical border drag handle to the left sidebar.
 */
export function initSidebarResizer() {
  const saved = getSavedLayoutValue("sidebar_w", null);
  if (saved != null) {
    document.documentElement.style.setProperty("--sidebar-w", `${Math.round(saved)}px`);
  }
  const sidebar = document.querySelector(".sidebar");
  if (!sidebar || sidebar.querySelector(".pa-sidebar-handle")) return;

  const handle = document.createElement("div");
  handle.className = "pa-sidebar-handle";
  handle.title = "테두리를 드래그해 왼쪽 메뉴 너비 조절 · 더블클릭: 기본 크기";
  sidebar.appendChild(handle);

  handle.addEventListener("dblclick", (e) => {
    e.preventDefault();
    saveLayoutValue("sidebar_w", null);
    document.documentElement.style.removeProperty("--sidebar-w");
  });

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || window.innerWidth <= 860) return;
    e.preventDefault();
    handle.setPointerCapture?.(e.pointerId);
    handle.classList.add("dragging");
    document.body.classList.add("pa-resizing-col");
    const startX = e.clientX;
    const startW = sidebar.getBoundingClientRect().width;
    let curW = startW;

    const onMove = (ev) => {
      curW = Math.max(184, Math.min(360, Math.round(startW + (ev.clientX - startX))));
      document.documentElement.style.setProperty("--sidebar-w", `${curW}px`);
      showDragReadout(`메뉴 ${curW}px`, ev.clientX, ev.clientY);
    };
    const onUp = () => {
      handle.classList.remove("dragging");
      document.body.classList.remove("pa-resizing-col");
      hideDragReadout();
      saveLayoutValue("sidebar_w", curW);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });
}

/**
 * Turn any 2-column CSS grid container (`[col1, col2]`) into an Excel-like draggable split layout.
 */
export function attachGridSplitResizer(
  container,
  { key, defaultPct = 50, minPct = 24, maxPct = 76, breakpointPx = 980 } = {}
) {
  if (!container || container.children.length < 2) return;
  if (container.querySelector(":scope > .pa-split-handle")) return;

  const leftChild = container.children[0];
  const rightChild = container.children[1];
  const handle = document.createElement("div");
  handle.className = "pa-split-handle";
  handle.setAttribute("role", "separator");
  handle.setAttribute("aria-orientation", "vertical");
  handle.title = "엑셀 칸처럼 좌우로 드래그해 크기 조절 · 더블클릭: 기본 비율 복원";
  container.insertBefore(handle, rightChild);
  container.classList.add("pa-resizable-split");

  const applyPct = (pct) => {
    if (window.innerWidth <= breakpointPx) {
      container.style.removeProperty("grid-template-columns");
      return;
    }
    const clamped = Math.max(minPct, Math.min(maxPct, pct));
    container.style.gridTemplateColumns = `minmax(220px, ${clamped.toFixed(1)}fr) 10px minmax(220px, ${(100 - clamped).toFixed(1)}fr)`;
    container.dataset.splitPct = clamped.toFixed(1);
  };

  let currentPct = getSavedLayoutValue(key, defaultPct);
  applyPct(currentPct);

  handle.addEventListener("dblclick", (e) => {
    e.preventDefault();
    currentPct = defaultPct;
    saveLayoutValue(key, null);
    applyPct(defaultPct);
  });

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || window.innerWidth <= breakpointPx) return;
    e.preventDefault();
    handle.setPointerCapture?.(e.pointerId);
    handle.classList.add("dragging");
    document.body.classList.add("pa-resizing-col");
    const rect = container.getBoundingClientRect();
    const totalW = Math.max(300, rect.width - 10);
    const leftRect = leftChild.getBoundingClientRect();
    const startLeftW = leftRect.width;
    const startX = e.clientX;

    const onMove = (ev) => {
      const nextLeftW = startLeftW + (ev.clientX - startX);
      currentPct = Math.max(minPct, Math.min(maxPct, (nextLeftW / totalW) * 100));
      applyPct(currentPct);
      showDragReadout(`${Math.round(currentPct)}% : ${Math.round(100 - currentPct)}%`, ev.clientX, ev.clientY);
    };
    const onUp = () => {
      handle.classList.remove("dragging");
      document.body.classList.remove("pa-resizing-col");
      hideDragReadout();
      saveLayoutValue(key, Number(currentPct.toFixed(1)));
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });
}

/**
 * Attach an Excel-like right-border drag resizer directly onto a Mirror Board grid card
 * so dragging smoothly scales the entire stash/bag grid & cell dimensions in real time!
 */
export function attachCardWidthResizer(
  cardEl,
  { key, defaultPx = 558, minPx = 320, maxPx = 980 } = {}
) {
  if (!cardEl || cardEl.querySelector(":scope > .pa-card-resize-handle")) return;
  cardEl.style.position = "relative";

  const savedPx = getSavedLayoutValue(key, null);
  const applyWidth = (px) => {
    if (px == null) {
      cardEl.style.removeProperty("width");
      cardEl.style.removeProperty("max-width");
      cardEl.style.removeProperty("flex");
      cardEl.style.removeProperty("--cell-min-h");
      return;
    }
    const clamped = Math.max(minPx, Math.min(maxPx, Math.round(px)));
    cardEl.style.flex = `0 0 ${clamped}px`;
    cardEl.style.width = `${clamped}px`;
    cardEl.style.maxWidth = "100%";
    // Scale slot font & min-height smoothly with card width!
    const cols = Math.max(1, Number(cardEl.dataset.gridCols || 10));
    const estCell = Math.max(26, Math.round((clamped - 24 - (cols - 1) * 3) / cols));
    cardEl.style.setProperty("--cell-min-h", `${estCell}px`);
  };

  if (savedPx != null) applyWidth(savedPx);

  const handle = document.createElement("div");
  handle.className = "pa-card-resize-handle";
  handle.title = "엑셀 셀처럼 우측 테두리를 드래그해 창고 크기 확대/축소 · 더블클릭: 기본 크기";
  cardEl.appendChild(handle);

  handle.addEventListener("dblclick", (e) => {
    e.preventDefault();
    saveLayoutValue(key, null);
    applyWidth(null);
  });

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture?.(e.pointerId);
    handle.classList.add("dragging");
    document.body.classList.add("pa-resizing-col");
    const startX = e.clientX;
    const startW = cardEl.getBoundingClientRect().width;
    let curW = startW;

    const onMove = (ev) => {
      curW = Math.max(minPx, Math.min(maxPx, Math.round(startW + (ev.clientX - startX))));
      applyWidth(curW);
      showDragReadout(`창고 폭 ${curW}px`, ev.clientX, ev.clientY);
    };
    const onUp = () => {
      handle.classList.remove("dragging");
      document.body.classList.remove("pa-resizing-col");
      hideDragReadout();
      saveLayoutValue(key, curW);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });
}

/* ==================== Developer Mode Gate (Hidden from Normal Users) ==================== */
const DEV_MODE_KEY = "pa_dev_mode.v1";

export function isDeveloperMode() {
  try {
    return localStorage.getItem(DEV_MODE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setDeveloperMode(enabled) {
  try {
    if (enabled) localStorage.setItem(DEV_MODE_KEY, "1");
    else localStorage.removeItem(DEV_MODE_KEY);
  } catch {
    // ignore
  }
}
