// LabMCP Linux adaptation of DeskMCP v0.9.17 (Apache-2.0); see UPSTREAM.md.
import { realpath, stat } from 'node:fs/promises';
import path from 'node:path';
import { PROJECT_ROOT } from './paths.js';
export class PolicyDeniedError extends Error {
    constructor(message) {
        super(message);
        this.name = 'PolicyDeniedError';
    }
}
function parseProfile(raw) {
    const value = raw ?? 'read-only';
    if (value === 'read-only' ||
        value === 'workspace-write' ||
        value === 'full-control' ||
        value === 'fully-unlocked') {
        return value;
    }
    throw new Error(`Invalid LABMCP_PROFILE: ${value}`);
}
function parseRoots(raw) {
    if (!raw?.trim())
        return [PROJECT_ROOT];
    const roots = raw.split(';').map(value => value.trim()).filter(Boolean);
    if (roots.length === 0) {
        throw new Error('LABMCP_ALLOWED_ROOTS must not be empty.');
    }
    return roots;
}
function parseBoolean(raw) {
    if (!raw)
        return false;
    return raw === '1' || raw.toLowerCase() === 'true';
}
function comparisonPath(value) {
    const normalized = path.normalize(value);
    return process.platform === 'win32' ? normalized.toLowerCase() : normalized;
}
function isWithin(root, candidate) {
    const relative = path.relative(comparisonPath(root), comparisonPath(candidate));
    return relative === '' || (relative !== '..' &&
        !relative.startsWith(`..${path.sep}`) &&
        !path.isAbsolute(relative));
}
function resolveInputPath(raw) {
    if (!raw.trim())
        throw new PolicyDeniedError('Path must not be empty.');
    if (!path.isAbsolute(raw))
        throw new PolicyDeniedError('Use an absolute workspace path.');
    return path.resolve(raw);
}
function isSensitivePath(candidate) {
    const normalized = candidate.replaceAll('\\', '/').toLowerCase();
    const parts = normalized.split('/').filter(Boolean);
    if (parts.some(part => part === '.git' || part === '.config' || part === '.local' || part === '.desktop-commander-device' || part === '.codex'))
        return true;
    if (parts.some(part => part === '.env' || part.startsWith('.env.')))
        return true;
    const basename = parts.at(-1) ?? '';
    if (basename === '.env' || basename.startsWith('.env.'))
        return true;
    if (['.npmrc', '.pypirc', '.netrc'].includes(basename))
        return true;
    if (parts.includes('.ssh') || parts.includes('.gnupg'))
        return true;
    return parts.includes('.aws') && basename === 'credentials';
}
export class DesktopPolicy {
    profile;
    roots;
    allowSensitivePaths;
    constructor(profile, roots, allowSensitivePaths) {
        this.profile = profile;
        this.roots = roots;
        this.allowSensitivePaths = allowSensitivePaths;
    }
    static async create(options = {}) {
        const profile = parseProfile(options.profile ?? process.env.LABMCP_PROFILE);
        const configured = options.allowedRoots
            ? [...options.allowedRoots]
            : parseRoots(process.env.LABMCP_ALLOWED_ROOTS);
        const allowSensitivePaths = options.allowSensitivePaths
            ?? parseBoolean(process.env.LABMCP_ALLOW_SENSITIVE_PATHS);
        if (configured.length === 0) {
            throw new Error('At least one allowed root is required.');
        }
        const roots = [];
        for (const root of configured) {
            const declared = path.resolve(PROJECT_ROOT, root);
            const metadata = await stat(declared);
            if (!metadata.isDirectory()) {
                throw new Error(`Allowed root is not a directory: ${declared}`);
            }
            roots.push({ declared, canonical: await realpath(declared) });
        }
        return new DesktopPolicy(profile, roots, allowSensitivePaths);
    }
    get allowedRoots() {
        return this.roots.map(root => root.canonical);
    }
    info() {
        return {
            profile: this.profile,
            allowedRoots: [...this.allowedRoots],
            processToolsEnabled: this.profile === 'full-control' || this.profile === 'fully-unlocked',
            computerUseEnabled: this.profile === 'full-control' || this.profile === 'fully-unlocked',
            writeEnabled: this.profile !== 'read-only',
            allowSensitivePaths: this.allowsSensitivePaths(),
            workspaceBoundaryEnforced: !this.isFullyUnlocked(),
            observationGuardsEnabled: !this.isFullyUnlocked()
        };
    }
    isFullyUnlocked() {
        return this.profile === 'fully-unlocked';
    }
    allowsSensitivePaths() {
        return this.isFullyUnlocked() || this.allowSensitivePaths;
    }
    canWrite() {
        return this.profile !== 'read-only';
    }
    canUseComputer() {
        return this.profile === 'full-control' || this.profile === 'fully-unlocked';
    }
    assertCanUseComputer() {
        if (!this.canUseComputer()) {
            throw new PolicyDeniedError('Computer use requires the session-only Full Control or Fully Unlocked profile.');
        }
    }
    assertCanWrite() {
        if (!this.canWrite()) {
            throw new PolicyDeniedError('Write denied by the current Read profile. Restart LabMCP locally in workspace-write or full-control.');
        }
    }
    assertSensitiveAllowed(candidate) {
        if (!this.allowsSensitivePaths() && isSensitivePath(candidate)) {
            throw new PolicyDeniedError('Sensitive path denied by LabMCP. Sensitive-path access cannot be enabled in this preview.');
        }
    }
    assertLexicallyAllowed(candidate) {
        if (this.isFullyUnlocked())
            return;
        if (!this.roots.some(root => isWithin(root.declared, candidate))) {
            throw new PolicyDeniedError(`Path is outside the selected LabMCP Workspace: ${candidate}`);
        }
        this.assertSensitiveAllowed(candidate);
    }
    assertCanonicallyAllowed(candidate) {
        if (this.isFullyUnlocked())
            return;
        if (!this.roots.some(root => isWithin(root.canonical, candidate))) {
            throw new PolicyDeniedError(`Canonical path escapes the selected LabMCP Workspace: ${candidate}`);
        }
        this.assertSensitiveAllowed(candidate);
    }
    async resolveReadPath(raw) {
        const candidate = resolveInputPath(raw);
        this.assertLexicallyAllowed(candidate);
        const canonical = await realpath(candidate);
        this.assertCanonicallyAllowed(canonical);
        return canonical;
    }
    async resolveWritePath(raw) {
        this.assertCanWrite();
        const candidate = resolveInputPath(raw);
        this.assertLexicallyAllowed(candidate);
        try {
            const canonical = await realpath(candidate);
            this.assertCanonicallyAllowed(canonical);
            return canonical;
        }
        catch (error) {
            const code = error.code;
            if (code !== 'ENOENT')
                throw error;
        }
        const canonicalParent = await realpath(path.dirname(candidate));
        this.assertCanonicallyAllowed(canonicalParent);
        const target = path.join(canonicalParent, path.basename(candidate));
        this.assertSensitiveAllowed(target);
        return target;
    }
    async resolveNewWritePath(raw) {
        this.assertCanWrite();
        const candidate = resolveInputPath(raw);
        this.assertLexicallyAllowed(candidate);
        try {
            await realpath(candidate);
            throw new PolicyDeniedError(`Destination already exists: ${candidate}`);
        }
        catch (error) {
            if (error instanceof PolicyDeniedError)
                throw error;
            if (error.code !== 'ENOENT')
                throw error;
        }
        const canonicalParent = await realpath(path.dirname(candidate));
        this.assertCanonicallyAllowed(canonicalParent);
        const target = path.join(canonicalParent, path.basename(candidate));
        this.assertSensitiveAllowed(target);
        return target;
    }
}
