// Ajuda contextual: apenas metadados de ajuda existentes e descrições opt-in.
// Alertas, rejeições, estados e consequências operacionais ficam no formulário.
(function () {
  "use strict";
  if (window.__mooduoContextHelpCleanup) window.__mooduoContextHelpCleanup();
  var active = null, popup = null, pinned = false, timer = null, observer;
  var seq = window.__mooduoContextHelpSeq || 0;
  function uniqueId() {
    var id;
    do { id = "o-context-help-" + (++seq); } while (document.getElementById(id));
    window.__mooduoContextHelpSeq = seq;
    return id;
  }
  function close() {
    clearTimeout(timer);
    if (active) { active.setAttribute("aria-expanded", "false"); active.removeAttribute("aria-controls"); }
    if (popup) popup.remove();
    active = popup = null;
    pinned = false;
  }
  function position() {
    if (!active || !active.isConnected || !active.getClientRects().length) return close();
    var r = active.getBoundingClientRect(), p = popup.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight) return close();
    var left = Math.max(8, Math.min(r.left, window.innerWidth - p.width - 8));
    var below = r.bottom + 6, top = below + p.height <= window.innerHeight - 8 ?
      below : Math.max(8, r.top - p.height - 6);
    popup.style.left = left + "px"; popup.style.top = top + "px";
  }
  function open(button) {
    clearTimeout(timer);
    if (active === button) return;
    close();
    var description = document.getElementById(button.dataset.contextDescription);
    if (!description) return;
    active = button;
    popup = document.createElement("div");
    popup.className = "o-context-help-popup";
    popup.id = button.dataset.contextPopup;
    button.setAttribute("aria-controls", popup.id);
    popup.setAttribute("role", "tooltip");
    popup.textContent = description.textContent.trim();
    (button.closest("dialog[open]") || document.body).appendChild(popup);
    popup.addEventListener("pointerenter", function () { clearTimeout(timer); });
    popup.addEventListener("pointerleave", scheduleClose);
    active.setAttribute("aria-expanded", "true");
    position();
  }
  function scheduleClose() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (active && !pinned && document.activeElement !== active && !active.matches(":hover") &&
          popup && !popup.matches(":hover")) close();
    }, 160);
  }
  function addButton(label, text, source) {
    if (!label || !text) return false;
    var description = source;
    if (!description) {
      description = document.createElement("span");
      description.textContent = text;
      label.parentNode.insertBefore(description, label.nextSibling);
    }
    if (!description.id) description.id = uniqueId();
    description.hidden = true;
    description.classList.add("o-context-help-description");
    var button = document.createElement("button");
    button.type = "button";
    button.className = "o-context-help-button";
    button.dataset.contextDescription = description.id;
    button.setAttribute("aria-label", "Ajuda sobre " + label.textContent.trim().replace(/\s*\*\s*$/, ""));
    button.setAttribute("aria-expanded", "false");
    button.dataset.contextPopup = uniqueId();
    button.setAttribute("aria-describedby", description.id);
    var icon = document.createElement("span");
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "?";
    button.appendChild(icon);
    if (label.classList.contains("o-setting-label")) {
      label.appendChild(button);
    } else {
      var wrapper = document.createElement("span");
      wrapper.className = "o-context-help-label";
      label.parentNode.insertBefore(wrapper, label);
      wrapper.appendChild(label);
      wrapper.appendChild(button);
    }
    button.addEventListener("pointerenter", function (event) {
      if (event.pointerType !== "touch") open(button);
    });
    button.addEventListener("pointerleave", scheduleClose);
    button.addEventListener("focus", function () { open(button); });
    button.addEventListener("blur", function () { if (active === button) close(); });
    button.addEventListener("click", function (event) {
      event.stopPropagation();
      if (active === button && pinned) close();
      else { open(button); pinned = active === button; }
    });
    return true;
  }
  function init() {
    if (active && (!active.isConnected || !active.getClientRects().length)) close();
    document.querySelectorAll("[data-context-help-title]").forEach(function (label) {
      if (addButton(label, label.title, null)) {
        label.removeAttribute("title");
        label.removeAttribute("data-context-help-title");
        label.classList.remove("o-has-legend");
        label.querySelectorAll(".o-has-legend").forEach(function (el) { el.classList.remove("o-has-legend"); });
      }
    });
    document.querySelectorAll("[data-context-help]").forEach(function (description) {
      var row = description.closest(".o-field, .o-setting-box");
      if (!row || !description.textContent.trim()) return;
      var label = row.matches(".o-setting-box") ? row.querySelector(".o-setting-label") :
        row.querySelector(":scope > label, :scope > .o-label, :scope > .o-context-help-label > label, :scope > .o-context-help-label > .o-label");
      // Do not create nested wrappers/two help icons on a generic field. Keep the text if ambiguous.
      if (!label || label.closest(".o-context-help-label") || label.querySelector(".o-context-help-button")) return;
      if (addButton(label, description.textContent.trim(), description)) description.removeAttribute("data-context-help");
    });
  }
  function outside(event) {
    if (active && !active.contains(event.target) && (!popup || !popup.contains(event.target))) close();
  }
  document.addEventListener("pointerdown", outside, true);
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && active) { event.preventDefault(); event.stopPropagation(); close(); }
  }, true);
  window.addEventListener("resize", position);
  document.addEventListener("scroll", position, true);
  document.addEventListener("mooduo:tela", init);
  function start() {
    init();
    observer = new MutationObserver(init);
    observer.observe(document.body, {childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"]});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, {once: true});
  else start();
  window.__mooduoContextHelpCleanup = function () {
    close();
    if (observer) observer.disconnect();
  };
})();
