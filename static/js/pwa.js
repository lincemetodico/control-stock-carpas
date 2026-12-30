const installButton = document.querySelector("[data-install-app]");
const installDialog = document.getElementById("installHelpDialog");
let deferredInstallPrompt = null;

function isInstalled() {
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    navigator.standalone === true
  );
}

function hideInstallButton() {
  if (installButton) {
    installButton.hidden = true;
  }
}

function showInstallInstructions() {
  const platform =
    /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
      ? "ios"
      : /android/i.test(navigator.userAgent)
        ? "android"
        : "other";

  document.querySelectorAll("[data-install-instructions]").forEach((section) => {
    section.hidden = section.dataset.installInstructions !== platform;
  });
  installDialog.showModal();
}

if (isInstalled()) {
  hideInstallButton();
}

if (installButton && installDialog) {
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
  });

  installButton.addEventListener("click", async () => {
    if (!deferredInstallPrompt) {
      showInstallInstructions();
      return;
    }

    const installPrompt = deferredInstallPrompt;
    deferredInstallPrompt = null;
    try {
      await installPrompt.prompt();
      const choice = await installPrompt.userChoice;
      if (choice.outcome === "accepted") {
        hideInstallButton();
      }
    } catch (error) {
      console.error("No se pudo abrir la instalación automática.", error);
      showInstallInstructions();
    }
  });

  installDialog.querySelectorAll("[data-install-close]").forEach((button) => {
    button.addEventListener("click", () => installDialog.close());
  });
  installDialog.addEventListener("click", (event) => {
    if (event.target === installDialog) {
      installDialog.close();
    }
  });
}

window.addEventListener("appinstalled", hideInstallButton);

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch((error) => {
      console.error("No se pudo registrar la aplicación instalable.", error);
    });
  });
}
