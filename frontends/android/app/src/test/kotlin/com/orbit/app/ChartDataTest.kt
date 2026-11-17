package com.orbit.app

import java.io.File
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class ChartDataTest {
    @Test fun sharedChartVectors() {
        val fixture=Json.parseToJsonElement(File(requireNotNull(System.getProperty("orbit.chartFixtures"))).readText()).jsonObject
        fixture.getValue("valid").jsonArray.forEach { OrbitChart.parse(it.jsonObject.getValue("chart")) }
        fixture.getValue("invalid").jsonArray.forEach { row -> assertThrows(row.toString(), Exception::class.java) { OrbitChart.parse(row.jsonObject.getValue("chart")) } }
    }
    @Test fun zeroDomainAndMissingValuesStayMeaningful() {
        val chart=OrbitChart.parse(Json.parseToJsonElement("""{"type":"line","dataKind":"calculated","labels":["A","B"],"series":[{"name":"Values","values":[0,null]}]}"""))
        assertEquals(-1.0 to 1.0,chart.domain());assertNull(chart.series[0].values[1])
    }
}
