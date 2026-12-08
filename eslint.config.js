// ESLint flat config. The dashboard is plain browser scripts (no bundler) that share globals in the order
// web/index.html loads them, so cross-file names are declared below instead of imported.
import js from '@eslint/js';
import globals from 'globals';

const quality = {
  complexity: ['error', 15],  // ESLint counts every ?. and ?? as a branch
  'max-depth': ['error', 3],
  'max-params': ['error', 4],
  'max-lines': ['error', { max: 260, skipBlankLines: true, skipComments: true }],
  'max-lines-per-function': ['error', { max: 60, skipBlankLines: true, skipComments: true }],
  eqeqeq: ['error', 'always'],
  'no-var': 'error',
  'prefer-const': 'error',
  'no-implicit-globals': 'off',
  'no-unused-vars': ['error', { vars: 'local', args: 'after-used', caughtErrors: 'none' }],
};

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  js.configs.recommended,
  {
    files: ['web/**/*.js', 'tools/standalone/**/*.js'],
    languageOptions: {
      ecmaVersion: 2024,
      sourceType: 'script',
      globals: { ...globals.browser, google: 'readonly', ReliefLocal: 'readonly' },
    },
    rules: { ...quality, 'no-undef': 'off' },  // names are shared across the ordered scripts
  },
  {
    files: ['web/js/**/*.js', 'tools/standalone/**/*.js'],
    rules: { 'prefer-const': 'off' },  // shared state is declared in one part and reassigned in a later one
  },
  {
    files: ['tests/frontend/**/*.mjs'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'module', globals: globals.node },
    rules: quality,
  },
];
