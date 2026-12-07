// Mirrors api.py's response shapes exactly - see agent.py for where each
// field actually comes from.

export interface Household {
  id: string
  name: string
}

export interface ToolCall {
  name: string
  args: Record<string, unknown>
  result: unknown
}

export interface ChatResponse {
  answer: string
  tool_calls: ToolCall[]
}

export interface GroupedValue {
  group: string
  value: number
}

export interface RecurringCharge {
  merchant: string
  category: string
  occurrences: { date: string; total: number }[]
  avg_amount: number
  total_amount: number
}

export interface BudgetCategory {
  category: string
  budget: number
  actual: number
  pct_used: number | null
  over_budget: boolean
}

export interface BudgetComparison {
  month: string | null
  categories: BudgetCategory[]
}

export interface Anomaly {
  id: string
  date: string
  merchant: string
  category: string
  description: string
  total: number
  category_baseline: number
  multiple: number
}

export interface DashboardData {
  by_category: GroupedValue[]
  by_month: GroupedValue[]
  recurring: RecurringCharge[]
  budget: BudgetComparison
  anomalies: Anomaly[]
}
