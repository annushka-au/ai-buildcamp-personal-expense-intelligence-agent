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
  })
}

export function useChatMutation(householdId: string, isRealData: boolean) {
  return useMutation({
    mutationFn: (question: string) => sendChatMessage(question, householdId, isRealData),
  })
}
