// Shared reading configuration, frozen once at process startup.
import defaults from '../../../../backend/reading/defaults.json' with {'type': 'json'};
export const ENGINE_VARIABLES = Object.freeze({
  vectorgrid: 'OTP_READ_VECTORGRID', ocr: 'OTP_READ_OCR', ink: 'OTP_READ_INK',
  visible: 'OTP_READ_VISIBLE', dwg: 'OTP_READ_DWG', rooms: 'OTP_ROOMS_ENGINE',
  linear: 'OTP_LINEAR_ENGINE', symbol_legend: 'OTP_SYMBOL_LEGEND',
});
if (Object.keys(defaults.modes).sort().join() !== Object.keys(ENGINE_VARIABLES).sort().join())
  throw new Error('reading defaults must cover every engine');

export function readingMode(value) {
  const mode = String(value || 'off').trim().toLowerCase();
  if (!['off', 'shadow', 'on'].includes(mode)) throw new Error('reading mode must be off, shadow or on');
  return mode;
}

export function readingSettings(env = process.env) {
  const number = (name, fallback) => {
    const value = Number(env[name] ?? fallback);
    if (!Number.isFinite(value) || value <= 0) throw new Error(`${name} must be a positive finite number`);
    return value;
  };
  const workers = number('OTP_VECTORGRID_WORKERS', 2);
  const memoryMB = number('OTP_READING_MEMORY_MB', 1536);
  if (!Number.isInteger(workers) || workers > 2) throw new Error('OTP_VECTORGRID_WORKERS must be 1 or 2');
  if (!Number.isInteger(memoryMB)) throw new Error('OTP_READING_MEMORY_MB must be an integer');
  return Object.freeze({
    python: env.OTP_READING_PYTHON || 'python3',
    modes: Object.freeze(Object.fromEntries(Object.entries(ENGINE_VARIABLES).map(([k, v]) => [k, readingMode(env[v] ?? defaults.modes[k])]))),
    workers, memoryMB,
    timeouts: Object.freeze({
      grid: number('OTP_READING_TIMEOUT_GRID_S', 60), ocr: number('OTP_READING_TIMEOUT_OCR_S', 30),
      visible: number('OTP_READING_TIMEOUT_VISIBLE_S', 20), cad: number('OTP_READING_TIMEOUT_CAD_S', 120),
    }),
    cacheDir: env.OTP_READING_CACHE_DIR || '/data/cache/reading',
    dwg2dxf: env.OTP_DWG2DXF || '/opt/otp/dwg2dxf',
  });
}

export const SETTINGS = readingSettings();
