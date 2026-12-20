import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/anybody/standard.css";
import "@fontsource-variable/atkinson-hyperlegible-next/index.css";
import "chessground/assets/chessground.base.css";
import "chessground/assets/chessground.cburnett.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/board.css";
import "./styles/screens.css";
import "./styles/review.css";
import "./styles/profile.css";
import "./styles/training.css";
import "./styles/lessons.css";
import { App } from "./app/App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
