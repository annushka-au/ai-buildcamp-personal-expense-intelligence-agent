import { useEffect, useState } from "react";
import ChatView from "./ChatView";
import DashboardView from "./DashboardView";
import { fetchHouseholds } from "./api";
import "./App.css";

function App() {
  const [view, setView] = useState("chat");
  const [households, setHouseholds] = useState([]);
  const [householdId, setHouseholdId] = useState(null);

  useEffect(() => {
    fetchHouseholds().then((list) => {
      setHouseholds(list);
      if (list.length > 0) setHouseholdId(list[0].id);
    });
  }, []);

  function handleHouseholdChange(e) {
    setHouseholdId(e.target.value);
  }

  return (
    <div className="app">
      <header className="app-header">
        <h1>💰 Personal Expense Intelligence Agent</h1>
        <div className="header-controls">
          <select value={householdId ?? ""} onChange={handleHouseholdChange}>
            {households.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name}
              </option>
            ))}
          </select>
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
        </div>
      </header>

      <main>
        {!householdId ? (
          <p>Loading households…</p>
        ) : view === "chat" ? (
          // key={householdId}: switching households must start a fresh
          // chat, not keep a conversation that implies the old one's data.
          <ChatView key={householdId} householdId={householdId} />
        ) : (
          <DashboardView householdId={householdId} />
        )}
      </main>
    </div>
  );
}

export default App;
