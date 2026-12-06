import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fetchDashboard } from "./api";

export default function DashboardView({ householdId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    setData(null);
    fetchDashboard(householdId).then(setData).catch((err) => setError(err.message));
  }, [householdId]);

  if (error) return <p className="error">Error: {error}</p>;
  if (!data) return <p>Loading…</p>;

  return (
    <div className="dashboard-view">
      <section>
        <h2>Spend by category</h2>
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data.by_category}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="group" />
            <YAxis />
            <Tooltip />
            <Bar dataKey="value" fill="#4f46e5" />
          </BarChart>
        </ResponsiveContainer>
      </section>

      <section>
        <h2>Spend by month</h2>
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={data.by_month}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="group" />
            <YAxis />
            <Tooltip />
            <Line type="monotone" dataKey="value" stroke="#4f46e5" />
          </LineChart>
        </ResponsiveContainer>
      </section>

      <section>
        <h2>Recurring charges</h2>
        {data.recurring.length === 0 ? (
          <p>No recurring charges detected yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Merchant</th>
                <th>Category</th>
                <th>Occurrences</th>
                <th>Avg amount</th>
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {data.recurring.map((r) => (
                <tr key={r.merchant}>
                  <td>{r.merchant}</td>
                  <td>{r.category}</td>
                  <td>{r.occurrences.length}</td>
                  <td>${r.avg_amount.toFixed(2)}</td>
                  <td>${r.total_amount.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
