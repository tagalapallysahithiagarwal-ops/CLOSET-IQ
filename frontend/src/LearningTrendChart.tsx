import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type TrendPoint = { label: string; score: number }

export default function LearningTrendChart({ data }: { data: TrendPoint[] }) {
  return (
    <div className="score-chart-wrap" role="img" aria-label="Assessment answer accuracy over saved attempts">
      <ResponsiveContainer width="100%" height={150}>
        <LineChart data={data} margin={{ top: 8, right: 8, bottom: 3, left: 0 }}>
          <CartesianGrid stroke="#ebe8e1" vertical={false} />
          <XAxis dataKey="label" tick={{ fontSize: 7, fill: '#92938b' }} tickLine={false} axisLine={false} />
          <YAxis domain={[0, 100]} ticks={[0, 50, 100]} width={28} tick={{ fontSize: 7, fill: '#92938b' }} tickLine={false} axisLine={false} />
          <Tooltip formatter={(value) => [`${value}%`, 'Answer accuracy']} contentStyle={{ border: '1px solid #e8e5de', fontSize: 10 }} />
          <Line type="monotone" dataKey="score" stroke="#a65d43" strokeWidth={2} dot={{ r: 3, fill: '#fff', stroke: '#a65d43', strokeWidth: 1.5 }} activeDot={{ r: 4 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
