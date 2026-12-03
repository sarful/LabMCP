// LabMCP Linux adaptation of DeskMCP v0.9.17 (Apache-2.0); see UPSTREAM.md.
import { appendFile, mkdir, rm, stat } from 'node:fs/promises';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { randomUUID } from 'node:crypto';
import { PROJECT_ROOT } from './paths.js';
import { acquirePidDirectoryLock } from './cross-process-lock.js';
import { renameFileWithRetry } from './fs-reliability.js';
const AUDIT_LOCK_TIMEOUT_MS = 5_000;
const AUDIT_LOCK_INITIALIZATION_GRACE_MS = 5_000;
export class AuditLogger {
    maxBytes;
    maxBackups;
    filePath;
    writeChain = Promise.resolve();
    constructor(filePath = process.env.LABMCP_AUDIT_LOG
        ?? path.join(PROJECT_ROOT, 'runtime', 'logs', 'audit.jsonl'), maxBytes = 10 * 1024 * 1024, maxBackups = 4) {
        this.maxBytes = maxBytes;
        this.maxBackups = maxBackups;
        this.filePath = path.resolve(PROJECT_ROOT, filePath);
        if (!Number.isInteger(maxBytes) || maxBytes < 1024) {
            throw new Error(`Invalid audit rotation size: ${maxBytes}`);
        }
        if (!Number.isInteger(maxBackups) || maxBackups < 1 || maxBackups > 20) {
            throw new Error(`Invalid audit backup count: ${maxBackups}`);
        }
    }
    async init() {
        await mkdir(path.dirname(this.filePath), { recursive: true });
    }
    rotatedPath(index) {
        return `${this.filePath}.${index}`;
    }
    get mutationLockPath() {
        return `${this.filePath}.lock`;
    }
    async acquireMutationLock() {
        return acquirePidDirectoryLock(this.mutationLockPath, {
            label: 'Audit log',
            timeoutMs: AUDIT_LOCK_TIMEOUT_MS,
            initializationGraceMs: AUDIT_LOCK_INITIALIZATION_GRACE_MS
        });
    }
    async rotateIfNeeded(nextBytes) {
        let currentBytes = 0;
        try {
            currentBytes = (await stat(this.filePath)).size;
        }
        catch (error) {
            if (error.code !== 'ENOENT')
                throw error;
        }
        if (currentBytes === 0 || currentBytes + nextBytes <= this.maxBytes)
            return;
        await rm(this.rotatedPath(this.maxBackups), { force: true });
        for (let index = this.maxBackups - 1; index >= 1; index--) {
            try {
                await renameFileWithRetry(this.rotatedPath(index), this.rotatedPath(index + 1));
            }
            catch (error) {
                if (error.code !== 'ENOENT')
                    throw error;
            }
        }
        try {
            await renameFileWithRetry(this.filePath, this.rotatedPath(1));
        }
        catch (error) {
            if (error.code !== 'ENOENT')
                throw error;
        }
    }
    async append(record) {
        const line = `${JSON.stringify(record)}\n`;
        const operation = this.writeChain.then(async () => {
            let lock;
            try {
                lock = await this.acquireMutationLock();
                await this.rotateIfNeeded(Buffer.byteLength(line, 'utf8'));
                await appendFile(this.filePath, line, 'utf8');
            }
            finally {
                if (lock)
                    await lock.release();
            }
        });
        this.writeChain = operation.catch(() => undefined);
        await operation;
    }
    async begin(tool, risk, profile, target) {
        const operation = {
            requestId: randomUUID(),
            startedAt: performance.now(),
            tool,
            risk,
            profile,
            ...(target ? { target } : {})
        };
        await this.append({
            timestamp: new Date().toISOString(),
            requestId: operation.requestId,
            tool,
            risk,
            profile,
            ...(target ? { target } : {}),
            phase: 'start'
        });
        return operation;
    }
    async finish(operation, outcome, error) {
        const errorType = error instanceof Error
            ? error.name
            : error === undefined ? undefined : typeof error;
        await this.append({
            timestamp: new Date().toISOString(),
            requestId: operation.requestId,
            tool: operation.tool,
            risk: operation.risk,
            profile: operation.profile,
            ...(operation.target ? { target: operation.target } : {}),
            phase: 'finish',
            outcome,
            durationMs: Math.max(0, performance.now() - operation.startedAt),
            ...(errorType ? { errorType } : {})
        });
    }
}
