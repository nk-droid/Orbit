package com.orbit.app

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.patrykandpatrick.vico.compose.cartesian.*
import com.patrykandpatrick.vico.compose.cartesian.axis.*
import com.patrykandpatrick.vico.compose.cartesian.data.*
import com.patrykandpatrick.vico.compose.cartesian.layer.*
import com.patrykandpatrick.vico.compose.common.*
import com.patrykandpatrick.vico.compose.common.component.*
import com.patrykandpatrick.vico.compose.pie.*
import com.patrykandpatrick.vico.compose.pie.data.*
import java.text.NumberFormat
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

private val graphColors = listOf(0xff63d9f5, 0xffb7a5ff, 0xffffb86b, 0xff7de0b0, 0xfff59bc9, 0xff83aaff, 0xffe4dd80, 0xffc5ab93, 0xff64cec4, 0xffc89ff0, 0xfff39086, 0xffa7ccec).map { Color(it) }
private data class GraphSegment(val series: Int, val values: List<Pair<Int, Double>>)
private fun segments(graph: OrbitChart): List<GraphSegment> = buildList {
    graph.series.forEachIndexed { index, series ->
        var chunk = mutableListOf<Pair<Int, Double>>()
        series.values.forEachIndexed { x, y ->
            if (y == null) { if (chunk.isNotEmpty()) add(GraphSegment(index, chunk)); chunk = mutableListOf() }
            else chunk.add(x to y)
        }
        if (chunk.isNotEmpty()) add(GraphSegment(index, chunk))
    }
}

@Composable fun ChartCard(graph: OrbitChart) {
    val glass = orbitGlassPalette()
    val pie = graph.type in listOf("pie", "donut")
    var showData by remember(graph) { mutableStateOf(false) }
    val formatter = remember { NumberFormat.getNumberInstance().apply { maximumFractionDigits = 6 } }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(graph.origin, style = MaterialTheme.typography.labelSmall, color = glass.accent)
        graph.source?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = glass.muted) }
        ProvideVicoTheme(vicoTheme.copy(columnCartesianLayerColors = graphColors.take(4), lineCartesianLayerColors = graphColors.take(4), pieChartColors = graphColors, textColor = glass.muted, lineColor = glass.muted.copy(alpha = 0.22f))) {
            if (pie) PieGraph(graph) else CartesianGraph(graph)
        }
        if (!pie) Text(listOfNotNull(graph.xLabel?.let { "X: $it" }, if (graph.yLabel != null || graph.unit != null) "Y: ${graph.yLabel ?: "Value"}${graph.unit?.let { " ($it)" } ?: ""}" else null).joinToString(" · "), style = MaterialTheme.typography.labelSmall, color = glass.muted)
        (if (pie) graph.labels else graph.series.map { it.name }).forEachIndexed { index, name ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { Box(Modifier.padding(top = 4.dp).size(8.dp).background(graphColors[index], CircleShape)); Text(name, style = MaterialTheme.typography.bodySmall) }
        }
        OrbitButton(onClick = { showData = !showData }) { Text(if (showData) "Hide data" else "Show data") }
        if (showData) {
            Column(Modifier.heightIn(max = 220.dp).verticalScroll(rememberScrollState()).horizontalScroll(rememberScrollState()).semantics { contentDescription = "Chart data table" }, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row { Text(graph.xLabel ?: "Category", Modifier.width(130.dp), style = MaterialTheme.typography.labelSmall); graph.series.forEach { Text(it.name + (graph.unit?.let { unit -> " ($unit)" } ?: ""), Modifier.width(110.dp), style = MaterialTheme.typography.labelSmall) } }
                graph.labels.forEachIndexed { index, label -> Row { Text(label, Modifier.width(130.dp), style = MaterialTheme.typography.bodySmall); graph.series.forEach { series -> Text(series.values[index]?.let { formatter.format(it) } ?: "—", Modifier.width(110.dp), style = MaterialTheme.typography.bodySmall) } } }
            }
        }
    }
}

@Composable private fun PieGraph(graph: OrbitChart) {
    val producer = remember(graph) { PieChartModelProducer() }
    val indices = graph.labels.indices.filter { graph.series[0].values[it]!! > 0 }
    LaunchedEffect(graph) { producer.runTransaction { pieSeries { series(indices.map { graph.series[0].values[it]!! }) } } }
    PieChartHost(chart = rememberPieChart(sliceProvider = PieChart.SliceProvider.series(indices.map { PieChart.Slice(fill = Fill(graphColors[it])) }), innerSize = if (graph.type == "donut") PieSize.Inner.fixed(120.dp) else PieSize.Inner.Zero, spacing = 2.dp), modelProducer = producer, modifier = Modifier.fillMaxWidth().height(250.dp).semantics { contentDescription = "${graph.type} chart. Values are available under Show data." })
}

@Composable private fun CartesianGraph(graph: OrbitChart) {
    val producer = remember(graph) { CartesianChartModelProducer() }
    val chunks = remember(graph) { segments(graph) }
    LaunchedEffect(graph) {
        producer.runTransaction {
            if (graph.type == "bar") columnSeries { graph.series.forEach { row -> val values = row.values.mapIndexedNotNull { index, value -> value?.let { index to it } }; series(x = values.map { it.first }, y = values.map { it.second }) } }
            else lineSeries { chunks.forEach { chunk -> series(x = chunk.values.map { it.first }, y = chunk.values.map { it.second }) } }
        }
    }
    val domain = graph.domain()
    val range = remember(graph) { CartesianLayerRangeProvider.fixed(minX = 0.0, maxX = maxOf(1, graph.labels.lastIndex).toDouble(), minY = domain.first, maxY = domain.second) }
    val compact = remember { android.icu.text.CompactDecimalFormat.getInstance(Locale.getDefault(), android.icu.text.CompactDecimalFormat.CompactStyle.SHORT).apply { maximumFractionDigits = 1 } }
    val vertical = VerticalAxis.rememberStart(valueFormatter = CartesianValueFormatter { _, value, _ -> compact.format(value) })
    val horizontal = HorizontalAxis.rememberBottom(valueFormatter = CartesianValueFormatter { _, value, _ -> val index = value.roundToInt(); if (abs(index - value) < .001) graph.labels.getOrNull(index)?.let { if (it.length > 10) it.take(10) + "…" else it } ?: "" else "" })
    val chart = if (graph.type == "bar") rememberCartesianChart(rememberColumnCartesianLayer(rangeProvider = range), startAxis = vertical, bottomAxis = horizontal)
    else rememberCartesianChart(rememberLineCartesianLayer(lineProvider = LineCartesianLayer.LineProvider.series(chunks.map { chunk ->
        val color = graphColors[chunk.series]
        LineCartesianLayer.Line(fill = LineCartesianLayer.LineFill.single(Fill(color)), areaFill = if (graph.type == "area") LineCartesianLayer.AreaFill.single(Fill(color.copy(alpha = .18f))) else null, pointProvider = LineCartesianLayer.PointProvider.single(LineCartesianLayer.Point(ShapeComponent(Fill(color), CircleShape), 5.dp)))
    }), rangeProvider = range), startAxis = vertical, bottomAxis = horizontal)
    CartesianChartHost(chart = chart, modelProducer = producer, scrollState = rememberVicoScrollState(scrollEnabled = false), modifier = Modifier.fillMaxWidth().height(270.dp).semantics { contentDescription = "${graph.type} chart. Values are available under Show data." })
}
