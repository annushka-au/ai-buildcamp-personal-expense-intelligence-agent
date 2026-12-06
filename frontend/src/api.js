const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

export async function fetchHouseholds() {
  const response = await fetch(`${API_URL}/households`);
  if (!response.ok) throw new Error(`Households request failed: ${response.status}`);
  return response.json();
}

export async function sendChatMessage(question, householdId) {
  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, household_id: householdId }),
  });
  if (!response.ok) throw new Error(`Chat request failed: ${response.status}`);
  return response.json();
}

export async function fetchDashboard(householdId) {
  const response = await fetch(
    `${API_URL}/dashboard?household_id=${encodeURIComponent(householdId)}`
  );
  if (!response.ok) throw new Error(`Dashboard request failed: ${response.status}`);
  return response.json();
}
