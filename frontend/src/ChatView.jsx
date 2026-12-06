import { useState } from "react";
import { sendChatMessage } from "./api";

// Agent answers use simple **bold** markdown - not full markdown, just
// enough to render without showing the raw asterisks.
function renderWithBold(text) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      part
    )
  );
}

export default function ChatView({ householdId }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    const question = input.trim();
    if (!question || loading) return;

    setMessages((prev) => [...prev, { role: "user", content: question }]);
    setInput("");
    setLoading(true);

    try {
      const { answer, tool_calls } = await sendChatMessage(question, householdId);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: answer, toolCalls: tool_calls },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: `Error: ${err.message}`, toolCalls: [] },
      ]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="chat-view">
      <div className="messages">
        {messages.map((msg, i) => (
          <div key={i} className={`message ${msg.role}`}>
            <p>{renderWithBold(msg.content)}</p>
            {msg.toolCalls?.length > 0 && (
              <details>
                <summary>
                  🔧 Tools called: {msg.toolCalls.map((tc) => tc.name).join(", ")}
                </summary>
                {msg.toolCalls.map((tc, j) => (
                  <pre key={j}>{JSON.stringify(tc, null, 2)}</pre>
                ))}
              </details>
            )}
          </div>
        ))}
        {loading && <div className="message assistant">Thinking…</div>}
      </div>

      <form onSubmit={handleSubmit} className="chat-input">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="e.g. Why were my expenses unusually high in September?"
          disabled={loading}
        />
        <button type="submit" disabled={loading}>
          Send
        </button>
      </form>
    </div>
  );
}
