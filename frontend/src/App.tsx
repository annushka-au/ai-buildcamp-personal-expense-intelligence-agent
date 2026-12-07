import { PiggyBank } from "lucide-react"
import { useState } from "react"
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

  return (
    <div className="mx-auto max-w-3xl px-6 py-4">
      <header className="flex items-center justify-between gap-4 border-b pb-3">
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <PiggyBank className="size-5 text-primary" />
          Personal Expense Intelligence Agent
        </h1>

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
      </header>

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
              {/* key={householdId}: switching households must start a
                  fresh chat, not keep a conversation implying the old
                  one's data. */}
              <ChatView key={householdId} householdId={householdId} />
            </TabsContent>
            <TabsContent value="dashboard" className="pt-4">
              <DashboardView householdId={householdId} />
            </TabsContent>
          </Tabs>
        )}
      </main>
    </div>
  )
}

export default App
