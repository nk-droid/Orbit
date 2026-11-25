package com.orbit.app
import org.junit.Assert.*
import org.junit.Test

class EndPhraseAndChecklistTest {
    @Test fun endPhrasesMatchTheWholeNormalisedUtterance() {
        for (text in listOf("Goodbye!", "that's all.", "  That’s ALL  ", "\"Goodbye.\"", "Thanks,   that's all!", "End the conversation?")) assertTrue(text, isEndPhrase(text))
        for (text in listOf("goodbye to my old job", "stop", "", "   ", "say goodbye")) assertFalse(text, isEndPhrase(text))
    }
    @Test fun configHasEndPhrases() { assertTrue(EndPhrases.phrases.isNotEmpty()); assertTrue("goodbye" in EndPhrases.phrases) }
    @Test fun checklistItemsAreOneBasedAndRangeChecked() {
        assertEquals(0, checklistIndex(1, 3)); assertEquals(2, checklistIndex(3, 3))
        assertNull(checklistIndex(0, 3)); assertNull(checklistIndex(4, 3)); assertNull(checklistIndex(null, 3))
        assertNull(checklistIndex("2", 3)); assertNull(checklistIndex(1.5, 3)); assertNull(checklistIndex(51, 100))
    }
    @Test fun manageCardsDeclaresCheckAndUncheck() {
        assertTrue("check" in CardTool.actions && "uncheck" in CardTool.actions); assertEquals(50, CardTool.maxItem)
    }
}
