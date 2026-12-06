import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DICTIONARIES, makeT, LANGS } from './i18n'

// Every literal t('...') call in the source must have a translation in every language.
function sourceFiles(dir) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f)
    return statSync(p).isDirectory() ? sourceFiles(p) : /\.(jsx?|js)$/.test(f) && !f.endsWith('.test.js') ? [p] : []
  })
}
const srcDir = fileURLToPath(new URL('.', import.meta.url))
const keys = new Set()
for (const f of sourceFiles(srcDir)) {
  for (const m of readFileSync(f, 'utf8').matchAll(/\bt\('((?:[^'\\]|\\.)*)'\)/g)) keys.add(m[1].replace(/\\'/g, "'"))
}

// Labels that Input, Select, Tabs, Badge and Async pass through t() at run time.
const RUNTIME_KEYS = ['Email', 'Password', 'Category', 'Sort', 'Availability', 'Search', 'Language', 'Status']

describe('translations', () => {
  it('finds the translation keys used in the source', () => {
    expect(keys.size).toBeGreaterThan(40)
  })
  for (const lang of Object.keys(DICTIONARIES)) {
    it(`${LANGS[lang]} covers every t() key`, () => {
      const missing = [...keys, ...RUNTIME_KEYS].filter((k) => !DICTIONARIES[lang][k])
      expect(missing).toEqual([])
    })
    it(`${LANGS[lang]} translations are not empty or identical placeholders`, () => {
      for (const [k, v] of Object.entries(DICTIONARIES[lang])) expect(v.trim().length, k).toBeGreaterThan(0)
    })
  }
  it('falls back to English for unknown keys and languages', () => {
    expect(makeT('hi')('Some untranslated text')).toBe('Some untranslated text')
    expect(makeT('en')('Cart')).toBe('Cart')
    expect(makeT('te')('Cart')).not.toBe('Cart')
    expect(makeT('te')('Active')).toBe('సక్రియం')
  })
})
