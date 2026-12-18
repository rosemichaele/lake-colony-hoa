// Print buttons: any element with data-print opens the browser's print dialog.
// Kept out of inline onclick handlers so the Content-Security-Policy can disallow inline scripts.
document.querySelectorAll("[data-print]").forEach((button) => {
  button.addEventListener("click", () => window.print());
});
