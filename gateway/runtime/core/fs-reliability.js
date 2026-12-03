// LabMCP Linux adaptation of DeskMCP v0.9.17 (Apache-2.0); see UPSTREAM.md.
import { rename } from 'node:fs/promises';
const TRANSIENT_RENAME_CODES = new Set(['EACCES', 'EPERM', 'EBUSY']);
export function isTransientFileRenameError(error) {
    const code = error.code;
    return TRANSIENT_RENAME_CODES.has(code ?? '');
}
export async function renameFileWithRetry(source, destination, options = {}) {
    const maxRetries = options.maxRetries ?? 7;
    const baseDelayMs = options.baseDelayMs ?? 10;
    const maxDelayMs = options.maxDelayMs ?? 200;
    const renameImpl = options.renameImpl ?? rename;
    const sleepImpl = options.sleepImpl ?? (delayMs => new Promise(resolve => setTimeout(resolve, delayMs)));
    for (let attempt = 0;; attempt++) {
        try {
            await renameImpl(source, destination);
            return;
        }
        catch (error) {
            if (!isTransientFileRenameError(error) || attempt >= maxRetries)
                throw error;
            await sleepImpl(Math.min(baseDelayMs * (2 ** attempt), maxDelayMs));
        }
    }
}
