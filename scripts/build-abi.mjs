// Compiles contracts/*.sol with solc-js and writes:
//   app/static/abi/<Name>.json   ABI for the Flask app and the browser
//   build/artifacts/<Name>.json  ABI + bytecode for scripts/deploy.py and scripts/deploy_local.py (git-ignored)
// Imports of "@openzeppelin/contracts@5.6.1/..." resolve to the pinned package in node_modules,
// so this build matches what Remix fetches for the same import strings.
import { readFileSync, writeFileSync, mkdirSync, readdirSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

const require = createRequire(import.meta.url);
const solc = require('solc');
const OZ_VERSION = '5.6.1';
const OZ_PREFIX = `@openzeppelin/contracts@${OZ_VERSION}/`;
const ozRoot = path.dirname(require.resolve('@openzeppelin/contracts/package.json'));
const ozInstalled = JSON.parse(readFileSync(path.join(ozRoot, 'package.json'), 'utf8')).version;
if (ozInstalled !== OZ_VERSION) throw new Error(`OpenZeppelin ${ozInstalled} installed, contracts pin ${OZ_VERSION}`);

const CONTRACTS = ['TestSGD', 'InvoiceRegistry', 'InvoiceMarket'];
const EIP170_LIMIT = 24576;

const sources = {};
for (const file of readdirSync('contracts').filter((f) => f.endsWith('.sol'))) {
  sources[`contracts/${file}`] = { content: readFileSync(`contracts/${file}`, 'utf8') };
}

function findImports(importPath) {
  if (importPath.startsWith(OZ_PREFIX)) {
    return { contents: readFileSync(path.join(ozRoot, importPath.slice(OZ_PREFIX.length)), 'utf8') };
  }
  if (importPath.startsWith('contracts/')) return { contents: readFileSync(importPath, 'utf8') };
  return { error: `Unresolved import: ${importPath}` };
}

const input = {
  language: 'Solidity',
  sources,
  settings: {
    optimizer: { enabled: true, runs: 200 },
    outputSelection: { '*': { '*': ['abi', 'evm.bytecode.object', 'evm.deployedBytecode.object'] } },
  },
};

const output = JSON.parse(solc.compile(JSON.stringify(input), { import: findImports }));
const errors = (output.errors || []).filter((e) => e.severity === 'error');
for (const e of output.errors || []) console.error(e.formattedMessage);
if (errors.length) process.exit(1);

mkdirSync('app/static/abi', { recursive: true });
mkdirSync('build/artifacts', { recursive: true });
console.log(`solc ${solc.version()}`);
for (const name of CONTRACTS) {
  const c = output.contracts[`contracts/${name}.sol`][name];
  const size = c.evm.deployedBytecode.object.length / 2;
  writeFileSync(`app/static/abi/${name}.json`, JSON.stringify(c.abi, null, 2) + '\n');
  writeFileSync(`build/artifacts/${name}.json`, JSON.stringify({ abi: c.abi, bytecode: '0x' + c.evm.bytecode.object }));
  console.log(`${name.padEnd(16)} ${String(size).padStart(6)} bytes deployed (limit ${EIP170_LIMIT})`);
  if (size > EIP170_LIMIT) process.exitCode = 1;
}
