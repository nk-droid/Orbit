package com.orbit.app

/** Pure validation keeps unsupported privacy/window targets from silently becoming normal tabs. */
data class ChromeRequest(val action: String, val destination: String?) {
    companion object {
        val actions = listOf("capabilities", "profiles", "open", "search", "new_tab", "new_window", "navigate")
        val modes = listOf("current", "default", "profile", "guest")
        /** Chrome intent extras: every tab Orbit opens carries its application id; navigate reuses that tab instead of creating one. */
        fun tabExtras(action: String, applicationId: String): Map<String, Any> =
            mapOf("com.android.browser.application_id" to applicationId, "create_new_tab" to (action != "navigate"))
        fun parse(args: Map<String, Any?>): ChromeRequest {
            require(args.keys.all { it in listOf("action", "mode", "profile", "url", "query") } && args.values.all { it is String }) { "Unsupported Chrome arguments." }
            val action = args["action"] as? String
            require(action in actions) { "Choose a supported Chrome action." }
            val mode = args["mode"] as? String ?: if (args.containsKey("profile")) "profile" else "current"
            require(mode in modes) { "Choose a supported Chrome mode." }
            require(if (mode == "profile") !TextRules.isBlank(args["profile"] as? String) && TextRules.length(args["profile"] as String) <= 120 else !args.containsKey("profile")) { "A profile name requires mode=profile." }
            if (action == "capabilities" || action == "profiles") {
                require(args.keys.all { it == "action" || it == "mode" } && mode == "current") { "Capability/profile queries take only action." }
                return ChromeRequest(action, null)
            }
            require(mode != "guest" && mode != "profile") { "Chrome on Android has one profile and no Guest mode. This request was not opened. Ask to open a normal Chrome tab instead." }
            require(action != "new_window") { "Selecting a separate desktop Chrome window is unavailable on this phone. Ask to open a new tab instead." }
            val url = args["url"] as? String
            val query = args["query"] as? String
            require(url == null || url.isNotEmpty()) { "Use a website address or omit url." }
            require(action == "search" || query == null) { "Use search for a search query." }
            require(action != "navigate" || !url.isNullOrBlank()) { "Use navigate with a website address." }
            val target = ChromeDestination.resolve(if (action == "new_tab" || action == "navigate") "open" else action!!, url, query)
            return ChromeRequest(action, target ?: if (action == "new_tab") "https://www.google.com/" else null)
        }
    }
}
