import { useMutation, useQuery } from "@tanstack/react-query"
import { fetchDashboard, fetchHouseholds, sendChatMessage } from "./api"

export function useHouseholds() {
  return useQuery({
    queryKey: ["households"],
    queryFn: fetchHouseholds,
    staleTime: Infinity, // the household list doesn't change during a session
  })
}

export function useDashboard(householdId: string | undefined, isRealData: boolean) {
  return useQuery({
    queryKey: ["dashboard", householdId, isRealData],
    queryFn: () => fetchDashboard(householdId as string, isRealData),
    enabled: Boolean(householdId),
    // Polls on its own every 10s - e.g. the ingestion watcher writing new
    // rows in the background - so the dashboard reflects new data without
    // anyone hitting browser refresh. Only while the tab is actually
    // visible/focused (TanStack Query's default), not wasting requests on
    // a backgrounded tab.
    refetchInterval: 10_000,
  })
}

export function useChatMutation(householdId: string, isRealData: boolean) {
  return useMutation({
    mutationFn: (question: string) => sendChatMessage(question, householdId, isRealData),
  })
}
