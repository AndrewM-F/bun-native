"""Add failure-only AX observations without accepting the failed assertion."""

import sys
from pathlib import Path

BEFORE = """  near(divider.minimum, (MIN_PANE / PANES) * 100, 'divider minimum from min_size')
  near(divider.maximum, (1 - MIN_PANE / PANES) * 100, 'divider maximum from min_size')
"""

AFTER = """  try {
    near(divider.minimum, (MIN_PANE / PANES) * 100, 'divider minimum from min_size')
    near(divider.maximum, (1 - MIN_PANE / PANES) * 100, 'divider maximum from min_size')
  } catch (original) {
    const began = performance.now()
    try {
      const late = await poll('late-divider-diagnostic', (tree) => {
        const node = find(tree, 'separator', 'Sidebar')
        return typeof node?.minimum === 'number' && typeof node.maximum === 'number' &&
          Math.abs(node.minimum - (MIN_PANE / PANES) * 100) <= 1e-3 &&
          Math.abs(node.maximum - (1 - MIN_PANE / PANES) * 100) <= 1e-3
      }, 5_000)
      console.error('Late divider diagnostic:', JSON.stringify({ elapsedMs: performance.now() - began, node: find(late, 'separator', 'Sidebar') }))
    } catch (diagnostic) {
      console.error('Late divider diagnostic failed:', String(diagnostic))
    }
    throw original
  }
"""


def transform(source):
    if source.count(BEFORE) != 1:
        raise ValueError("Expected exactly one original divider assertion pair")
    return source.replace(BEFORE, AFTER, 1)


def main():
    if len(sys.argv) != 3:
        raise ValueError("Expected source and output")
    source = Path(sys.argv[1]).read_text(encoding="utf-8")
    Path(sys.argv[2]).write_text(transform(source), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
