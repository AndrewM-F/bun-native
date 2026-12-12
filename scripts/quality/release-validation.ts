/** Select a successful push validation for the exact commit of a release tag. */
export function releaseValidation(releaseSha: string, tagSha: string, data: unknown): number {
  if (!/^[0-9a-f]{40}$/.test(tagSha) || releaseSha !== tagSha)
    throw new Error('Release output and tag commit do not match')
  if (!data || typeof data !== 'object' || !('workflow_runs' in data))
    throw new Error('Invalid release validation response')
  const runs = data.workflow_runs
  const run = Array.isArray(runs) ? runs[0] : undefined
  if (
    !run ||
    typeof run !== 'object' ||
    run.head_sha !== tagSha ||
    run.head_branch !== 'main' ||
    run.event !== 'push' ||
    run.status !== 'completed' ||
    run.conclusion !== 'success' ||
    !Number.isSafeInteger(run.id) ||
    run.id <= 0
  )
    throw new Error('Release tag has no successful exact-commit Validation')
  return run.id as number
}

if (import.meta.main) {
  const [releaseSha, tagSha, jsonPath] = process.argv.slice(2)
  if (!releaseSha || !tagSha || !jsonPath) throw new Error('Expected release SHA, tag SHA and JSON')
  const result: unknown = await Bun.file(jsonPath).json()
  console.log(releaseValidation(releaseSha, tagSha, result))
}
