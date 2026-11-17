package com.orbit.app

import org.junit.Assert.*
import org.junit.Test

class ChromeDestinationTest {
    @Test fun opensChromeOrAWebsite() {
        assertNull(ChromeDestination.resolve("open"))
        assertEquals("https://github.com", ChromeDestination.resolve("open", "github.com"))
        assertEquals("https://example.com", ChromeDestination.resolve("open", "HTTPS://example.com"))
        assertEquals("https://example.com/path?a=1", ChromeDestination.resolve("open", "https://example.com/path?a=1"))
        assertEquals("http://localhost:8000", ChromeDestination.resolve("open", "http://localhost:8000"))
    }
    @Test fun encodesSearchWithoutInterpretingItAsAnIntent() {
        assertEquals("https://www.google.com/search?q=caf%C3%A9s+%26+tea", ChromeDestination.resolve("search", query = "cafés & tea"))
    }
    @Test fun rejectsScriptFileIntentCredentialsAndConflictingArguments() {
        for (url in listOf("javascript:alert(1)", "intent://scan/#Intent;scheme=zxing;end", "file:///data/private", "data:text/html,hello", "https://user:password@example.com", "https://", "https://exa mple.com", "https://example.com:99999")) {
            assertThrows(url, Exception::class.java) { ChromeDestination.resolve("open", url) }
        }
        assertThrows(Exception::class.java) { ChromeDestination.resolve("search", query = " ") }
        assertThrows(Exception::class.java) { ChromeDestination.resolve("open", "example.com", "search too") }
        assertThrows(Exception::class.java) { ChromeDestination.resolve("search", "example.com", "query") }
    }
}
