#!/usr/bin/env bash
# The bundle resources both Apple apps read with Bundle.main (shared config, design tokens, fonts). Sourced by
# run-macos.sh and run-ios.sh so the two bundles can't drift. Usage: copy_apple_resources <ORBIT_ROOT> <RESOURCES_DIR>
copy_apple_resources() {
    local root="$1" dest="$2" pair
    mkdir -p "$dest/Fonts"
    for pair in voice:Voice service:Service reminder-tool:ReminderTool workspace-tool:WorkspaceTool card-tool:CardTool browser-tool:BrowserTool \
                browser-automation:BrowserAutomation workflows:Workflows card-layout:CardLayout task-tool:TaskTool device-tool:DeviceTool memory-tool:MemoryTool \
                hybrid-tasks:HybridTasks screen-awareness:ScreenAwareness setup-tool:SetupTool maps:Maps workspace-intents:WorkspaceIntents \
                notion-tool:NotionTool notion-intents:NotionIntents notion-tools:NotionTools github-tool:GitHubTool github-intents:GitHubIntents \
                github-tools:GitHubTools account-journey:AccountJourney parallel:Parallel confirmations:Confirmations rich-text:RichText settings:Settings; do
        cp "$root/shared/config/${pair%%:*}.json" "$dest/${pair##*:}.json"
    done
    cp "$root/shared/design/glass.json" "$dest/Glass.json"
    cp "$root/shared/design/fonts/"* "$dest/Fonts/"
}
