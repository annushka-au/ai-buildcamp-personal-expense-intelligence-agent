import type { ColumnDef } from "@tanstack/react-table"
import { AlertTriangle, Download, FileDown, Loader2 } from "lucide-react"
import { useRef, useState } from "react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { CategoryBarChart, MonthLineChart } from "@/components/charts"
import { DataTable } from "@/components/data-table"
import { downloadCsv } from "@/lib/csv"
import { useDashboard } from "./hooks"
import type { Anomaly, BudgetCategory, DashboardData, RecurringCharge } from "./types"

const money = (n: number) => `$${n.toFixed(2)}`

// Plain ColumnDef<T> object literals, not createColumnHelper<T>() - a
// table that mixes string/number/boolean column value types (every table
// below does) hits TanStack Table's per-column TValue inference when built
// via the helper; typing the array itself as ColumnDef<T>[] and reading
// each cell's value with an explicit getValue<...>() sidesteps it. The
// standard shadcn/ui data-table pattern for exactly this case.
const budgetColumns: ColumnDef<BudgetCategory>[] = [
  { accessorKey: "category", header: "Category" },
  {
    accessorKey: "budget",
    header: "Budget",
    cell: (c) => money(c.getValue<number>()),
  },
  {
    accessorKey: "actual",
    header: "Actual",
    cell: (c) => money(c.getValue<number>()),
  },
  {
    accessorKey: "pct_used",
    header: "% used",
    cell: (c) => {
      const v = c.getValue<number | null>()
      return v === null ? "—" : `${v}%`
    },
  },
  {
    accessorKey: "over_budget",
    header: "Status",
    cell: (c) =>
      c.getValue<boolean>() ? (
        <Badge variant="destructive">Over budget</Badge>
      ) : (
        <Badge variant="secondary">OK</Badge>
      ),
  },
]

const anomalyColumns: ColumnDef<Anomaly>[] = [
  { accessorKey: "date", header: "Date" },
  { accessorKey: "merchant", header: "Merchant" },
  { accessorKey: "category", header: "Category" },
  {
    accessorKey: "total",
    header: "Total",
    cell: (c) => money(c.getValue<number>()),
  },
  {
    accessorKey: "category_baseline",
    header: "Typical for category",
    cell: (c) => money(c.getValue<number>()),
  },
  {
    accessorKey: "multiple",
    header: "× typical",
    cell: (c) => <Badge variant="outline">{c.getValue<number>().toFixed(2)}x</Badge>,
  },
]

const recurringColumns: ColumnDef<RecurringCharge>[] = [
  { accessorKey: "merchant", header: "Merchant" },
  { accessorKey: "category", header: "Category" },
  {
    id: "occurrences",
    header: "Occurrences",
    accessorFn: (r) => r.occurrences.length,
  },
  {
    accessorKey: "avg_amount",
    header: "Avg amount",
    cell: (c) => money(c.getValue<number>()),
  },
  {
    accessorKey: "total_amount",
    header: "Total",
    cell: (c) => money(c.getValue<number>()),
  },
]

function exportBudgetCsv(data: DashboardData["budget"]) {
  downloadCsv(
    `budget-vs-actual${data.month ? `-${data.month}` : ""}.csv`,
    ["Category", "Budget", "Actual", "% used", "Over budget"],
    data.categories.map((c) => [
      c.category,
      c.budget,
      c.actual,
      c.pct_used ?? "",
      c.over_budget ? "Yes" : "No",
    ])
  )
}

function exportAnomaliesCsv(data: Anomaly[]) {
  downloadCsv(
    "anomalies.csv",
    ["Date", "Merchant", "Category", "Total", "Typical for category", "Multiple"],
    data.map((a) => [
      a.date,
      a.merchant,
      a.category,
      a.total,
      a.category_baseline,
      a.multiple,
    ])
  )
}

function exportRecurringCsv(data: RecurringCharge[]) {
  downloadCsv(
    "recurring-charges.csv",
    ["Merchant", "Category", "Occurrences", "Avg amount", "Total"],
    data.map((r) => [
      r.merchant,
      r.category,
      r.occurrences.length,
      r.avg_amount,
      r.total_amount,
    ])
  )
}

