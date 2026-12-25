---
title: pqsign
description: "Signs files with Ed25519 and the post-quantum ML-DSA-65 together. Both must verify, so breaking one of the two isn't enough to forge a signature."
language: Rust
github: https://github.com/pscheid92/pqsign
kind: CLI
topics: [post-quantum, cryptography, ml-dsa, ed25519, fips204, hybrid-signing]
---

## Why I Built This

I wanted to get deeper into both Rust and applied cryptography, and building a real tool felt like a better way to learn than working through textbook exercises. [minisign](https://jedisct1.github.io/minisign/) is the go-to for simple file signing, but it's Ed25519-only, with no post-quantum support. When NIST finalized [FIPS 204 (ML-DSA)](https://csrc.nist.gov/pubs/fips/204/final) in 2024, that seemed like the right project: take minisign's "simple CLI for signing files" idea, add a post-quantum layer, and learn how signature schemes, key derivation, and authenticated encryption actually fit together by implementing them end to end.

The result is a hybrid scheme where Ed25519 and ML-DSA-65 both have to verify. If lattice-based crypto turns out weaker than expected, Ed25519 still holds. If quantum computers break Ed25519, ML-DSA-65 covers you. Neither signature alone is sufficient, and they're nested so you can't strip one out.

## How It Works

**Signing** hashes the file with BLAKE2b-512 (streaming, so it never loads the full file into memory). The hash goes into a record with everything the signature asserts, and both algorithms sign that record:

```text
file_hash   = BLAKE2b-512(file)
record      = version || suite || key_id || signer_fingerprint
              || file_hash || len(comment) || comment
ed25519_sig = Ed25519.Sign(sk, "pqsign-v2-ed25519" || record)
mldsa65_sig = ML-DSA-65.Sign(sk, record || ed25519_sig,
                             ctx = "pqsign-v2-mldsa65")
```

Each algorithm covers the whole record, so the file, the comment, and the signer's fingerprint stay protected even if the other algorithm breaks. ML-DSA-65 also signs the Ed25519 signature itself, so that one can't be swapped for another, not even for a valid one. The labels (`"pqsign-v2-ed25519"`, `"pqsign-v2-mldsa65"`) keep a signature from being reused in another protocol.

This is signature format v2, which pqsign has written since version 0.2. Signatures from 0.1 still verify.

**Trusted comments** (timestamp, file name, custom text) are part of the record, so tampering with the comment invalidates both signatures.

**Key protection** uses Argon2id (256 MiB, 3 iterations) to derive a key from the user's password, then encrypts the secret key with XChaCha20-Poly1305. At ~2.6 attempts per second per core, offline brute-force becomes slow and expensive. That buys time, but it doesn't fix a weak password. Secret material is wiped from memory after use, as far as Rust and the libraries allow.

## Quick Start

```bash
# Install, with Homebrew or Cargo
brew install pscheid92/tap/pqsign
cargo install --locked pqsign

# Generate a key pair (prompts for password)
pqsign generate

# Sign a file, producing document.pdf.pqsig
pqsign sign document.pdf
pqsign sign document.pdf -t "release v1.0"

# Verify
pqsign verify document.pdf
pqsign verify document.pdf -p mykey.key.pub

# Inspect metadata
pqsign inspect document.pdf.pqsig
```

Keys default to `~/.pqsign/default.key` and `~/.pqsign/default.key.pub`. Public keys are base64-encoded text (`pqsign:v1:<base64>`), so they're easy to paste into READMEs or config files.

## Performance

On an Apple M2, signing takes about 0.4 seconds, and nearly all of that is Argon2id unlocking the secret key. The two signatures add about half a millisecond. Hashing only becomes noticeable for large files, with about 0.1 seconds for 100 MiB.

Verification is the interesting side: no password, no Argon2id, so a small file takes about 0.2 ms and even 100 MiB only about 0.12 seconds. This is what matters in practice: signing happens once, verification happens many times. The repository has [all benchmarks](https://github.com/pscheid92/pqsign/blob/main/docs/benchmarks.md).

## What Makes It Different

- **Nested hybrid scheme:** not just two independent signatures stapled together
- **NIST-standardized post-quantum:** ML-DSA-65 (FIPS 204, security level 3), not an experimental or pre-standardization algorithm
- **Password-protected keys:** secret keys are always encrypted on disk, with Argon2id and XChaCha20-Poly1305
- **Streaming file hashing:** sign multi-gigabyte files without loading them into memory
- **Self-signed releases:** all release binaries are signed with pqsign itself, with the public key in the repo

pqsign hasn't been independently audited, and neither has the ML-DSA-65 library it builds on. Since both signatures must verify, a flaw in one implementation alone doesn't let anyone forge a signature. The [cryptography documentation](https://github.com/pscheid92/pqsign/blob/main/docs/cryptography.md#implementation-status) lists the review history of every library.

## Tech Stack

- **Language:** Rust (edition 2024)
- **Cryptography:** ed25519-dalek, fips204 (ML-DSA-65), blake2, argon2, chacha20poly1305
- **CLI:** clap (derive)
- **Distribution:** Homebrew, crates.io, and GitHub Releases for Linux (x86_64, ARM64), macOS (x86_64, ARM64), and Windows
