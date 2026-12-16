(function () {
  var INTERVAL_MS = 5000;
  var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  document.querySelectorAll("[data-carousel]").forEach(function (carousel) {
    var slides = Array.prototype.slice.call(carousel.querySelectorAll("[data-carousel-slide]"));
    var dots = Array.prototype.slice.call(carousel.querySelectorAll("[data-carousel-dot]"));
    var prevBtn = carousel.querySelector("[data-carousel-prev]");
    var nextBtn = carousel.querySelector("[data-carousel-next]");

    if (slides.length < 2) {
      return;
    }

    var current = 0;
    var timer = null;
    var hovered = false;
    var focused = false;

    function show(index) {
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
    }

    function stop() {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
    }

    function start() {
      if (reducedMotion || hovered || focused || timer !== null) {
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

    if (prevBtn) {
      prevBtn.addEventListener("click", function () {
        show(current - 1);
        reset();
      });
    }

    if (nextBtn) {
      nextBtn.addEventListener("click", function () {
        show(current + 1);
        reset();
      });
    }

    dots.forEach(function (dot, i) {
      dot.addEventListener("click", function () {
        show(i);
        reset();
      });
    });

    carousel.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        show(current - 1);
        reset();
      } else if (event.key === "ArrowRight") {
        show(current + 1);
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

    start();
  });
})();
