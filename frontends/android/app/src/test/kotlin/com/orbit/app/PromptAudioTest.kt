package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

class PromptAudioTest {
    private val journey = Json.parseToJsonElement(File(System.getProperty("orbit.accountJourney")).readText()).jsonObject.mapValues { it.value.jsonPrimitive.content }

    @Test fun onlyOrbitsFixedPromptsMayUseTheCloudVoice() {
        val allowed = PromptAudio.prompts(journey)
        assertTrue("Hello. I’m Orbit. What should I call you?" in allowed)
        assertTrue(journey.values.all { it in allowed })
        for (text in listOf("Asha", "asha@example.invalid", "Synthetic-password-1!", "What’s your email? asha")) assertFalse(text, text in allowed)
    }

    @Test fun readsWavAndRawPcm() {
        val pcm = byteArrayOf(1, 0, 2, 0)
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN).apply {
            put("RIFF".toByteArray()); putInt(36 + pcm.size); put("WAVE".toByteArray()); put("fmt ".toByteArray()); putInt(16)
            putShort(1); putShort(1); putInt(22_050); putInt(44_100); putShort(2); putShort(16); put("data".toByteArray()); putInt(pcm.size)
        }.array()
        val (rate, data) = PromptAudio.pcm(header + pcm, "audio/wav")
        assertEquals(22_050, rate); assertArrayEquals(pcm, data)
        val (rawRate, raw) = PromptAudio.pcm(pcm, "audio/L16;codec=pcm;rate=24000")
        assertEquals(24_000, rawRate); assertArrayEquals(pcm, raw)
    }
}
