import {
  type ColumnDef,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

interface DataTableProps<TData> {
  // `any` here, not a generic TValue, deliberately - a table's columns
  // routinely mix value types (string, number, ...) in one array, and
  // ColumnDef<TData, TValue> can't express a heterogeneous array under one
  // TValue without exactly this relaxation (the standard shadcn/ui
  // data-table pattern).
  columns: ColumnDef<TData, any>[]
  data: TData[]
  getRowClassName?: (row: TData) => string | undefined
}

// A thin, reusable bridge between TanStack Table (headless logic - sorting,
// row models, column defs) and shadcn/ui's styled <Table> primitives.
// DashboardView's three tables (budget, anomalies, recurring) each just
// supply their own column definitions.
export function DataTable<TData>({
  columns,
  data,
  getRowClassName,
}: DataTableProps<TData>) {
  const table = useReactTable({
    data,
    columns,
    getCoreRowModel: getCoreRowModel(),
  })

  return (
    <Table>
      <TableHeader>
        {table.getHeaderGroups().map((headerGroup) => (
          <TableRow key={headerGroup.id}>
            {headerGroup.headers.map((header) => (
              <TableHead key={header.id}>
                {header.isPlaceholder
                  ? null
                  : flexRender(
                      header.column.columnDef.header,
                      header.getContext()
                    )}
              </TableHead>
            ))}
          </TableRow>
        ))}
      </TableHeader>
      <TableBody>
        {table.getRowModel().rows.length === 0 ? (
          <TableRow>
            <TableCell colSpan={columns.length} className="h-16 text-center text-muted-foreground">
              No data.
            </TableCell>
          </TableRow>
        ) : (
          table.getRowModel().rows.map((row) => (
            <TableRow key={row.id} className={getRowClassName?.(row.original)}>
              {row.getVisibleCells().map((cell) => (
                <TableCell key={cell.id}>
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </TableCell>
              ))}
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  )
}
