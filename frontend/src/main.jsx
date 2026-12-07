import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { UIProvider } from "./ui.jsx";
import ErrorBoundary, { isChunkLoadError, markAppHealthy, reloadForNewVersion } from "./components/ErrorBoundary.jsx";
import "./styles.css";

// Web font is loaded without blocking the first paint: if the font CDN is slow or blocked the app still
// renders right away with the system font (a render-blocking <link> in index.html caused a long white screen).
const font = document.createElement("link");
font.rel = "stylesheet";
font.href = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap";
document.head.appendChild(font);

// A page chunk from an older deploy can't be downloaded any more: reload once to get the new version.
window.addEventListener("vite:preloadError", (e) => {
  if (reloadForNewVersion()) e.preventDefault();
});
window.addEventListener("unhandledrejection", (e) => {
  if (isChunkLoadError(e.reason)) reloadForNewVersion();
});

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <ErrorBoundary variant="app">
      <UIProvider>
        <App />
      </UIProvider>
    </ErrorBoundary>
  </React.StrictMode>
);

// The app rendered: allow a future one-time reload for the next deploy.
setTimeout(markAppHealthy, 10000);
