import { PiggyBank } from "lucide-react"
import { useState } from "react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Skeleton } from "@/components/ui/skeleton"
import ChatView from "./ChatView"
import DashboardView from "./DashboardView"
import { useHouseholds } from "./hooks"

function App() {
  const { data: households, isPending } = useHouseholds()
  // Explicit selection only; the default (first household) is derived
  // below rather than synced into state via an effect, which would
  // trigger an extra render for no benefit.
  const [selectedId, setSelectedId] = useState<string>()
  const householdId = selectedId ?? households?.[0]?.id

  // Defaults to demo data - same reasoning as agent.py's
  // is_real_data=False default: never silently land on a real
  // household's data as the fallback.
  const [dataSource, setDataSource] = useState<"demo" | "real">("demo")
  const isRealData = dataSource === "real"

  return (
    <div className="mx-auto max-w-3xl px-6 py-4">
      <header className="flex items-center justify-between gap-4 border-b pb-3">
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <PiggyBank className="size-5 text-primary" />
          Personal Expense Intelligence Agent
        </h1>

        <div className="flex items-center gap-2">
          <Select
            value={dataSource}
            onValueChange={(v) => setDataSource(v as "demo" | "real")}
          >
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="demo">Demo data</SelectItem>
              <SelectItem value="real">Real data</SelectItem>
            </SelectContent>
          </Select>

          {isPending || !households ? (
            <Skeleton className="h-9 w-56" />
          ) : (
            <Select value={householdId} onValueChange={setSelectedId}>
              <SelectTrigger className="w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {households.map((h) => (
                  <SelectItem key={h.id} value={h.id}>
                    {h.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </div>
      </header>

      {/* Pink, not red - this isn't an error state, it's the same loud
          "you're on real data" signal the Streamlit sidebar's Demo/Real
          switch uses (--live in index.css), so the two interfaces agree
          on what "real data" looks like, not just what it says. */}
      <Alert
        className={
          isRealData
            ? "mt-3 border-live/50 bg-live/10 py-2 text-live [&_[data-slot=alert-description]]:text-live"
            : "mt-3 py-2"
        }
      >
        <AlertDescription>
          {isRealData
            ? "🔴 REAL DATA - this household's actual spending, answered locally (never a paid LLM)."
            : "🟢 DEMO DATA - the seeded synthetic dataset, for testing/presentation."}
        </AlertDescription>
      </Alert>

      <main className="py-6">
        {!householdId ? (
          <p className="text-sm text-muted-foreground">Loading households…</p>
        ) : (
          <Tabs defaultValue="chat">
            <TabsList>
              <TabsTrigger value="chat">Chat</TabsTrigger>
              <TabsTrigger value="dashboard">Dashboard</TabsTrigger>
            </TabsList>
            <TabsContent value="chat" className="pt-4">
              {/* key includes dataSource too: switching household OR
                  data source must start a fresh chat, not keep a
                  conversation implying the old one's data/source. */}
              <ChatView
                key={`${householdId}-${dataSource}`}
                householdId={householdId}
                isRealData={isRealData}
              />
            </TabsContent>
            <TabsContent value="dashboard" className="pt-4">
              <DashboardView householdId={householdId} isRealData={isRealData} />
            </TabsContent>
          </Tabs>
        )}
      </main>
    </div>
  )
}

export default App
