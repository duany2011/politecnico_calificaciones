(() => {
  "use strict";
  const button = document.getElementById("pwa-install-now");
  let promptEvent = null;
  const standalone = () =>
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;

  function refreshButton() {
    if (button) button.hidden = standalone() || !promptEvent;
  }

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    promptEvent = event;
    refreshButton();
  });

  if (button) {
    button.addEventListener("click", async () => {
      if (!promptEvent) return;
      const event = promptEvent;
      promptEvent = null;
      refreshButton();
      try {
        await event.prompt();
        await event.userChoice;
      } catch (error) {
        // El usuario siempre puede instalar desde el menú del navegador.
      }
    });
  }

  window.addEventListener("appinstalled", () => {
    promptEvent = null;
    refreshButton();
  });

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
        // Sin service worker, el sitio sigue funcionando como web normal.
      });
    });
  }
  refreshButton();
})();
