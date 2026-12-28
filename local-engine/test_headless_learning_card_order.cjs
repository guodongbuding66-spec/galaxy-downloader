'use strict'

// Isolated pure contract for the actual production renderer. The fake nodes
// observe its generated HTML only; real DOM integration is separately tested
// against nine structured and three legacy lessons on the real HTTP server.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const nodes = new Map()
const document = {
  addEventListener() {},
  getElementById(id) {
    if (!nodes.has(id)) nodes.set(id, { classList: { add() {}, remove() {} }, innerHTML: '', textContent: '' })
    return nodes.get(id)
  },
}
const sandbox = { document, window: { addEventListener() {} } }
const source = fs.readFileSync(path.join(__dirname, 'web-dashboard', 'learning.js'), 'utf8')
assert.match(source, /\}\)\(\)\s*$/)
// Expose the private actual renderer in this VM only, not the shipped script.
vm.runInNewContext(source.replace(/\}\)\(\)\s*$/, 'globalThis.renderForTest = renderCourseDetail;\n})()'), sandbox)
assert.equal(typeof sandbox.renderForTest, 'function')

const cases = [
  ['complete authority', [3, 1, 2], ['B', 'C', 'A']],
  ['legacy missing', [undefined, undefined, undefined], ['A', 'B', 'C']],
  ['mixed missing', [3, undefined, 1], ['A', 'B', 'C']],
  ['duplicate authority', [3, 1, 1], ['A', 'B', 'C']],
  ['nonpositive', [3, 0, 1], ['A', 'B', 'C']],
  ['negative', [3, -1, 1], ['A', 'B', 'C']],
  ['fractional', [3, 1.5, 1], ['A', 'B', 'C']],
  ['unsafe integer', [3, Number.MAX_SAFE_INTEGER + 1, 1], ['A', 'B', 'C']],
  ['non-numeric legacy', [3, '2', 1], ['A', 'B', 'C']],
  ['null legacy', [3, null, 1], ['A', 'B', 'C']],
]
for (const [name, ordinals, expected] of cases) {
  const items = Object.freeze(ordinals.map((courseItemIndex, i) => Object.freeze({
    id: String(i + 1).repeat(32), title: ['A', 'B', 'C'][i], sectionId: '',
    ...(courseItemIndex === undefined ? {} : { courseItemIndex }),
  })))
  sandbox.renderForTest(Object.freeze({ course: Object.freeze({ name: 'Owned pure course' }), items, sections: Object.freeze([]) }))
  const html = nodes.get('learningSections').innerHTML
  const titles = [...html.matchAll(/<article class="learning-lecture"><div><strong>([^<]*)<\/strong>/g)].map(match => match[1])
  assert.deepEqual(titles, expected, name)
  assert.deepEqual(items.map(x => x.title), ['A', 'B', 'C'], 'input array not changed')
  console.log('PASS', name)
}
