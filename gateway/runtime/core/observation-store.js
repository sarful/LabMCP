// LabMCP Linux adaptation of DeskMCP v0.9.17 (Apache-2.0); see UPSTREAM.md.
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, stat } from 'node:fs/promises';
import path from 'node:path';
import { acquirePidDirectoryLock } from './cross-process-lock.js';
import { PolicyDeniedError } from './desktop-policy.js';
export class ObservationRequiredError extends PolicyDeniedError {
    constructor(filePath) {
        super(`Read-before-write required: a fresh observation_id from desktop_read_file is required for ${filePath}.`);
        this.name = 'ObservationRequiredError';
    }
}
export class ObservationCapabilityError extends PolicyDeniedError {
    constructor(message) {
        super(message);
        this.name = 'ObservationCapabilityError';
    }
}
export class StaleObservationError extends PolicyDeniedError {
    constructor(filePath) {
        super(`STALE observation: ${filePath} changed after it was read. Read it again before modifying.`);
        this.name = 'StaleObservationError';
    }
}
function keyFor(filePath) {
    return process.platform === 'win32' ? filePath.toLowerCase() : filePath;
}
function sameVersion(a, b) {
    return a.size === b.size && a.sha256 === b.sha256;
}
export class ObservationStore {
    maxBytes;
    maxEntries;
    observations = new Map();
    mutationLocks = new Map();
    mutationLockRoot;
    mutationLockRootReady;
    constructor(maxBytes = 5 * 1024 * 1024, maxEntries = 1024, mutationLockRoot) {
        this.maxBytes = maxBytes;
        this.maxEntries = maxEntries;
        if (!Number.isInteger(maxEntries) || maxEntries < 1 || maxEntries > 100000) {
            throw new Error(`Invalid observation entry limit: ${maxEntries}`);
        }
        this.mutationLockRoot = mutationLockRoot ? path.resolve(mutationLockRoot) : undefined;
    }
    issueCaptured(observation) {
        const id = randomUUID();
        this.observations.set(id, { id, observation });
        while (this.observations.size > this.maxEntries) {
            const oldest = this.observations.keys().next().value;
            if (oldest === undefined)
                break;
            this.observations.delete(oldest);
        }
        return id;
    }
    takeCapability(filePath, observationId) {
        if (!observationId)
            throw new ObservationRequiredError(filePath);
        const capability = this.observations.get(observationId);
        if (!capability) {
            throw new ObservationCapabilityError('Unknown, expired, or already-consumed observation_id. Read the file again before modifying it.');
        }
        this.observations.delete(observationId);
        if (keyFor(capability.observation.path) !== keyFor(filePath)) {
            throw new ObservationCapabilityError('observation_id does not belong to the requested file.');
        }
        return capability.observation;
    }
    async assertFreshCapability(filePath, observationId) {
        const observed = this.takeCapability(filePath, observationId);
        let current;
        try {
            current = await this.capture(filePath);
        }
        catch (error) {
            if (error.code === 'ENOENT')
                throw new StaleObservationError(filePath);
            throw error;
        }
        if (!sameVersion(observed, current))
            throw new StaleObservationError(filePath);
        return current;
    }
    async acquireMutationLock(key) {
        const previous = this.mutationLocks.get(key) ?? Promise.resolve();
        let releaseCurrent;
        const current = new Promise(resolve => { releaseCurrent = resolve; });
        const tail = previous.then(() => current);
        this.mutationLocks.set(key, tail);
        await previous;
        return () => {
            releaseCurrent();
            if (this.mutationLocks.get(key) === tail)
                this.mutationLocks.delete(key);
        };
    }
    async ensureMutationLockRoot() {
        if (!this.mutationLockRoot)
            return;
        this.mutationLockRootReady ??= mkdir(this.mutationLockRoot, { recursive: true, mode: 0o700 }).then(() => undefined);
        await this.mutationLockRootReady;
    }
    async acquireCrossProcessMutationLock(key) {
        if (!this.mutationLockRoot)
            return undefined;
        await this.ensureMutationLockRoot();
        const digest = createHash('sha256').update(key).digest('hex');
        return acquirePidDirectoryLock(path.join(this.mutationLockRoot, `${digest}.lock`), {
            label: `Workspace mutation ${digest.slice(0, 12)}`,
            timeoutMs: 15_000,
            metadata: { path_hash: digest }
        });
    }
    async withMutationLocks(filePaths, action) {
        const keys = [...new Set(filePaths.map(keyFor))].sort();
        const releases = [];
        const crossProcessLocks = [];
        let operationError;
        try {
            for (const key of keys)
                releases.push(await this.acquireMutationLock(key));
            for (const key of keys) {
                const lock = await this.acquireCrossProcessMutationLock(key);
                if (lock)
                    crossProcessLocks.push(lock);
            }
            return await action();
        }
        catch (error) {
            operationError = error;
            throw error;
        }
        finally {
            let releaseError;
            for (let index = crossProcessLocks.length - 1; index >= 0; index--) {
                try {
                    await crossProcessLocks[index].release();
                }
                catch (error) {
                    releaseError ??= error;
                }
            }
            for (let index = releases.length - 1; index >= 0; index--)
                releases[index]();
            if (releaseError) {
                if (operationError) {
                    throw new AggregateError([operationError, releaseError], 'Workspace mutation failed and lock release also failed.');
                }
                throw releaseError;
            }
        }
    }
    size() {
        return this.observations.size;
    }
    async capture(filePath) {
        const before = await stat(filePath);
        if (!before.isFile()) {
            throw new PolicyDeniedError(`Observation requires a regular file: ${filePath}`);
        }
        if (before.size > this.maxBytes) {
            throw new PolicyDeniedError(`File exceeds observation limit (${this.maxBytes} bytes): ${filePath}`);
        }
        const bytes = await readFile(filePath);
        const after = await stat(filePath);
        if (before.size !== after.size || before.mtimeMs !== after.mtimeMs) {
            throw new StaleObservationError(filePath);
        }
        return {
            path: filePath,
            size: after.size,
            mtimeMs: after.mtimeMs,
            sha256: createHash('sha256').update(bytes).digest('hex'),
            observedAt: new Date().toISOString()
        };
    }
    async observe(filePath) {
        const observation = await this.capture(filePath);
        return { observation, observationId: this.issueCaptured(observation) };
    }
    async recordIfUnchanged(filePath, expected) {
        const current = await this.capture(filePath);
        if (!sameVersion(expected, current))
            throw new StaleObservationError(filePath);
        return { observation: current, observationId: this.issueCaptured(current) };
    }
    async withObservedMutation(filePath, observationId, action) {
        return this.withMutationLocks([filePath], async () => {
            await this.assertFreshCapability(filePath, observationId);
            return action();
        });
    }
    async withWriteMutation(filePath, observationId, action) {
        return this.withMutationLocks([filePath], async () => {
            try {
                await stat(filePath);
                await this.assertFreshCapability(filePath, observationId);
            }
            catch (error) {
                if (error.code !== 'ENOENT')
                    throw error;
                if (observationId) {
                    this.takeCapability(filePath, observationId);
                    throw new StaleObservationError(filePath);
                }
            }
            return action();
        });
    }
    async withExclusiveMutation(filePaths, action) {
        return this.withMutationLocks(filePaths, action);
    }
    async withMoveMutation(sourcePath, sourceObservationId, destinationPath, action) {
        return this.withMutationLocks([sourcePath, destinationPath], async () => {
            await this.assertFreshCapability(sourcePath, sourceObservationId);
            try {
                await stat(destinationPath);
                throw new PolicyDeniedError(`Destination already exists: ${destinationPath}`);
            }
            catch (error) {
                if (error instanceof PolicyDeniedError)
                    throw error;
                if (error.code !== 'ENOENT')
                    throw error;
            }
            return action();
        });
    }
}
