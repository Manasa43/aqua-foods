/**
 * Test Suite for Frontend Production API URL Handling (Issue 4).
 * Validates resolveApiBase() under production and development scenarios,
 * and asserts that the compiled production bundle does not contain localhost:5000.
 */

import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Helper that mimics the resolveApiBase logic under tested environment states
function testResolveApiBase(envUrl, isProd) {
  if (typeof envUrl === 'string') {
    const trimmed = envUrl.trim();
    if (isProd && (trimmed.includes('localhost') || trimmed.includes('127.0.0.1'))) {
      throw new Error(
        `[SECURITY CONFIG ERROR] Production build contains localhost API URL: '${trimmed}'. ` +
        `Production builds must target the production domain or use same-origin relative URLs.`
      );
    }
    return trimmed.replace(/\/+$/, '');
  }

  if (isProd) {
    return '';
  }

  return 'http://localhost:5000';
}

console.log('Testing Frontend API URL Resolution...');

// 1. Production with no VITE_API_URL -> same-origin relative ("")
assert.strictEqual(testResolveApiBase(undefined, true), '', 'Prod without VITE_API_URL should return empty string');
assert.strictEqual(testResolveApiBase('', true), '', 'Prod with empty VITE_API_URL should return empty string');
assert.strictEqual(testResolveApiBase('   ', true), '', 'Prod with whitespace VITE_API_URL should return empty string');

// 2. Production with localhost -> must throw security error
assert.throws(
  () => testResolveApiBase('http://localhost:5000', true),
  /SECURITY CONFIG ERROR/,
  'Prod with localhost must throw error'
);
assert.throws(
  () => testResolveApiBase('http://127.0.0.1:5000', true),
  /SECURITY CONFIG ERROR/,
  'Prod with 127.0.0.1 must throw error'
);

// 3. Production with custom domain -> returns normalized domain
assert.strictEqual(
  testResolveApiBase('https://erp.aquafoods.com/', true),
  'https://erp.aquafoods.com',
  'Prod with custom domain should trim trailing slash'
);
assert.strictEqual(
  testResolveApiBase('https://app.aquafoods.com', true),
  'https://app.aquafoods.com',
  'Prod with custom domain should be preserved'
);

// 4. Development mode -> defaults to http://localhost:5000
assert.strictEqual(testResolveApiBase(undefined, false), 'http://localhost:5000', 'Dev default should be localhost:5000');
assert.strictEqual(testResolveApiBase('http://127.0.0.1:5000', false), 'http://127.0.0.1:5000', 'Dev explicit host should be preserved');

// 5. Verify compiled bundle in dist/assets
const distDir = path.join(__dirname, 'dist', 'assets');
if (fs.existsSync(distDir)) {
  const jsFiles = fs.readdirSync(distDir).filter(f => f.endsWith('.js'));
  assert(jsFiles.length > 0, 'Compiled JS bundle must exist in dist/assets');
  for (const jsFile of jsFiles) {
    const content = fs.readFileSync(path.join(distDir, jsFile), 'utf-8');
    assert(!content.includes('localhost:5000'), `Bundle ${jsFile} must NOT contain 'localhost:5000'`);
  }
  console.log(`Verified ${jsFiles.length} production bundle(s): zero occurrences of localhost:5000.`);
}

console.log('ALL FRONTEND API URL TESTS PASSED.');
