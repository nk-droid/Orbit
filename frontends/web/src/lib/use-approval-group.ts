import { useLayoutEffect, useMemo } from 'react'
import { ApprovalGroup, type GroupMember, type MemberActions, type Via } from './approval-group'
import { Outcomes } from './outcomes'
import { attachScreenGroup, screenGroupActions, type ScreenAwareness } from './screen-awareness'
import type { BrowserSessionStore } from './browser-session'
import type { GitHubStore } from './github'
import type { MemoryStore } from './memory'
import type { NotionStore } from './notion'
import type { OrbitSettings } from './orbit-settings'
import type { TaskStore } from './tasks'
import type { WorkflowStore } from './workflows'
import type { WorkspaceStore } from './workspace'
export interface GroupStores { notion: NotionStore; github: GitHubStore; workspace: WorkspaceStore; browse: BrowserSessionStore; workflows: WorkflowStore; tasks: TaskStore; memory: MemoryStore; orbitSettings: OrbitSettings; screen: ScreenAwareness }
/**
 * One approval group across every kind of review (spec: parallel-tools §4.5, docs/features/confirmations.md): reviews prepared in
 * one turn, decided together or by the user's own spoken or typed yes or no.
 * The group is built purely and handed to the stores in an effect. Assigning it inside useMemo gave the stores a different group
 * from the one the voice session hears, because StrictMode runs useMemo twice and keeps the first result.
 */
export function useApprovalGroup({ notion, github, workspace, browse, workflows, tasks, memory, orbitSettings, screen }: GroupStores): ApprovalGroup {
  const group = useMemo(() => {
    const browser: MemberActions = { approve: (member: GroupMember, via: Via) => (member.id.startsWith('run:') ? workflows : browse).groupActions.approve(member, via), reject: (member: GroupMember, via?: Via) => (member.id.startsWith('run:') ? workflows : browse).groupActions.reject(member, via) }
    const value = new ApprovalGroup({ notion: notion.groupActions, github: github.groupActions, google: workspace.groupActions, browser,
      tasks: tasks.groupActions, workflow: workflows.groupActions, memory: memory.groupActions, screen: screenGroupActions(screen), settings: orbitSettings.groupActions })
    value.outcomes = new Outcomes()
    return value
  }, [notion, github, workspace, browse, tasks, workflows, memory, screen, orbitSettings])
  useLayoutEffect(() => {
    for (const store of [notion, github, workspace, browse, tasks, workflows, memory, orbitSettings]) (store as { group?: ApprovalGroup }).group = group
    attachScreenGroup(screen, group)
    for (const store of [notion, github, workspace, workflows]) store.outcomes = group.outcomes
  }, [group, notion, github, workspace, browse, tasks, workflows, memory, screen, orbitSettings])
  return group
}
