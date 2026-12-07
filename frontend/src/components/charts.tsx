import { BarChart, LineChart } from "echarts/charts"
import {
  GridComponent,
  TooltipComponent,
} from "echarts/components"
import * as echarts from "echarts/core"
import { CanvasRenderer } from "echarts/renderers"
import ReactEChartsCore from "echarts-for-react/lib/core"
import type { GroupedValue } from "@/types"

// Registers only the chart types/components actually used (bar, line,
// grid, tooltip) against the core renderer, instead of importing all of
// `echarts` (every chart type, every component) - cuts this bundle's
// largest dependency from ~1MB to a fraction of that.
echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, CanvasRenderer])

// dashboard_style.py's CATEGORY_HUES[0] - same indigo the Streamlit
// dashboard's pie charts use for their first category, so a single-series
// bar/line chart here doesn't introduce a color the Streamlit side never
// uses.
const PRIMARY = "#4338ca"

export function CategoryBarChart({ data }: { data: GroupedValue[] }) {
  return (
    <ReactEChartsCore
      echarts={echarts}
      style={{ height: 280 }}
      option={{
        grid: { left: 48, right: 16, top: 16, bottom: 32 },
        tooltip: { trigger: "axis", valueFormatter: (v: number) => `$${v.toFixed(2)}` },
        xAxis: {
          type: "category",
          data: data.map((d) => d.group),
          axisTick: { show: false },
          // Without this, ECharts' auto label-density heuristic hides
          // some category labels (it budgets space using the single
          // widest label, e.g. "subscriptions", across every slot) even
          // when there's plainly room to show all of them.
          axisLabel: { interval: 0 },
        },
        yAxis: { type: "value" },
        series: [
          {
            type: "bar",
            data: data.map((d) => d.value),
            itemStyle: { color: PRIMARY, borderRadius: [4, 4, 0, 0] },
            barMaxWidth: 48,
          },
        ],
      }}
    />
  )
}

export function MonthLineChart({ data }: { data: GroupedValue[] }) {
  return (
    <ReactEChartsCore
      echarts={echarts}
      style={{ height: 280 }}
      option={{
        grid: { left: 48, right: 16, top: 16, bottom: 32 },
        tooltip: { trigger: "axis", valueFormatter: (v: number) => `$${v.toFixed(2)}` },
        xAxis: { type: "category", data: data.map((d) => d.group) },
        yAxis: { type: "value" },
        series: [
          {
            type: "line",
            data: data.map((d) => d.value),
            smooth: true,
            symbolSize: 7,
            lineStyle: { color: PRIMARY, width: 2 },
            itemStyle: { color: PRIMARY },
            areaStyle: { color: PRIMARY, opacity: 0.08 },
          },
        ],
      }}
    />
  )
}
