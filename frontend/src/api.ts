import type { ChatResponse, DashboardData, Household } from "./types"

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000"

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init)
  if (!response.ok) {
    throw new Error(`${path} failed: ${response.status} ${response.statusText}`)
  }
  return response.json() as Promise<T>
}

export function fetchHouseholds(): Promise<Household[]> {
  return fetchJson<Household[]>("/households")
}

export function fetchDashboard(
  householdId: string,
  isRealData: boolean
): Promise<DashboardData> {
  return fetchJson<DashboardData>(
    `/dashboard?household_id=${encodeURIComponent(householdId)}&is_real_data=${isRealData}`
  )
}

export function sendChatMessage(
  question: string,
  householdId: string,
  isRealData: boolean
): Promise<ChatResponse> {
  return fetchJson<ChatResponse>("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question,
      household_id: householdId,
      is_real_data: isRealData,
    }),
  })
}
