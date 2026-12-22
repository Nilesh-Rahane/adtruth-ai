import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

if (typeof window !== "undefined" && window.parent && window.parent !== window) {
  const sendFrameHeight = () => {
    const height = Math.max(window.innerHeight || 860, 760);
    window.parent.postMessage(
      { isStreamlitMessage: true, type: "streamlit:setFrameHeight", height },
      "*"
    );
  };

  window.parent.postMessage(
    { isStreamlitMessage: true, type: "streamlit:componentReady", apiVersion: 1 },
    "*"
  );
  sendFrameHeight();

  window.addEventListener("resize", sendFrameHeight);
  window.addEventListener("message", (event) => {
    if (event?.data?.type === "streamlit:render") {
      sendFrameHeight();
    }
  });
}
