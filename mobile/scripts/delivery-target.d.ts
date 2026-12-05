// Types for scripts/delivery-target.js, which is CommonJS for the same reason delivery-env.js is:
// the delivery scripts run under plain `node` with no transpiler (index §CORE-26.9).
export interface DeliveryTarget {
  store: string
  artifactExtension: string
  submitRequires: string
  submitSecret: string | null
}
export const TARGETS: Record<string, DeliveryTarget>
export function platforms(): string[]
export function target(platform: string): DeliveryTarget
export function artifactUrl(buildLog: unknown, platform: string): string
export function submitBlockers(
  easJson: unknown,
  platform: string,
  options?: { profile?: string; fileExists?: (path: string) => boolean },
): string[]
