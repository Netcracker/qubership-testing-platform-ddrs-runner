// Copyright 2024-2025 NetCracker Technology Corporation
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Dev-only: build golden references for the Python bulk renderer (ddrs-tools/ddrs_families.py).
//
// Runs a copy of generate_voice_usage.js with EVENT_TIMESTAMP_OFFSET_SECS = 0 (no -3 h shift)
// on fixed rows and writes scenario.xml / conf.client.xml into tests/golden/<family>/<row>/.
// The Session-Id is random in the generator, so it is masked with SESSION_ID in the golden files.
// Not used at runtime.
//
// Usage: node tests/golden/make_golden.js        (cwd does not matter)

/* global require, __dirname, process, console */

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

// Test repository with the JS generator and bulk-usage configs (sibling of this runner folder).
const ENV = path.resolve(__dirname, '..', '..', 'example-tests', 'Seagull', 'diameter-env');
const OUT = __dirname;
const SESSION_RE = /ocs01\.example\.com;\d+;36733440;\d+/g;

// golden family -> bulk-runner scenario config and profile (see bulk-usage/config/scenario-*.json)
const FAMILIES = {
  'voice-domestic': { config: 'scenario-voice-domestic.json', profile: 'voice' },
  'voice-roaming': { config: 'scenario-voice-roaming.json', profile: 'voice' },
  'voice-international': { config: 'scenario-voice-international.json', profile: 'voice' },
  'voice-mt': { config: 'scenario-voice-mt.json', profile: 'voice', mt: true },
  'data-domestic': { config: 'scenario-data-domestic.json', profile: 'data' },
  'data-roaming': { config: 'scenario-data-roaming.json', profile: 'data' },
  'sms': { config: 'scenario-sms-domestic.json', profile: 'sms' },
};

// Rows: a = typical, b = boundary (23:59:30 crosses midnight, N = 125 s or 3000001 bytes).
const ROWS = {
  'row-a': { timestamp: '2026-11-18 10:00:00', msisdn: '966581105791', imsi: '420047196575311', called: '966581234001', host: '192.0.2.10', port: 3868 },
  'row-b': { timestamp: '2026-11-19 23:59:30', msisdn: '966500000001', imsi: '420040000000001', called: '919700000000', rating_group: 1234, host: '192.0.2.11', port: 3869 },
};

// Reference rows from a real bulk input (voice domestic), regenerated from their own config.json.
const REFERENCE_DIR = path.join(ENV, 'bulk-usage', 'work', 'fre-numbers-voice-20261112-062148');
const REFERENCE_FAMILY = 'voice-domestic';

function offsetZeroGenerator() {
  const src = fs.readFileSync(path.join(ENV, 'generate_voice_usage.js'), 'utf8');
  const pattern = 'const EVENT_TIMESTAMP_OFFSET_SECS = -3 * 3600;';
  if (!src.includes(pattern)) throw new Error('EVENT_TIMESTAMP_OFFSET_SECS declaration not found');
  const file = path.join(os.tmpdir(), 'ddrs_generate_voice_usage_offset0.js');
  fs.writeFileSync(file, src.replace(pattern, 'const EVENT_TIMESTAMP_OFFSET_SECS = 0;'));
  return file;
}

// Same rules as buildConfig() in bulk-usage/bulk-runner.js (line 752).
function buildBulkConfig(family, row) {
  const cfg = JSON.parse(fs.readFileSync(path.join(ENV, 'bulk-usage', 'config', FAMILIES[family].config), 'utf8'));
  const scen = FAMILIES[family];
  cfg.event_timestamp = row.timestamp;
  if (row.msisdn) cfg.msisdn = row.msisdn;
  if (row.imsi) cfg.imsi = row.imsi;
  if (row.called) {
    if (scen.profile === 'sms') {
      if (!cfg.cs_information) cfg.cs_information = {};
      cfg.cs_information.called_party_address = row.called;
      cfg.called_number = row.called;
    } else {
      if (!cfg.cs_service_info) cfg.cs_service_info = {};
      if (scen.mt) cfg.cs_service_info.calling_party_number = row.called;
      else {
        cfg.called_number = row.called;
        cfg.cs_service_info.called_party_number = row.called;
      }
    }
  }
  if (row.rating_group) cfg.rating_group = row.rating_group;
  cfg.overrides = { destination_host: row.host, destination_port: row.port };
  cfg.destination_host = row.host;
  cfg.destination_port = row.port;
  cfg._bulk_scenario = family;
  return cfg;
}

