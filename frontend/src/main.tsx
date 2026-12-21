import { PracticeKitchen } from "./Guest";
import { guest } from "./demo";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/instrument-serif/400.css";
import "@fontsource/instrument-serif/400-italic.css";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import { Desk } from "./Desk";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {guest?<PracticeKitchen><Desk integrated /></PracticeKitchen>:<Desk integrated />}
  </StrictMode>,
);

import "./mobile.css";
if (import.meta.env.PROD && import.meta.env.MODE !== "guest" && import.meta.env.MODE !== "emulator" && "serviceWorker" in navigator) {
  void navigator.serviceWorker.register("/sw.js").catch(() => console.warn("Offline shell unavailable"));
}
