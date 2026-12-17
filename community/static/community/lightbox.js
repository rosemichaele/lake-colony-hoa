(function () {
  var dialog = document.querySelector("[data-lightbox]");
  if (!dialog) {
    return;
  }

  var triggers = Array.prototype.slice.call(document.querySelectorAll("[data-lightbox-trigger]"));
  if (!triggers.length) {
    return;
  }

  var imageEl = dialog.querySelector("[data-lightbox-image]");
  var captionEl = dialog.querySelector("[data-lightbox-caption]");
  var counterEl = dialog.querySelector("[data-lightbox-counter]");
  var closeBtn = dialog.querySelector("[data-lightbox-close]");
  var prevBtn = dialog.querySelector("[data-lightbox-prev]");
  var nextBtn = dialog.querySelector("[data-lightbox-next]");

  var items = triggers.map(function (trigger) {
    var img = trigger.querySelector("img");
    var caption = trigger.querySelector("figcaption");
    return {
      src: img ? img.getAttribute("src") : "",
      alt: img ? img.getAttribute("alt") || "" : "",
      caption: caption ? caption.textContent.trim() : "",
    };
  });

  var current = 0;
  var opener = null;

  function show(index) {
    current = (index + items.length) % items.length;
    var item = items[current];
    imageEl.src = item.src;
    imageEl.alt = item.alt;
    captionEl.textContent = item.caption;
    counterEl.textContent = current + 1 + " / " + items.length;
  }

  function open(index) {
    opener = triggers[index];
    show(index);
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function restoreFocus() {
    if (opener) {
      opener.focus();
      opener = null;
    }
  }

  function close() {
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
    // The dialog's close event is queued, not fired synchronously, so restore focus now rather than waiting for it.
    restoreFocus();
  }

  triggers.forEach(function (trigger, index) {
    trigger.addEventListener("click", function () {
      open(index);
    });
  });

  if (prevBtn) {
    prevBtn.addEventListener("click", function () {
      show(current - 1);
    });
  }

  if (nextBtn) {
    nextBtn.addEventListener("click", function () {
      show(current + 1);
    });
  }

  if (closeBtn) {
    closeBtn.addEventListener("click", close);
  }

  // Escape closes the dialog natively without going through close(), so return focus from its close event too.
  dialog.addEventListener("close", restoreFocus);

  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) {
      close();
    }
  });

  dialog.addEventListener("keydown", function (event) {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      show(current - 1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      show(current + 1);
    }
  });
})();
