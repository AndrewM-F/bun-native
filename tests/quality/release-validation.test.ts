import { expect, test } from 'bun:test'
import { releaseValidation } from '../../scripts/quality/release-validation.ts'

const sha = 'e9134f6abe7ae6f135083988f0cf1f4564ed50bf'
const valid = {
  id: 123,
  head_sha: sha,
  head_branch: 'main',
  event: 'push',
  status: 'completed',
  conclusion: 'success',
}

test('release validation must match the immutable tag and its newest completed push', () => {
  expect(releaseValidation(sha, sha, { workflow_runs: [valid] })).toBe(123)
  expect(() => releaseValidation('a'.repeat(40), sha, { workflow_runs: [valid] })).toThrow(
    'Release output and tag commit do not match'
  )
  expect(() => releaseValidation(sha, 'bad', { workflow_runs: [valid] })).toThrow()
  expect(() => releaseValidation(sha, sha, null)).toThrow('Invalid release validation response')
  for (const run of [
    undefined,
    { ...valid, head_sha: 'a'.repeat(40) },
    { ...valid, head_branch: 'other' },
    { ...valid, event: 'pull_request' },
    { ...valid, status: 'in_progress' },
    { ...valid, conclusion: 'failure' },
    { ...valid, id: 0 },
    { ...valid, id: 1.5 },
  ])
    expect(() => releaseValidation(sha, sha, { workflow_runs: [run] })).toThrow(
      'no successful exact-commit Validation'
    )
  // A later failed run must not be hidden by an older successful one.
  expect(() =>
    releaseValidation(sha, sha, { workflow_runs: [{ ...valid, conclusion: 'failure' }, valid] })
  ).toThrow('no successful exact-commit Validation')
})
