const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

export async function sendChatMessage(question) {
  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!response.ok) throw new Error(`Chat request failed: ${response.status}`);
  return response.json();
}

export async function fetchDashboard() {
  const response = await fetch(`${API_URL}/dashboard`);
  if (!response.ok) throw new Error(`Dashboard request failed: ${response.status}`);
  return response.json();
}
