import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import groovy.json.JsonOutput
import groovy.json.JsonSlurper
import java.util.Properties
import org.gradle.api.tasks.testing.Test

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.google.gms.google-services")
}

val voiceConfig = JsonSlurper().parse(rootProject.file("../../shared/config/voice.json")) as Map<*, *>
val glassTheme = JsonSlurper().parse(rootProject.file("../../shared/design/glass.json"))
val serviceConfig = JsonSlurper().parse(rootProject.file("../../shared/config/service.json")) as Map<*, *>
val workspaceTool = JsonSlurper().parse(rootProject.file("../../shared/config/workspace-tool.json"))
val screenTool = JsonSlurper().parse(rootProject.file("../../shared/config/screen-awareness.json"))
val browserTool = JsonSlurper().parse(rootProject.file("../../shared/config/browser-tool.json"))
val cardTool = JsonSlurper().parse(rootProject.file("../../shared/config/card-tool.json"))
val reminderTool = JsonSlurper().parse(rootProject.file("../../shared/config/reminder-tool.json"))
val setupTool = JsonSlurper().parse(rootProject.file("../../shared/config/setup-tool.json"))
val accountJourney = JsonSlurper().parse(rootProject.file("../../shared/config/account-journey.json"))
val browserAutomation = JsonSlurper().parse(rootProject.file("../../shared/config/browser-automation.json"))
val workflowSettings = JsonSlurper().parse(rootProject.file("../../shared/config/workflows.json"))
val cardLayoutSettings = JsonSlurper().parse(rootProject.file("../../shared/config/card-layout.json"))
val taskSettings = JsonSlurper().parse(rootProject.file("../../shared/config/task-tool.json"))
val deviceTool = JsonSlurper().parse(rootProject.file("../../shared/config/device-tool.json"))
val memoryTool = JsonSlurper().parse(rootProject.file("../../shared/config/memory-tool.json"))
val hybridTasks = JsonSlurper().parse(rootProject.file("../../shared/config/hybrid-tasks.json"))
val mapsSettings = JsonSlurper().parse(rootProject.file("../../shared/config/maps.json"))
val workspaceIntents = JsonSlurper().parse(rootProject.file("../../shared/config/workspace-intents.json"))
val notionTool = JsonSlurper().parse(rootProject.file("../../shared/config/notion-tool.json"))
val notionIntents = JsonSlurper().parse(rootProject.file("../../shared/config/notion-intents.json"))
val notionPolicy = JsonSlurper().parse(rootProject.file("../../shared/config/notion-tools.json"))
val githubTool = JsonSlurper().parse(rootProject.file("../../shared/config/github-tool.json"))
val githubIntents = JsonSlurper().parse(rootProject.file("../../shared/config/github-intents.json"))
val githubPolicy = JsonSlurper().parse(rootProject.file("../../shared/config/github-tools.json"))
val parallelTools = JsonSlurper().parse(rootProject.file("../../shared/config/parallel.json"))
val confirmationsConfig = JsonSlurper().parse(rootProject.file("../../shared/config/confirmations.json"))
val richTextConfig = JsonSlurper().parse(rootProject.file("../../shared/config/rich-text.json"))
val settingsTool = JsonSlurper().parse(rootProject.file("../../shared/config/settings.json"))
val debugProperties = Properties().apply {
    val file = rootProject.file("firebase-debug.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

android {
    namespace = "com.orbit.app"
    testOptions { unitTests.isReturnDefaultValues = true }
    compileSdk = 36

    defaultConfig {
        applicationId = "com.orbit.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 2
        versionName = "0.2.0"
        // Keep the phone APK small. Override with -PorbitAbis=x86_64 for an emulator.
        ndk { abiFilters += providers.gradleProperty("orbitAbis").orElse("arm64-v8a").get().split(",") }
        buildConfigField("boolean", "VOICE_PROTECT_REPLIES", voiceConfig["protectSpeakerReplies"].toString())
        buildConfigField("int", "VOICE_ECHO_GUARD_MS", voiceConfig["replyEchoGuardMs"].toString())
        buildConfigField("String", "VOICE_END_PHRASES", JsonOutput.toJson(JsonOutput.toJson(voiceConfig["endPhrases"])))
        buildConfigField("int", "VOICE_MAX_OUTPUT_TOKENS", voiceConfig["maxOutputTokens"].toString())
        buildConfigField("int", "VOICE_PLAYBACK_BUFFER_MS", voiceConfig["playbackBufferMs"].toString())
        buildConfigField("String", "LIVE_MODEL", JsonOutput.toJson(voiceConfig["model"]))
        buildConfigField("String", "LIVE_VOICE", JsonOutput.toJson(voiceConfig["voice"]))
        buildConfigField("String", "PROMPT_MODEL", JsonOutput.toJson(voiceConfig["promptModel"]))
        buildConfigField("String", "PROMPT_STYLE", JsonOutput.toJson(voiceConfig["promptStyle"]))
        buildConfigField("String", "VOICE_INSTRUCTION", JsonOutput.toJson(voiceConfig["systemInstruction"]))
        buildConfigField("String", "GLASS_THEME", JsonOutput.toJson(JsonOutput.toJson(glassTheme)))
        buildConfigField("String", "API_BASE_URL", JsonOutput.toJson(serviceConfig["android"]))
        buildConfigField("String", "REMINDER_TOOL", JsonOutput.toJson(JsonOutput.toJson(reminderTool)))
        buildConfigField("String", "WORKSPACE_TOOL", JsonOutput.toJson(JsonOutput.toJson(workspaceTool)))
        buildConfigField("String", "SCREEN_TOOL", JsonOutput.toJson(JsonOutput.toJson(screenTool)))
        buildConfigField("String", "BROWSER_TOOL", JsonOutput.toJson(JsonOutput.toJson(browserTool)))
        buildConfigField("String", "CARD_TOOL", JsonOutput.toJson(JsonOutput.toJson(cardTool)))
        buildConfigField("String", "SETUP_TOOL", JsonOutput.toJson(JsonOutput.toJson(setupTool)))
        buildConfigField("String", "ACCOUNT_JOURNEY", JsonOutput.toJson(JsonOutput.toJson(accountJourney)))
        buildConfigField("String", "BROWSER_AUTOMATION", JsonOutput.toJson(JsonOutput.toJson(browserAutomation)))
        buildConfigField("String", "WORKFLOWS", JsonOutput.toJson(JsonOutput.toJson(workflowSettings)))
        buildConfigField("String", "CARD_LAYOUT", JsonOutput.toJson(JsonOutput.toJson(cardLayoutSettings)))
        buildConfigField("String", "TASK_TOOL", JsonOutput.toJson(JsonOutput.toJson(taskSettings)))
        buildConfigField("String", "DEVICE_TOOL", JsonOutput.toJson(JsonOutput.toJson(deviceTool)))
        buildConfigField("String", "MEMORY_TOOL", JsonOutput.toJson(JsonOutput.toJson(memoryTool)))
        buildConfigField("String", "HYBRID_TASKS", JsonOutput.toJson(JsonOutput.toJson(hybridTasks)))
        buildConfigField("String", "MAPS_TOOL", JsonOutput.toJson(JsonOutput.toJson(mapsSettings)))
        buildConfigField("String", "WORKSPACE_INTENTS", JsonOutput.toJson(JsonOutput.toJson(workspaceIntents)))
        buildConfigField("String", "NOTION_TOOL", JsonOutput.toJson(JsonOutput.toJson(notionTool)))
        buildConfigField("String", "NOTION_INTENTS", JsonOutput.toJson(JsonOutput.toJson(notionIntents)))
        buildConfigField("String", "NOTION_TOOLS", JsonOutput.toJson(JsonOutput.toJson(notionPolicy)))
        buildConfigField("String", "GITHUB_TOOL", JsonOutput.toJson(JsonOutput.toJson(githubTool)))
        buildConfigField("String", "GITHUB_INTENTS", JsonOutput.toJson(JsonOutput.toJson(githubIntents)))
        buildConfigField("String", "GITHUB_TOOLS", JsonOutput.toJson(JsonOutput.toJson(githubPolicy)))
        buildConfigField("String", "PARALLEL", JsonOutput.toJson(JsonOutput.toJson(parallelTools)))
        buildConfigField("String", "CONFIRMATIONS", JsonOutput.toJson(JsonOutput.toJson(confirmationsConfig)))
        buildConfigField("String", "SETTINGS_TOOL", JsonOutput.toJson(JsonOutput.toJson(settingsTool)))
        buildConfigField("String", "RICH_TEXT", JsonOutput.toJson(JsonOutput.toJson(richTextConfig)))
    }

    buildTypes {
        getByName("debug") {
            val token = debugProperties.getProperty("appCheckDebugToken", "")
            resValue("string", "firebase_app_check_debug_token", token)
        }
    }
    sourceSets.getByName("main").res.srcDir(layout.buildDirectory.dir("generated/orbit-fonts/res").get().asFile)
    sourceSets.getByName("main").assets.srcDir(layout.buildDirectory.dir("generated/orbit-fonts/assets").get().asFile)
    sourceSets.getByName("main").assets.srcDir(layout.buildDirectory.dir("generated/wake-assets").get().asFile)
    buildFeatures { compose = true; buildConfig = true; resValues = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.08.01"))
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("com.patrykandpatrick.vico:compose:3.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.10.2")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.9.4")
    implementation("net.java.dev.jna:jna:5.18.1@aar")
    implementation("com.alphacephei:vosk-android:0.3.75@aar")
    implementation("com.google.ai.edge.litertlm:litertlm-android:0.19.1")
    // Explicit Nano installation/availability experiment; never a cloud fallback.
    debugImplementation("com.google.mlkit:genai-prompt:1.0.0-beta5")
    testImplementation("junit:junit:4.13.2")
    // The real org.json, so JVM tests can build tool arguments (the Android jar only has stubs).
    testImplementation("org.json:json:20240303")
    implementation(platform("com.google.firebase:firebase-bom:35.2.0"))
    implementation("com.google.firebase:firebase-ai")
    // Gemini Nano through Firebase AI Logic (ML Kit Prompt API on AICore). Not in the BoM yet (spec: hybrid-inference).
    implementation("com.google.firebase:firebase-ai-ondevice:16.0.0-beta08")
    implementation("com.google.firebase:firebase-auth")
    debugImplementation("com.google.firebase:firebase-appcheck-debug")
    releaseImplementation("com.google.firebase:firebase-appcheck-playintegrity")
}

val syncOrbitFonts by tasks.registering(Copy::class) {
    from(rootProject.file("../../shared/design/fonts")) { include("*.ttf") }
    into(layout.buildDirectory.dir("generated/orbit-fonts/res/font"))
}
val syncOrbitFontLicenses by tasks.registering(Copy::class) {
    from(rootProject.file("../../shared/design/fonts")) { include("*-LICENSE.txt") }
    into(layout.buildDirectory.dir("generated/orbit-fonts/assets/fonts"))
}
tasks.named("preBuild").configure { dependsOn(syncOrbitFonts, syncOrbitFontLicenses) }

val prepareWakeModel by tasks.registering(Exec::class) {
    val script = rootProject.file("../../scripts/prepare-wake-model.py")
    inputs.file(script)
    outputs.dir(layout.buildDirectory.dir("generated/wake-assets/wake-model"))
    commandLine("python3", script.absolutePath)
}
tasks.named("preBuild").configure { dependsOn(prepareWakeModel) }
tasks.withType<Test>().configureEach {
    val setupFixtures = rootProject.file("../../shared/fixtures/setup.json")
    val setupDefinition = rootProject.file("../../shared/config/setup-tool.json")
    inputs.files(setupFixtures, setupDefinition)
    systemProperty("orbit.setupFixtures", setupFixtures.absolutePath)
    systemProperty("orbit.setupDefinition", setupDefinition.absolutePath)
    val chartFixtures = rootProject.file("../../shared/fixtures/charts.json")
    inputs.file(chartFixtures)
    systemProperty("orbit.chartFixtures", chartFixtures.absolutePath)
    val screenFixtures = rootProject.file("../../shared/fixtures/screen-consent.json")
    inputs.file(screenFixtures)
    systemProperty("orbit.screenFixtures", screenFixtures.absolutePath)
    val browserFixtures = rootProject.file("../../shared/fixtures/browser-requests.json")
    inputs.file(browserFixtures)
    systemProperty("orbit.browserFixtures", browserFixtures.absolutePath)
    val browserContract = rootProject.file("../../shared/fixtures/browser-automation-contract.json")
    inputs.file(browserContract)
    systemProperty("orbit.browserContract", browserContract.absolutePath)
    val cardLayoutFixture = rootProject.file("../../shared/fixtures/card-layout.json")
    inputs.file(cardLayoutFixture)
    systemProperty("orbit.cardLayout", cardLayoutFixture.absolutePath)
    val cardDeckFixture = rootProject.file("../../shared/fixtures/card-deck.json")
    inputs.file(cardDeckFixture)
    systemProperty("orbit.cardDeck", cardDeckFixture.absolutePath)
    val accountJourneyFile = rootProject.file("../../shared/config/account-journey.json")
    inputs.file(accountJourneyFile)
    systemProperty("orbit.accountJourney", accountJourneyFile.absolutePath)
    val workflowContract = rootProject.file("../../shared/fixtures/workflow-contract.json")
    inputs.file(workflowContract)
    systemProperty("orbit.workflowContract", workflowContract.absolutePath)
    systemProperty("orbit.memoryContract", rootProject.file("../../shared/fixtures/memory-contract.json").absolutePath)
    systemProperty("orbit.hybridRouting", rootProject.file("../../shared/fixtures/hybrid-routing.json").absolutePath)
    systemProperty("orbit.hybridTasks", rootProject.file("../../shared/config/hybrid-tasks.json").absolutePath)
    val googleContract = rootProject.file("../../shared/fixtures/google-contract.json")
    inputs.file(googleContract)
    systemProperty("orbit.googleContract", googleContract.absolutePath)
    val filePreviewContract = rootProject.file("../../shared/fixtures/file-preview-contract.json")
    inputs.file(filePreviewContract)
    systemProperty("orbit.filePreviewContract", filePreviewContract.absolutePath)
    val notionContract = rootProject.file("../../shared/fixtures/notion-contract.json")
    inputs.file(notionContract)
    systemProperty("orbit.notionContract", notionContract.absolutePath)
    val voiceApproval = rootProject.file("../../shared/fixtures/voice-approval.json")
    inputs.file(voiceApproval)
    systemProperty("orbit.voiceApproval", voiceApproval.absolutePath)
    val voiceControls = rootProject.file("../../shared/fixtures/voice-controls.json")
    inputs.file(voiceControls)
    systemProperty("orbit.voiceControls", voiceControls.absolutePath)
    val githubContract = rootProject.file("../../shared/fixtures/github-contract.json")
    inputs.file(githubContract)
    systemProperty("orbit.githubContract", githubContract.absolutePath)
    val toolScheduler = rootProject.file("../../shared/fixtures/tool-scheduler.json")
    inputs.file(toolScheduler)
    systemProperty("orbit.toolScheduler", toolScheduler.absolutePath)
    val richTextFixture = rootProject.file("../../shared/fixtures/rich-text.json")
    val richTextLight = rootProject.file("../../shared/fixtures/rich-text-light.json")
    inputs.files(richTextFixture, richTextLight)
    systemProperty("orbit.richText", richTextFixture.absolutePath)
    systemProperty("orbit.richTextLight", richTextLight.absolutePath)
    systemProperty("orbit.cardSources", file("src/main/kotlin/com/orbit/app").absolutePath)
    val taskContract = rootProject.file("../../shared/fixtures/task-contract.json")
    val taskTransitions = rootProject.file("../../shared/fixtures/task-transitions.json")
    inputs.files(taskContract, taskTransitions)
    systemProperty("orbit.taskContract", taskContract.absolutePath)
    systemProperty("orbit.taskTransitions", taskTransitions.absolutePath)
    val fixtures = rootProject.file("../../shared/fixtures/timezones.json")
    inputs.file(fixtures)
    systemProperty("orbit.timeFixtures", fixtures.absolutePath)
}
