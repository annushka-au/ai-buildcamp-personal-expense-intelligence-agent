import { useState } from "react";
import ChatView from "./ChatView";
import DashboardView from "./DashboardView";
import "./App.css";

function App() {
  const [view, setView] = useState("chat");

  return (
    <div className="app">
      <header className="app-header">
        <h1>💰 Personal Expense Intelligence Agent</h1>
        <nav>
          <button
            className={view === "chat" ? "active" : ""}
            onClick={() => setView("chat")}
          >
            Chat
          </button>
          <button
            className={view === "dashboard" ? "active" : ""}
            onClick={() => setView("dashboard")}
          >
            Dashboard
          </button>
        </nav>
      </header>

      <main>{view === "chat" ? <ChatView /> : <DashboardView />}</main>
    </div>
  );
}

export default App;
