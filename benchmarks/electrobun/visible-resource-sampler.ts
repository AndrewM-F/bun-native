import { existsSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { summarizeOwnedResources, type Sample } from '../../scripts/quality/visible-resource.ts'

type ProcessIdentity = { pid: number; created: string; image: string }

/** Separate process: synchronous screenshot/OCR calls cannot suspend the sampler. */
export class VisibleResourceSampler {
  private child: ReturnType<typeof Bun.spawn> | undefined
  private readonly log: string
  private readonly ready: string
  private readonly trigger: string
  private readonly ack: string
  private readonly stop: string
  private readonly metadata: string
  constructor(
    private readonly helper: string,
    private readonly output: string,
    private readonly launcher: ProcessIdentity,
    private readonly host: ProcessIdentity
  ) {
    this.log = join(output, 'resource-samples.jsonl')
    this.ready = join(output, 'resource-ready')
    this.trigger = join(output, 'resource-trigger')
    this.ack = join(output, 'resource-ack')
    this.stop = join(output, 'resource-stop')
    this.metadata = join(output, 'resource-sampler.json')
  }
  private async waitFor(path: string) {
    const until = performance.now() + 5000
    while (!existsSync(path)) {
      if (!this.child || this.child.exitCode !== null)
        throw new Error('Resource sampler exited early')
      if (performance.now() >= until) throw new Error('Resource sampler handshake timed out')
      await Bun.sleep(20)
    }
  }
  async start() {
    if (this.child) throw new Error('Resource sampler already started')
    this.child = Bun.spawn(
      [
        this.helper,
        String(this.launcher.pid),
        this.launcher.created,
        this.launcher.image,
        String(this.host.pid),
        this.host.created,
        this.host.image,
        this.log,
        this.ready,
        this.trigger,
        this.ack,
        this.stop,
        this.metadata,
      ],
      { stdout: 'ignore', stderr: Bun.file(join(this.output, 'resource-sampler.stderr.log')) }
    )
    await this.waitFor(this.ready)
    await Bun.sleep(1000)
    writeFileSync(this.trigger, 'start\n', { flag: 'wx' })
    await this.waitFor(this.ack)
  }
  async finish() {
    if (!this.child) throw new Error('Resource sampler was not started')
    writeFileSync(this.stop, 'stop\n', { flag: 'wx' })
    const exit = await Promise.race([this.child.exited, Bun.sleep(5000).then(() => null)])
    if (exit !== 0) throw new Error('Resource sampler did not exit successfully')
    if (statSync(this.log).size > 8 * 1024 * 1024 || statSync(this.metadata).size > 4096)
      throw new Error('Resource evidence exceeds limit')
    const samples = readFileSync(this.log, 'utf8')
      .trim()
      .split('\n')
      .map((line) => JSON.parse(line) as Sample)
    const metadata = JSON.parse(readFileSync(this.metadata, 'utf8')) as { samples?: number }
    if (metadata.samples !== samples.length) throw new Error('Resource sample count mismatch')
    return { ...summarizeOwnedResources(samples, this.launcher, this.host), sampler: metadata }
  }
  async abort() {
    if (this.child && this.child.exitCode === null) {
      this.child.kill('SIGKILL')
      await this.child.exited
    }
  }
}
