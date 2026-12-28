import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";
import "./styles/base.css";
import "./styles/home.css";

createRoot(document.getElementById("root") as HTMLElement).render(<App />);
