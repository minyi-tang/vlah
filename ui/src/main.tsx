import "@fontsource-variable/newsreader/opsz.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App.tsx";
import "./styles.css";
import "./city.css";

const root_element = document.getElementById("root");
if (!root_element) {
  throw new Error("The observatory root element is missing.");
} else {
  createRoot(root_element).render(<StrictMode><App /></StrictMode>);
}
