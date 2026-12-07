import { Loader2, Send, Wrench } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { useChatMutation } from "./hooks"
import type { ToolCall } from "./types"

interface Message {
  role: "user" | "assistant"
  content: string
  toolCalls?: ToolCall[]
}

// Agent answers use simple **bold** markdown - not full markdown, just
// enough to render without showing the raw asterisks.
function renderWithBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g)
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      part
    )
  )
}

function ToolCallPanel({ toolCalls }: { toolCalls: ToolCall[] }) {
  return (
    <Collapsible className="mt-2">
      <CollapsibleTrigger className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground">
        <Wrench className="size-3.5" />
        Tools called: {toolCalls.map((tc) => tc.name).join(", ")}
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-2 space-y-2">
        {toolCalls.map((tc, i) => (
          <pre
            key={i}
            className="overflow-x-auto rounded-md bg-muted p-3 text-xs"
          >
            <span className="font-semibold">{tc.name}</span>
            {"\n"}
            {JSON.stringify({ args: tc.args, result: tc.result }, null, 2)}
          </pre>
        ))}
      </CollapsibleContent>
    </Collapsible>
  )
}

export default function ChatView({
  householdId,
  isRealData,
}: {
  householdId: string
  isRealData: boolean
}) {
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState("")
  const chat = useChatMutation(householdId, isRealData)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages, chat.isPending])

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const question = input.trim()
    if (!question || chat.isPending) return

    setMessages((prev) => [...prev, { role: "user", content: question }])
    setInput("")

    chat.mutate(question, {
      onSuccess: ({ answer, tool_calls }) => {
        setMessages((prev) => [
          ...prev,
          { role: "assistant", content: answer, toolCalls: tool_calls },
        ])
      },
      onError: (err) => {
        setMessages((prev) => [
          ...prev,
          { role: "assistant", content: `Error: ${err.message}`, toolCalls: [] },
        ])
      },
    })
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex min-h-[320px] flex-col gap-3">
        {messages.map((msg, i) => (
          <Card
            key={i}
            className={
              msg.role === "user"
                ? "ml-auto max-w-[80%] bg-primary text-primary-foreground"
                : "mr-auto max-w-[80%]"
            }
          >
            <CardContent className="px-4 py-3">
              <p className="whitespace-pre-wrap text-sm">
                {renderWithBold(msg.content)}
              </p>
              {msg.toolCalls && msg.toolCalls.length > 0 && (
                <ToolCallPanel toolCalls={msg.toolCalls} />
              )}
            </CardContent>
          </Card>
        ))}
        {chat.isPending && (
          <Card className="mr-auto max-w-[80%]">
            <CardContent className="flex items-center gap-2 px-4 py-3 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              Thinking…
            </CardContent>
          </Card>
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleSubmit} className="flex gap-2">
        <Input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="e.g. Why were my expenses unusually high in September?"
          disabled={chat.isPending}
        />
        <Button type="submit" disabled={chat.isPending}>
          <Send className="size-4" />
          Send
        </Button>
      </form>
    </div>
  )
}
