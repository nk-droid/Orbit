import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { chartDomain, chartOrigins, type OrbitChart } from '../lib/chart-data'

const colors = ['#63d9f5', '#b7a5ff', '#ffb86b', '#7de0b0', '#f59bc9', '#83aaff', '#e4dd80', '#c5ab93', '#64cec4', '#c89ff0', '#f39086', '#a7ccec']
const number = (value: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }).format(value)
export default function ChartCard({ chart, expanded = false }: { chart: OrbitChart; expanded?: boolean }) {
  const pie = chart.type === 'pie' || chart.type === 'donut'
  const rows = chart.labels.map((label, index) => ({ label, ...Object.fromEntries(chart.series.map((series, i) => [`s${i}`, series.values[index]])) }))
  const tooltip = <Tooltip contentStyle={{ background: '#101a28', border: '1px solid #63d9f550', borderRadius: 6, color: '#e2eff9' }} labelStyle={{ color: '#e2eff9' }} formatter={value => typeof value === 'number' ? `${number(value)}${chart.unit ? ` ${chart.unit}` : ''}` : 'Missing'} />
  const axes = <><CartesianGrid stroke="#c0dbef20" vertical={false} /><XAxis dataKey="label" tick={{ fill: '#a6bbc9', fontSize: 10 }} tickFormatter={value => String(value).length > 10 ? String(value).slice(0, 10) + '…' : String(value)} minTickGap={20} /><YAxis domain={chartDomain(chart)} tick={{ fill: '#a6bbc9', fontSize: 10 }} width={58} tickFormatter={value => new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(value)} />{tooltip}</>
  const common = { data: rows, margin: { top: 14, right: 12, bottom: 4, left: 0 }, accessibilityLayer: true }
  return <figure className="orbit-chart" aria-label={`${chart.type} chart: ${chart.series.map(series => series.name).join(', ')}`}>
    <figcaption className="chart-origin">{chartOrigins[chart.dataKind]}{chart.source && <span>{chart.source}</span>}</figcaption>
    <div className="chart-canvas"><ResponsiveContainer width="100%" height="100%" minWidth={0} initialDimension={{ width: 460, height: 270 }}>
      {pie ? <PieChart accessibilityLayer><Pie data={chart.labels.map((label, index) => ({ label, value: chart.series[0].values[index] }))} nameKey="label" dataKey="value" innerRadius={chart.type === 'donut' ? '55%' : 0} outerRadius="85%" stroke="#0e1823" strokeWidth={2} isAnimationActive={false}>{chart.labels.map((label, index) => <Cell key={label} fill={colors[index % colors.length]} />)}</Pie>{tooltip}</PieChart>
        : chart.type === 'bar' ? <BarChart {...common}>{axes}{chart.series.map((series, index) => <Bar key={series.name} dataKey={`s${index}`} name={series.name} fill={colors[index]} radius={[3, 3, 0, 0]} isAnimationActive={false} />)}</BarChart>
        : chart.type === 'area' ? <AreaChart {...common}>{axes}{chart.series.map((series, index) => <Area key={series.name} dataKey={`s${index}`} name={series.name} type="linear" stroke={colors[index]} fill={colors[index]} fillOpacity={0.18} baseValue={0} connectNulls={false} isAnimationActive={false} />)}</AreaChart>
        : <LineChart {...common}>{axes}{chart.series.map((series, index) => <Line key={series.name} dataKey={`s${index}`} name={series.name} type="linear" stroke={colors[index]} strokeWidth={2} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />)}</LineChart>}
    </ResponsiveContainer></div>
    {!pie && (chart.xLabel || chart.yLabel || chart.unit) && <p className="chart-axes">{[chart.xLabel && `X: ${chart.xLabel}`, (chart.yLabel || chart.unit) && `Y: ${chart.yLabel || 'Value'}${chart.unit ? ` (${chart.unit})` : ''}`].filter(Boolean).join(' · ')}</p>}
    <ul className="chart-legend">{(pie ? chart.labels : chart.series.map(series => series.name)).map((label, index) => <li key={label}><i style={{ background: colors[index % colors.length] }} />{label}</li>)}</ul>
    <details className="chart-data" open={expanded || undefined}><summary>Show data{chart.unit ? ` · ${chart.unit}` : ''}</summary><div tabIndex={0} role="region" aria-label="Chart data table"><table><caption>{chartOrigins[chart.dataKind]}</caption><thead><tr><th>{chart.xLabel || 'Category'}</th>{chart.series.map(series => <th key={series.name}>{series.name}{chart.unit ? ` (${chart.unit})` : ''}</th>)}</tr></thead><tbody>{chart.labels.map((label, index) => <tr key={label}><th scope="row">{label}</th>{chart.series.map(series => <td key={series.name}>{series.values[index] === null ? '—' : number(series.values[index]!)}</td>)}</tr>)}</tbody></table></div></details>
  </figure>
}