function CsvExportButton({ onClick }: { onClick: () => void }) {
  return (
    <Button variant="outline" size="sm" onClick={onClick} data-pdf-exclude>
      <Download className="size-3.5" />
      Export CSV
    </Button>
  )
}

function SectionSkeleton() {
  return (
    <div className="space-y-2">
      <Skeleton className="h-6 w-40" />
      <Skeleton className="h-48 w-full" />
    </div>
  )
}

export default function DashboardView({
  householdId,
  isRealData,
}: {
  householdId: string
  isRealData: boolean
}) {
  const { data, isPending, isError, error } = useDashboard(householdId, isRealData)
  const dashboardRef = useRef<HTMLDivElement>(null)
  const [isExportingPdf, setIsExportingPdf] = useState(false)

  async function handleExportPdf() {
    if (!dashboardRef.current) return
    setIsExportingPdf(true)
    try {
      // Dynamically imported, not a top-level import - html2canvas + jsPDF
      // are the single heaviest dependency in this app and only needed for
      // this one rarely-used button; this keeps them out of the initial
      // bundle entirely until someone actually clicks "Export PDF".
      const { exportElementToPdf } = await import("@/lib/pdf")
      await exportElementToPdf(
        dashboardRef.current,
        `dashboard-${householdId}-${isRealData ? "real" : "demo"}.pdf`
      )
    } finally {
      setIsExportingPdf(false)
    }
  }

  if (isError) {
    return (
      <Alert variant="destructive">
        <AlertTriangle className="size-4" />
        <AlertTitle>Couldn't load the dashboard</AlertTitle>
        <AlertDescription>{error.message}</AlertDescription>
      </Alert>
    )
  }

  if (isPending) {
    return (
      <div className="space-y-6">
        <SectionSkeleton />
        <SectionSkeleton />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-end">
        <Button variant="outline" size="sm" onClick={handleExportPdf} disabled={isExportingPdf}>
          {isExportingPdf ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <FileDown className="size-3.5" />
          )}
          Export PDF report
        </Button>
      </div>

      <div ref={dashboardRef} className="space-y-6 bg-background">
        <Card>
          <CardHeader>
            <CardTitle>Spend by category</CardTitle>
          </CardHeader>
          <CardContent>
            <CategoryBarChart data={data.by_category} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Spend by month</CardTitle>
          </CardHeader>
          <CardContent>
            <MonthLineChart data={data.by_month} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>
              Budget vs. actual
              {data.budget.month ? ` (${data.budget.month})` : ""}
            </CardTitle>
            <CardAction>
              <CsvExportButton onClick={() => exportBudgetCsv(data.budget)} />
            </CardAction>
          </CardHeader>
          <CardContent>
            <DataTable
              columns={budgetColumns}
              data={data.budget.categories}
              getRowClassName={(row) => (row.over_budget ? "bg-destructive/5" : undefined)}
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Anomalies</CardTitle>
            {data.anomalies.length > 0 && (
              <CardAction>
                <CsvExportButton onClick={() => exportAnomaliesCsv(data.anomalies)} />
              </CardAction>
            )}
          </CardHeader>
          <CardContent className="space-y-4">
            {data.anomalies.length > 0 ? (
              <Alert>
                <AlertTriangle className="size-4" />
                <AlertDescription>
                  {data.anomalies.length} transaction(s) are unusually large for their
                  category (3x+ the household's own typical spend in that category).
                </AlertDescription>
              </Alert>
            ) : (
              <p className="text-sm text-muted-foreground">
                No anomalies detected - every transaction is in line with this
                household's own typical spending per category.
              </p>
            )}
            {data.anomalies.length > 0 && (
              <DataTable columns={anomalyColumns} data={data.anomalies} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recurring charges</CardTitle>
            <CardAction>
              <CsvExportButton onClick={() => exportRecurringCsv(data.recurring)} />
            </CardAction>
          </CardHeader>
          <CardContent>
            <DataTable columns={recurringColumns} data={data.recurring} />
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
