import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { Comparison } from './Evaluate'

test('shows mixed-language edits, uncapped rates and zero latency', () => {
  const html = renderToStaticMarkup(<Comparison data={{
    id: 'clip', title: 'Example', language: 'auto', model_version: 'local', latency_ms: 0,
    reference: 'कल go now', prediction: 'कल extra words here later',
    result: {
      wer: 4 / 3, cer: 2, words: 3, word_errors: 4, characters: 9, character_errors: 18,
      alignment: [
        { kind: 'equal', expected: 'कल', actual: 'कल' },
        { kind: 'insertion', expected: '', actual: 'extra' },
        { kind: 'substitution', expected: 'go', actual: 'later' },
        { kind: 'deletion', expected: 'now', actual: '' },
      ],
    },
  }} />)
  for (const part of ['133.33%', '200.00%', '0 ms', 'कल', 'extra</ins>', 'go → later', 'now</del>']) {
    expect(html).toContain(part)
  }
})
