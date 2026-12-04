// Exercise the Windows compiler driver with long and nested response files.
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

if (process.platform !== 'win32' || !process.env['RUNNER_TEMP'])
  throw new Error('This preflight requires a Windows runner with private scratch')

const root = join(process.env['RUNNER_TEMP'], 'link argument preflight')
mkdirSync(root, { recursive: true })
const compiler = 'C:\\Program Files\\LLVM\\bin\\clang-cl.exe'
if (!existsSync(compiler)) throw new Error('Expected hosted LLVM compiler is unavailable')
const source = join(root, 'tiny source.c')
const nested = join(root, 'nested linker.rsp')
writeFileSync(source, 'int main(void) { return 0; }\n')
writeFileSync(nested, '/opt:ref\n')

// LLVM uses Windows command-line quoting for clang-cl response files.
const quote = (arg: string) =>
  '"' + arg.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/g, '$1$1') + '"'
const results: Record<string, unknown> = {}
const save = () => writeFileSync(join(root, 'results.json'), JSON.stringify(results, null, 2) + '\n')
function invoke(name: string, args: string[], output: string) {
  const started = performance.now()
  const result = spawnSync(compiler, args, { cwd: root, encoding: 'utf8', timeout: 120_000 })
  results[name] = {
    argumentCount: args.length,
    argumentCharacters: args.reduce((total, arg) => total + arg.length, 0),
    status: result.status,
    error: result.error?.message ?? null,
    durationMs: performance.now() - started,
    stdout: result.stdout?.slice(-8000),
    stderr: result.stderr?.slice(-8000),
    outputExists: existsSync(output),
  }
  save()
  return result
}

function argumentsFor(output: string, repetitions: number) {
  return [
    '/nologo', '-fuse-ld=lld', source, `/Fe${output}`, `/clang:-Wl,@${nested}`,
    '/link', '/entry:main', '/subsystem:console', '/nodefaultlib',
    ...Array.from({ length: repetitions }, () => '/opt:ref'),
  ]
}

const shortOutput = join(root, 'short.exe')
const short = invoke('short', argumentsFor(shortOutput, 0), shortOutput)
if (short.status !== 0 || !existsSync(shortOutput)) throw new Error('Short link failed')
const directOutput = join(root, 'direct.exe')
const directArgs = argumentsFor(directOutput, 6000)
invoke('longDirect', directArgs, directOutput)
const packedOutput = join(root, 'packed.exe')
const packedArgs = argumentsFor(packedOutput, 6000)
const response = join(root, 'outer arguments.rsp')
writeFileSync(response, packedArgs.map(quote).join('\n') + '\n')
const packed = invoke('longResponse', [`@${response}`], packedOutput)
const splitOutput = join(root, 'split.exe')
const splitArgs = argumentsFor(splitOutput, 6000)
const separator = splitArgs.indexOf('/link')
if (separator < 0) throw new Error('Linker boundary is missing')
const driverResponse = join(root, 'driver arguments.rsp')
const linkerResponse = join(root, 'linker arguments.rsp')
writeFileSync(driverResponse, splitArgs.slice(0, separator).map(quote).join('\n') + '\n')
writeFileSync(linkerResponse, splitArgs.slice(separator + 1).map(quote).join('\n') + '\n')
const split = invoke('splitResponse', [`@${driverResponse}`, '/link', `@${linkerResponse}`], splitOutput)
const forwardOutput = join(root, 'forward.exe')
const forwardArgs = argumentsFor(forwardOutput, 6000)
const forwardAt = forwardArgs.indexOf('/link')
const forwardDriver = join(root, 'forward driver.rsp')
const forwardLinker = join(root, 'forward linker.rsp')
writeFileSync(forwardDriver, forwardArgs.slice(0, forwardAt).map(quote).join('\n') + '\n')
writeFileSync(forwardLinker, forwardArgs.slice(forwardAt + 1).map(quote).join('\n') + '\n')
const forward = invoke('forwardResponse', [`@${forwardDriver}`, `/clang:-Wl,@${forwardLinker}`], forwardOutput)
if (forward.status !== 0 || !existsSync(forwardOutput)) throw new Error('Forwarded response-file link failed')
for (const output of [shortOutput, forwardOutput, ...(split.status === 0 ? [splitOutput] : []), ...(packed.status === 0 ? [packedOutput] : [])]) {
  const result = spawnSync(output, [], { encoding: 'utf8', timeout: 10_000 })
  if (result.status !== 0) throw new Error(`Linked program failed: ${output}`)
}
results['programsExitZero'] = true
save()