function generate(generator, cfgObject, dir) {
  fs.mkdirSync(dir, { recursive: true });
  const cfgPath = path.join(dir, 'config.json');
  fs.writeFileSync(cfgPath, JSON.stringify(cfgObject, null, 2));
  const scenario = path.join(dir, 'scenario.xml');
  const conf = path.join(dir, 'conf.client.xml');
  const ccr = path.join(dir, 'ccr');
  const r = spawnSync(process.execPath, [generator, '--config', cfgPath, '--output', scenario, '--conf-out', conf, '--ccr-out', ccr],
    { cwd: ENV, encoding: 'utf8' });
  if (r.status !== 0) throw new Error(`generator failed in ${dir}\n${r.stderr}`);
  return { 'scenario.xml': scenario, 'conf.client.xml': conf };
}

function writeGolden(family, rowId, files, inputs) {
  const dir = path.join(OUT, family, rowId);
  fs.mkdirSync(dir, { recursive: true });
  // Inputs of the Python renderer for this row (see tests/test_golden.py).
  fs.writeFileSync(path.join(dir, 'row.json'), JSON.stringify(inputs, null, 2) + '\n', 'utf8');
  for (const [name, file] of Object.entries(files)) {
    const text = fs.readFileSync(file, 'utf8').replace(SESSION_RE, 'SESSION_ID');
    fs.writeFileSync(path.join(dir, name), text, 'utf8');
  }
}

function main() {
  const generator = offsetZeroGenerator();
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'ddrs-golden-'));

  for (const family of Object.keys(FAMILIES)) {
    for (const [rowId, row0] of Object.entries(ROWS)) {
      const row = { ...row0 };
      if (rowId === 'row-b') {
        // Voice: 125 s. Data: 3000001 bytes. SMS has no duration.
        if (FAMILIES[family].profile === 'data') row.duration = 3000001;
        if (FAMILIES[family].profile === 'voice') row.duration = 125;
      }
      const cfg = buildBulkConfig(family, row);
      if (row.duration !== undefined && FAMILIES[family].profile !== 'sms') cfg.consumption = row.duration;
      const files = generate(generator, cfg, path.join(work, family, rowId));
      writeGolden(family, rowId, files, {
        timestamp: row.timestamp, msisdn: row.msisdn, imsi: row.imsi, called: row.called,
        host: row.host, port: row.port, consumption: cfg.consumption ?? null,
        rating_group: row.rating_group ?? null,
      });
    }
  }

  for (const r of fs.readdirSync(REFERENCE_DIR).sort()) {
    const cfg = JSON.parse(fs.readFileSync(path.join(REFERENCE_DIR, r, 'config.json'), 'utf8'));
    const files = generate(generator, cfg, path.join(work, REFERENCE_FAMILY, r));
    writeGolden(REFERENCE_FAMILY, `reference-${r}`, files, {
      timestamp: cfg.event_timestamp, msisdn: cfg.msisdn, imsi: cfg.imsi, called: cfg.called_number,
      host: cfg.destination_host, port: cfg.destination_port, consumption: cfg.consumption ?? null,
      rating_group: cfg.rating_group ?? null,
    });
  }

  fs.rmSync(generator, { force: true });
  console.log(`golden written to ${OUT}`);
}

main();
