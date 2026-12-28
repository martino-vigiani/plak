import { createRoot } from "react-dom/client";
import { loadLanguage } from "./i18n.ts";
import "./styles/base.css";
import "./styles/home.css";

await loadLanguage();
const { App } = await import("./App.tsx");
createRoot(document.getElementById("root") as HTMLElement).render(<App />);
