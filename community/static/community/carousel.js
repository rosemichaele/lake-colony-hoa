(function () {
  var INTERVAL_MS = 5000;
  var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  document.querySelectorAll("[data-carousel]").forEach(function (carousel) {
    var slides = Array.prototype.slice.call(carousel.querySelectorAll("[data-carousel-slide]"));
    var dots = Array.prototype.slice.call(carousel.querySelectorAll("[data-carousel-dot]"));
    var prevBtn = carousel.querySelector("[data-carousel-prev]");
    var nextBtn = carousel.querySelector("[data-carousel-next]");
    var toggleBtn = carousel.querySelector("[data-carousel-toggle]");
    var status = carousel.querySelector("[data-carousel-status]");

    if (slides.length < 2) {
      if (toggleBtn) {
        toggleBtn.hidden = true;
      }
      return;
    }

    var current = 0;
    var timer = null;
    var hovered = false;
    var focused = false;
    var paused = reducedMotion;

    function show(index, announce) {
      current = (index + slides.length) % slides.length;
      slides.forEach(function (slide, i) {
        var active = i === current;
        slide.classList.toggle("is-active", active);
        slide.setAttribute("aria-hidden", active ? "false" : "true");
      });
      dots.forEach(function (dot, i) {
        var active = i === current;
        dot.classList.toggle("is-active", active);
        dot.setAttribute("aria-current", active ? "true" : "false");
      });
      if (announce && status) {
        // Announce only user-initiated changes; automatic rotation stays silent so it does not interrupt.
        var img = slides[current].querySelector("img");
        var alt = img ? img.getAttribute("alt") : "";
        status.textContent = "Photo " + (current + 1) + " of " + slides.length + (alt ? ": " + alt : "");
      }
    }

    function stop() {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
    }

    function start() {
      if (paused || hovered || focused || timer !== null) {
        return;
      }
      timer = window.setInterval(function () {
        show(current + 1);
      }, INTERVAL_MS);
    }

    function reset() {
      stop();
      start();
    }

    function setPaused(value) {
      paused = value;
      carousel.classList.toggle("is-paused", paused);
      if (toggleBtn) {
        toggleBtn.setAttribute("aria-label", paused ? "Play slideshow" : "Pause slideshow");
      }
      if (paused) {
        stop();
      } else {
        start();
      }
    }

    if (toggleBtn) {
      toggleBtn.addEventListener("click", function () {
        if (paused) {
          // An explicit "play" should start rotating now, even though the pointer or focus is on the button.
          hovered = false;
          focused = false;
        }
        setPaused(!paused);
      });
    }

    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        show(current - 1, true);
        reset();
      });
    }

    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        show(current + 1, true);
        reset();
      });
    }

    dots.forEach(function (dot, i) {
      dot.addEventListener("click", function () {
        show(i, true);
        reset();
      });
    });

    carousel.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        show(current - 1, true);
        reset();
      } else if (event.key === "ArrowRight") {
        show(current + 1, true);
        reset();
      }
    });

    carousel.addEventListener("mouseenter", function () {
      hovered = true;
      stop();
    });
    carousel.addEventListener("mouseleave", function () {
      hovered = false;
      start();
    });
    carousel.addEventListener("focusin", function () {
      focused = true;
      stop();
    });
    carousel.addEventListener("focusout", function (event) {
      if (!carousel.contains(event.relatedTarget)) {
        focused = false;
        start();
      }
    });

    setPaused(paused);
  });
})();
