// Small helpers for pages (the player bar has its own file, player.js).
(function () {
  "use strict";

  // Tick boxes for choosing episodes: "tick all", and a count of how many
  // are ticked.
  function countTicked() {
    const count = document.querySelectorAll('input[form="pick"][name="ids"]:checked').length;
    document.querySelectorAll("[data-picked-count]").forEach(function (place) {
      place.textContent = count ? count + " ticked" : "Tick episodes below to edit or mark them together.";
    });
  }
  document.addEventListener("change", function (event) {
    const box = event.target;
    if (box.matches("[data-select-all]")) {
      const form = box.getAttribute("form") || "pick";
      const name = box.getAttribute("data-select-all") || "ids";   // the boxes' name
      document.querySelectorAll('input[form="' + form + '"][name="' + name + '"]').forEach(function (other) {
        other.checked = box.checked;
      });
    }
    if (box.matches('input[form="pick"]')) countTicked();
  });

  // A tick box that saves as soon as it's clicked (Settings: which kinds
  // of media to show).
  document.addEventListener("change", function (event) {
    const box = event.target.closest("[data-save-on-change]");
    if (box && box.form) box.form.requestSubmit();
  });

  // Upload: "Let me choose any file" turns off the window's file filter
  // (the app still checks what it's given).
  document.addEventListener("change", function (event) {
    const box = event.target.closest("[data-any-file]");
    if (!box) return;
    const input = document.querySelector(box.getAttribute("data-any-file"));
    if (!input) return;
    if (!input.dataset.accept) input.dataset.accept = input.getAttribute("accept") || "";
    if (box.checked) input.removeAttribute("accept");
    else input.setAttribute("accept", input.dataset.accept);
  });

  // Bulk edit form: typing a new value picks "Change to" for that detail.
  document.addEventListener("input", function (event) {
    const field = event.target.closest("[data-bulk-field]");
    if (!field || event.target.type === "radio") return;
    const set = field.querySelector('input[type="radio"][value="set"]');
    if (set) set.checked = true;
  });

  // A button with data-set-value puts its data-value into that box (and
  // tells the box it changed, so anything watching it updates).
  document.addEventListener("click", function (event) {
    const button = event.target.closest && event.target.closest("[data-set-value]");
    if (!button) return;
    const box = document.querySelector(button.getAttribute("data-set-value"));
    if (!box) return;
    box.value = button.getAttribute("data-value");
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  });

  // Pressing Enter in a box with data-enter-clicks presses that button
  // (instead of the form's first button).
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" || !event.target.matches || !event.target.matches("[data-enter-clicks]")) return;
    const button = document.querySelector(event.target.getAttribute("data-enter-clicks"));
    if (!button) return;
    event.preventDefault();
    button.click();
  });

  // Uploads: before sending, check they'll fit (the form knows how much
  // room is left before the app stops saving: data-room, in bytes).
  function sizeText(bytes) {
    const gb = 1024 * 1024 * 1024;
    return bytes >= gb ? (bytes / gb).toFixed(1) + " GB" : Math.round(bytes / (1024 * 1024)) + " MB";
  }
  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!form.matches || !form.matches("[data-room]")) return;
    const note = form.querySelector("[data-no-room]");
    let total = 0;
    form.querySelectorAll("input[type=file]").forEach(function (box) {
      Array.prototype.forEach.call(box.files || [], function (file) { total += file.size; });
    });
    const room = Number(form.getAttribute("data-room"));
    if (total <= room) {
      if (note) note.hidden = true;
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    if (note) {
      note.textContent = "There isn't room on the disk for these: they come to " + sizeText(total) +
        (room > 0 ? ", and only " + sizeText(room) + " can be added before the disk gets too full. "
                  : ", and the disk is already as full as the app lets it get. ") +
        "Free up some space, or choose fewer files. (How much the app keeps free is in Settings, under Storage.)";
      note.hidden = false;
    }
  }, true);

  // Uploads: show how far along a (possibly big) upload is.
  document.addEventListener("htmx:xhr:progress", function (event) {
    const form = event.target.closest && event.target.closest("[data-upload-progress]");
    const bar = form && form.querySelector("progress");
    if (!bar || !event.detail.total) return;
    bar.hidden = false;
    bar.value = Math.round(event.detail.loaded / event.detail.total * 100);
  });

  // The top bar stays at the top on the desktop: keep its height in a CSS
  // variable, so jumps to a spot on a page land just below it.
  function measureTopbar() {
    const bar = document.querySelector(".topbar");
    const pinned = bar && getComputedStyle(bar).position === "sticky";
    document.documentElement.style.setProperty("--topbar-height", pinned ? bar.offsetHeight + "px" : "0px");
  }
  document.addEventListener("DOMContentLoaded", measureTopbar);
  window.addEventListener("resize", measureTopbar);
  document.addEventListener("htmx:afterSettle", measureTopbar);

  // The light / dark switch in the top bar. The choice is kept in this
  // browser (base.html applies it before the page is drawn).
  function showTheme() {
    const button = document.getElementById("theme-switch");
    if (button) button.setAttribute("aria-checked", String(document.documentElement.dataset.theme === "dark"));
  }
  document.addEventListener("click", function (event) {
    if (!event.target.closest || !event.target.closest("#theme-switch")) return;
    const dark = document.documentElement.dataset.theme !== "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    try { localStorage.setItem("airwave-theme", dark ? "dark" : "light"); } catch (e) {}
    showTheme();
  });
  document.addEventListener("DOMContentLoaded", showTheme);

  // Action menus (<details class="drop">): one open at a time; a click
  // elsewhere or Esc closes them; one that would run off the right edge
  // of the screen lines up with its button's right side instead.
  function closeMenus(except) {
    document.querySelectorAll("details.drop[open]").forEach(function (menu) {
      if (menu !== except) menu.open = false;
    });
  }
  document.addEventListener("toggle", function (event) {
    const menu = event.target;
    if (!menu.matches || !menu.matches("details.drop") || !menu.open) return;
    closeMenus(menu);
    menu.classList.remove("drop-right");
    const list = menu.querySelector(".drop-list");
    if (list && list.getBoundingClientRect().right > document.documentElement.clientWidth - 4) {
      menu.classList.add("drop-right");
    }
  }, true);
  document.addEventListener("click", function (event) {
    if (!event.target.closest) return;
    const inside = event.target.closest("details.drop");
    if (inside && event.target.closest(".drop-list a, .drop-list button")) {
      // Choosing an item closes its menu, once the item has done its job.
      setTimeout(function () { inside.open = false; }, 0);
      return;
    }
    closeMenus(inside);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    const open = document.querySelector("details.drop[open]");
    if (open) { open.open = false; open.querySelector("summary").focus(); }
  });

  // "Copy" buttons (data-copy="#box"): copy the box's text. The newer way
  // (navigator.clipboard) needs a secure (https) address, which the app
  // usually doesn't have, so the older way is used when it's missing.
  document.addEventListener("click", function (event) {
    const button = event.target.closest && event.target.closest("[data-copy]");
    if (!button) return;
    const box = document.querySelector(button.dataset.copy);
    if (!box) return;
    function done(ok) {
      const label = button.textContent;
      button.textContent = ok ? "Copied ✓" : "Select and copy it by hand";
      setTimeout(function () { button.textContent = label; }, 2000);
    }
    box.focus();
    box.select();
    box.setSelectionRange(0, box.value.length);   // (iPhones need this)
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(box.value).then(function () { done(true); },
                                                    function () { done(false); });
    } else {
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      done(ok);
    }
  });

  // Going Back can bring back a page of another kind of media (radio,
  // audiobooks, podcasts) from the browser's memory, without its menu and
  // drop-down. Then fetch the page afresh, which brings them (the player
  // keeps playing).
  document.addEventListener("htmx:historyRestore", function () {
    const page = document.querySelector("#content [data-page-kind]");
    const shown = document.getElementById("kind-switch");
    if (!page || !shown || page.dataset.pageKind === shown.dataset.kind || !window.htmx) return;
    window.htmx.ajax("GET", window.location.pathname + window.location.search,
                     { target: "#content", swap: "innerHTML" });
  });

  document.addEventListener("DOMContentLoaded", countTicked);
  document.addEventListener("htmx:afterSettle", countTicked);

  // A series' "About" text: folded to two lines, with "more" / "less" when
  // it's longer than that.
  function foldAbout() {
    document.querySelectorAll("[data-about]:not([data-ready])").forEach(function (wrap) {
      wrap.dataset.ready = "";
      const text = wrap.querySelector(".series-about");
      const button = wrap.querySelector(".more-button");
      wrap.classList.add("is-folded");
      if (text.scrollHeight > text.clientHeight + 2) {
        button.hidden = false;
        button.textContent = "more";
        button.setAttribute("aria-expanded", "false");
      } else {
        wrap.classList.remove("is-folded");   // short enough: nothing to fold
      }
    });
  }
  document.addEventListener("click", function (event) {
    const button = event.target.closest && event.target.closest("[data-about] .more-button");
    if (!button) return;
    const folded = button.closest("[data-about]").classList.toggle("is-folded");
    button.textContent = folded ? "more" : "less";
    button.setAttribute("aria-expanded", String(!folded));
  });
  document.addEventListener("DOMContentLoaded", foldAbout);
  document.addEventListener("htmx:afterSettle", foldAbout);
  // Picture pages (_picture_form.html): a picture copied in the browser
  // (Copy Image) and pasted with Ctrl+V, or dragged onto the form, goes
  // into the file box, shown small, ready to Upload. A pasted or dropped
  // web address goes into the address box, ready to Fetch.
  function pictureForm() { return document.querySelector("[data-picture-form]"); }
  function showPicture(form, file, note) {
    const preview = form.querySelector("[data-picture-preview]");
    if (!preview) return;
    const img = preview.querySelector("img");
    if (img.src) URL.revokeObjectURL(img.src);
    img.src = URL.createObjectURL(file);
    preview.querySelector("[data-picture-note]").textContent = note;
    preview.hidden = false;
  }
  function usePicture(form, file, note) {
    const input = form.querySelector('input[type="file"]');
    try {
      const list = new DataTransfer();
      list.items.add(file);
      input.files = list.files;
    } catch (e) { return false; }   // (an old browser: choose the file instead)
    showPicture(form, file, note);
    form.querySelector('button[value="file"]').focus();
    return true;
  }
  function useAddress(form, text) {
    const box = form.querySelector('input[name="url"]');
    box.value = text.trim();
    box.focus();
  }
  function looksLikeAddress(text) { return /^\s*(https?:\/\/|data:image\/)/i.test(text || ""); }
  function imageIn(items) {
    for (const item of items || []) {
      if (item.kind === "file" && item.type.indexOf("image/") === 0) return item.getAsFile();
    }
    return null;
  }
  document.addEventListener("paste", function (event) {
    const form = pictureForm();
    if (!form || !event.clipboardData) return;
    const file = imageIn(event.clipboardData.items);
    if (file) {
      if (usePicture(form, file, "Pasted. Press Upload to use it.")) {
        event.preventDefault();
        pasteNote(form, "");
      }
      return;
    }
    const typing = event.target.closest && event.target.closest("input, textarea");
    const text = event.clipboardData.getData("text/plain");
    if (!typing && looksLikeAddress(text)) {
      event.preventDefault();
      useAddress(form, text);
      pasteNote(form, "That's a picture's address: press Fetch to use it.");
    } else if (!typing) {
      pasteNote(form, "There's no picture on the clipboard. Right-click a picture in your browser and choose “Copy Image” first.");
    }
  });
  // "Paste picture": read the clipboard where the browser allows it (only
  // on a secure, https address, after asking once); otherwise say to press
  // Ctrl+V, which the paste handler above catches.
  function pasteNote(form, text) {
    const note = form.querySelector("[data-paste-note]");
    if (note) note.textContent = text;
  }
  const PASTE_KEYS = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘V" : "Ctrl+V";
  document.addEventListener("click", function (event) {
    const button = event.target.closest && event.target.closest("[data-paste-picture]");
    if (!button) return;
    const form = button.closest("[data-picture-form]");
    const askToPress = function () {
      pasteNote(form, "Now press " + PASTE_KEYS + " to paste it.");
      button.focus();
    };
    if (!(navigator.clipboard && navigator.clipboard.read && window.isSecureContext)) { askToPress(); return; }
    navigator.clipboard.read().then(function (items) {
      for (const item of items) {
        const kind = item.types.find(function (t) { return t.indexOf("image/") === 0; });
        if (kind) {
          return item.getType(kind).then(function (blob) {
            const file = new File([blob], "pasted." + kind.split("/")[1], { type: kind });
            if (usePicture(form, file, "Pasted. Press Upload to use it.")) pasteNote(form, "");
          });
        }
      }
      return navigator.clipboard.readText().then(function (text) {
        if (looksLikeAddress(text)) {
          useAddress(form, text);
          pasteNote(form, "That's a picture's address: press Fetch to use it.");
        } else {
          pasteNote(form, "There's no picture on the clipboard. Right-click a picture in your browser and choose “Copy Image” first.");
        }
      });
    }).catch(askToPress);
  });
  document.addEventListener("change", function (event) {
    const form = event.target.closest && event.target.closest("[data-picture-form]");
    if (form && event.target.type === "file" && event.target.files[0]) {
      showPicture(form, event.target.files[0], "Press Upload to use it.");
    }
  });
  document.addEventListener("dragover", function (event) {
    if (event.target.closest && event.target.closest("[data-picture-form]")) event.preventDefault();
  });
  document.addEventListener("drop", function (event) {
    const form = event.target.closest && event.target.closest("[data-picture-form]");
    if (!form || !event.dataTransfer) return;
    event.preventDefault();
    const file = imageIn(event.dataTransfer.items);
    if (file) { usePicture(form, file, "Dropped. Press Upload to use it."); return; }
    const text = event.dataTransfer.getData("text/uri-list").split("\n")[0] || event.dataTransfer.getData("text/plain");
    if (looksLikeAddress(text)) useAddress(form, text);
  });

  // Filing a book (the Audiobooks inbox): typing a series that has books
  // ticks that series' genres (only ticks: nothing already ticked goes).
  document.addEventListener("change", function (event) {
    if (!event.target.matches || !event.target.matches("#series")) return;
    const form = event.target.form;
    const box = form && form.querySelector("[data-series-genres]");
    if (!box) return;
    let map = {};
    try { map = JSON.parse(box.dataset.seriesGenres); } catch (e) { return; }
    const wanted = (map[event.target.value.trim().replace(/\s+/g, " ").toLowerCase()] || [])
      .map(function (g) { return g.toLowerCase(); });
    box.querySelectorAll('input[name="genre"]').forEach(function (tick) {
      if (wanted.indexOf(tick.value.toLowerCase()) !== -1) tick.checked = true;
    });
  });
})();
